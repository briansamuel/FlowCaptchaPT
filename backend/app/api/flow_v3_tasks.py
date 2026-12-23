"""Task bat dong bo cho FlowCore V3 (quyet dinh chu du an 2026-09-29).

Van de: Cloudflare Tunnel truoc instance cat moi HTTP request khong co response header sau 100 s
(HTTP 524). Mot lenh tao video co the lau hon nhieu: upload anh, mint reCAPTCHA, vong doi key khi
Google tra 429 TOO_MUCH_TRAFFIC (_flow_request_keys: FC_KEY_RETRY_COUNT x FC_KEY_RETRY_DELAY_S, vd.
70 x 5 s ~ 6 phut). Moi viec mint/doi key VAN o FlowCore nhu cu — module nay chi doi cach tra ket
qua: tra taskId ngay, chay CHINH handler goc (v3_generate_video, ...) trong mot task nen, client
poll ket qua bang cac request ngan.

    POST /api/flow/v3/tasks/{operation}   (operation: videos/generate, videos/upscale,
                                           images/generate, images/upscale; body = body goc)
        -> 202 {"success": true, "taskId": "...", "status": "processing", "operation": "..."}
    GET  /api/flow/v3/tasks/{taskId}
        -> 200 {"success": true, "taskId", "status": "processing", "elapsedMs"}
        -> 200 {"success": true, "taskId", "status": "done", "statusCode": <HTTP cua handler goc>,
                "result": <body handler goc tra, ke ca khung loi {"detail": ...}>, "elapsedMs"}
        -> 404 {"detail": {"success": false, "error": "TASK_NOT_FOUND", ...}}

Task chi nam trong bo nho cua tien trinh nay (restart -> mat; poll -> 404): client phai poll dung
instance da tao task. Ket qua giu TASK_TTL_S sau khi xong. taskId la uuid4 ngau nhien (khong doan
duoc); cac endpoint FlowCore khac cung khong co xac thuc.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple, Type

from fastapi import APIRouter, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError

from .flow_v3 import (
    V3ImageGenerateRequest,
    V3ImageUpscaleRequest,
    V3VideoGenerateRequest,
    V3VideoUpscaleRequest,
    v3_generate_image,
    v3_generate_video,
    v3_upscale_image,
    v3_upscale_video,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/flow/v3", tags=["flow-v3-tasks"])

TASK_TTL_S = 2 * 3600          # giu ket qua sau khi xong
TASK_MAX_RUNTIME_S = 30 * 60   # task chay qua lau -> huy (chong treo vo han)
MAX_TASKS = 5000               # chong phinh bo nho (dem ca task dang chay)

Handler = Callable[[Any], Awaitable[Any]]
OPERATIONS: Dict[str, Tuple[Type[BaseModel], Handler]] = {
    "videos/generate": (V3VideoGenerateRequest, v3_generate_video),
    "videos/upscale": (V3VideoUpscaleRequest, v3_upscale_video),
    "images/generate": (V3ImageGenerateRequest, v3_generate_image),
    "images/upscale": (V3ImageUpscaleRequest, v3_upscale_image),
}


@dataclass
class _Task:
    operation: str
    created: float = field(default_factory=time.time)
    finished: Optional[float] = None
    status_code: Optional[int] = None
    result: Any = None
    runner: Optional[asyncio.Task] = None


_tasks: Dict[str, _Task] = {}


def _prune(now: float) -> None:
    for task_id, task in list(_tasks.items()):
        if task.finished is not None and now - task.finished > TASK_TTL_S:
            _tasks.pop(task_id, None)


async def _run(task: _Task, handler: Handler, req: BaseModel) -> None:
    try:
        result = await asyncio.wait_for(handler(req), timeout=TASK_MAX_RUNTIME_S)
        task.status_code, task.result = 200, jsonable_encoder(result)
    except HTTPException as e:
        # Dung khung FastAPI tra cho request dong bo: {"detail": ...} + status cua loi.
        task.status_code, task.result = e.status_code, {"detail": jsonable_encoder(e.detail)}
    except asyncio.TimeoutError:
        task.status_code = 504
        task.result = {"detail": {
            "success": False, "error": "TASK_TIMEOUT",
            "message": f"Task chay qua {TASK_MAX_RUNTIME_S}s.",
        }}
    except asyncio.CancelledError:
        task.status_code = 503
        task.result = {"detail": {"success": False, "error": "TASK_CANCELLED",
                                  "message": "Task bi huy (FlowCore dang tat)."}}
        raise
    except Exception as e:  # loi bat ngo cua handler: nhu FastAPI tra 500
        logger.exception("V3 task %s failed", task.operation)
        task.status_code = 500
        task.result = {"detail": {"success": False, "error": "INTERNAL_ERROR",
                                  "message": f"{type(e).__name__}"}}
    finally:
        task.finished = time.time()


@router.post("/tasks/{operation:path}", status_code=202)
async def create_task(operation: str, body: Dict[str, Any]):
    entry = OPERATIONS.get(operation.strip("/"))
    if entry is None:
        raise HTTPException(404, detail={
            "success": False, "error": "UNKNOWN_TASK_OPERATION",
            "message": f"operation '{operation}' khong ho tro task.",
            "valid": list(OPERATIONS),
        })
    model, handler = entry
    try:
        req = model(**body)
    except ValidationError as e:
        # Nhu route dong bo: body sai kieu -> 422 ngay, khong tao task.
        raise HTTPException(422, detail=jsonable_encoder(e.errors()))
    now = time.time()
    _prune(now)
    if len(_tasks) >= MAX_TASKS:
        raise HTTPException(503, detail={
            "success": False, "error": "TOO_MANY_TASKS",
            "message": "FlowCore dang giu qua nhieu task, thu lai sau.",
        })
    task_id = uuid.uuid4().hex
    task = _Task(operation=operation.strip("/"))
    _tasks[task_id] = task
    task.runner = asyncio.create_task(_run(task, handler, req), name=f"v3-task-{task_id[:8]}")
    return {"success": True, "taskId": task_id, "status": "processing",
            "operation": task.operation}


@router.get("/tasks/{task_id}")
async def get_task(task_id: str):
    task = _tasks.get(task_id)
    if task is None:
        return JSONResponse(status_code=404, content={"detail": {
            "success": False, "error": "TASK_NOT_FOUND",
            "message": "Khong co task nay (sai id, da het han, hoac FlowCore da khoi dong lai).",
        }})
    elapsed_ms = int(((task.finished or time.time()) - task.created) * 1000)
    if task.finished is None:
        return {"success": True, "taskId": task_id, "status": "processing",
                "operation": task.operation, "elapsedMs": elapsed_ms}
    return {"success": True, "taskId": task_id, "status": "done", "operation": task.operation,
            "statusCode": task.status_code, "result": task.result, "elapsedMs": elapsed_ms}
