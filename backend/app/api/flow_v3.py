"""
Flow API V3.

Khac biet chinh so voi V1/V2:

1. reCAPTCHA token duoc mint bang BAN GOC cua grecaptcha.enterprise.execute
   (xem app/captcha/pristine.py). V1/V2 goi ham da bi Flow dau doc nen token
   luon mang action "extension_hijack_detected" -> PUBLIC_ERROR_UNUSUAL_ACTIVITY.

2. Co model registry day du (anh + video) kem so credit, va TU DONG chon endpoint
   theo videoModelKey + input duoc cung cap, thay vi de client tu doan.

3. Moi response deu co cung khung: {success, requestId, elapsedMs, ...}

Prefix: /api/flow/v3
"""
from __future__ import annotations

import asyncio
import base64
import json
import re
import logging
import time
import uuid
from typing import Dict, List, Optional

import aiohttp
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..captcha.account_guard import get_account_guard
from ..captcha.pristine import RendererHungError, get_pristine_minter
from ..captcha.service import get_captcha_service
from .flow import (
    FLOW_API_BASE,
    ImageReference,
    ReferenceImage,
    ReferenceVideo,
    TokenSession,
    _capture_browser_headers,
    _download_image_url,
    _download_url,
    _existing_upsample_ops,
    _flow_batchexecute,
    _upload_image_ref,
    _flow_request,
    _flow_request_keys,
    _timed_mint,
    _flow_batch_get_media_url,
    _get_media_url,
    _parse_video_response,
    _pick_session,
    _token_store,
    _upload_reference_image,
    _upload_video,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/flow/v3", tags=["flow-v3"])

CREDITS_URL = f"{FLOW_API_BASE}/credits"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36")


# ---------------------------------------------------------------------------
# Model registry
# ---------------------------------------------------------------------------

IMAGE_MODELS: Dict[str, dict] = {
    "HARBOR_SEAL": {"label": "Nano Banana 2 Lite"},
    # UI Flow gui BELUGA cho "Nano Banana 2" (co luc ghi 2.1) tu 2026-10-06.
    "BELUGA": {"label": "Nano Banana 2"},
    "GEM_PIX_2": {"label": "Nano Banana Pro"},
    "BELUGA_THINKING_MED": {
        "label": "Nano Banana 3",
        "thinkingLevels": ["low", "medium", "high"],
        "imageResolutions": ["1k", "2k"],
    },
}

_THINKING_LEVEL_ENUM = {"minimal": 1, "low": 2, "medium": 3, "high": 4}
_IMAGE_RESOLUTION_ENUM = {"1k": 1, "2k": 2}

# Ti le anh cua Flow (bang _.Nub trong JS flow.google.com, 2026-12-09). Client gui "21:9" hoac ten enum day du.
IMAGE_ASPECT_RATIOS: Dict[str, str] = {
    "8:1": "IMAGE_ASPECT_RATIO_LANDSCAPE_EIGHT_ONE",
    "4:1": "IMAGE_ASPECT_RATIO_LANDSCAPE_FOUR_ONE",
    "21:9": "IMAGE_ASPECT_RATIO_ULTRAWIDE",
    "16:9": "IMAGE_ASPECT_RATIO_LANDSCAPE",
    "3:2": "IMAGE_ASPECT_RATIO_LANDSCAPE_THREE_TWO",
    "4:3": "IMAGE_ASPECT_RATIO_LANDSCAPE_FOUR_THREE",
    "5:4": "IMAGE_ASPECT_RATIO_LANDSCAPE_FIVE_FOUR",
    "1:1": "IMAGE_ASPECT_RATIO_SQUARE",
    "4:5": "IMAGE_ASPECT_RATIO_PORTRAIT_FOUR_FIVE",
    "3:4": "IMAGE_ASPECT_RATIO_PORTRAIT_THREE_FOUR",
    "2:3": "IMAGE_ASPECT_RATIO_PORTRAIT_TWO_THREE",
    "9:16": "IMAGE_ASPECT_RATIO_PORTRAIT",
    "1:4": "IMAGE_ASPECT_RATIO_PORTRAIT_ONE_FOUR",
    "1:8": "IMAGE_ASPECT_RATIO_PORTRAIT_ONE_EIGHT",
}


def _image_aspect(value: Optional[str]) -> Optional[str]:
    """'21:9' / 'ultrawide' / 'IMAGE_ASPECT_RATIO_ULTRAWIDE' -> ten enum. Gia tri la: gui nguyen cho Google."""
    if not value:
        return value
    v = value.strip()
    if v in IMAGE_ASPECT_RATIOS:
        return IMAGE_ASPECT_RATIOS[v]
    up = v.upper()
    if not up.startswith("IMAGE_ASPECT_RATIO_"):
        up = "IMAGE_ASPECT_RATIO_" + up
    return up if up in IMAGE_ASPECT_RATIOS.values() else v

# Ten cu cua model anh -> ten that. NARWHAL (Nano Banana 2 truoc 2026-10-06) khong con trong catalog cua Flow;
# client gui ten cu -> V3 tu doi sang BELUGA. Response "model" la ten that da chay.
IMAGE_MODEL_ALIASES = {
    "NARWHAL": "BELUGA",
}


def _resolve_image_model(key: str) -> str:
    return IMAGE_MODEL_ALIASES.get(key, key)

# mode: t2v | i2v | fl (first+last) | r2v | edit | extend | upsample
# Moi key CHI MOT che do (Omni 1.1 / 1.2 deu vay) — key ngoai registry thi suy mode tu input.
VIDEO_MODELS: Dict[str, dict] = {
    # Veo 3.1 Lite
    "veo_3_1_t2v_lite":            {"label": "Veo 3.1 Lite · Text-to-Video",     "mode": "t2v", "credits": 10},
    "veo_3_1_i2v_s_lite":          {"label": "Veo 3.1 Lite · Image-to-Video",    "mode": "i2v", "credits": 10},
    "veo_3_1_i2v_s_lite_fl":       {"label": "Veo 3.1 Lite · First + Last",      "mode": "fl",  "credits": 10},
    "veo_3_1_r2v_lite_landscape":  {"label": "Veo 3.1 Lite · Reference-to-Video", "mode": "r2v", "credits": 10},
    # Veo 3.1 Lite (lower priority, 0 credit)
    "veo_3_1_t2v_lite_low_priority":            {"label": "Veo 3.1 Lite [Low] · Text-to-Video",  "mode": "t2v", "credits": 0},
    "veo_3_1_i2v_s_lite_low_priority":          {"label": "Veo 3.1 Lite [Low] · Image-to-Video", "mode": "i2v", "credits": 0},
    "veo_3_1_i2v_s_lite_low_priority_fl":       {"label": "Veo 3.1 Lite [Low] · First + Last",   "mode": "fl",  "credits": 0},
    "veo_3_1_r2v_lite_low_priority_landscape":  {"label": "Veo 3.1 Lite [Low] · Reference",      "mode": "r2v", "credits": 0},
    "veo_3_1_interpolation_lite":  {"label": "Veo 3.1 Lite · First + Last (Pro)", "mode": "fl",  "credits": 10},
    # Veo 3.1 Fast — hau to _ultra tuy hang tai khoan: Ultra (TIER_TWO) dung key _ultra (ban khong _ultra
    # tra 403), Pro (TIER_ONE) nguoc lai (2026-10-09, sd6: r2v_fast_portrait OK, _ultra bi tu choi).
    # Gui nguyen key client chon, KHONG tu doi.
    "veo_3_1_t2v_fast":               {"label": "Veo 3.1 Fast · T2V · 16:9 (Pro)",        "mode": "t2v", "credits": 20},
    "veo_3_1_t2v_fast_portrait":      {"label": "Veo 3.1 Fast · T2V · 9:16 (Pro)",        "mode": "t2v", "credits": 20, "portrait": True},
    "veo_3_1_i2v_s_fast":             {"label": "Veo 3.1 Fast · I2V · 16:9 (Pro)",        "mode": "i2v", "credits": 20},
    "veo_3_1_i2v_s_fast_portrait":    {"label": "Veo 3.1 Fast · I2V · 9:16 (Pro)",        "mode": "i2v", "credits": 20, "portrait": True},
    "veo_3_1_i2v_s_fast_fl":          {"label": "Veo 3.1 Fast · First+Last · 16:9 (Pro)", "mode": "fl",  "credits": 20},
    "veo_3_1_i2v_s_fast_portrait_fl": {"label": "Veo 3.1 Fast · First+Last · 9:16 (Pro)", "mode": "fl",  "credits": 20, "portrait": True},
    "veo_3_1_r2v_fast_landscape":     {"label": "Veo 3.1 Fast · R2V · 16:9 (Pro)",        "mode": "r2v", "credits": 20},
    "veo_3_1_r2v_fast_portrait":      {"label": "Veo 3.1 Fast · R2V · 9:16 (Pro)",        "mode": "r2v", "credits": 20, "portrait": True},
    "veo_3_1_t2v_fast_ultra":             {"label": "Veo 3.1 Fast · T2V · 16:9",        "mode": "t2v", "credits": 20},
    "veo_3_1_t2v_fast_portrait_ultra":     {"label": "Veo 3.1 Fast · T2V · 9:16",        "mode": "t2v", "credits": 20, "portrait": True},
    "veo_3_1_i2v_s_fast_ultra":            {"label": "Veo 3.1 Fast · I2V · 16:9",        "mode": "i2v", "credits": 20},
    "veo_3_1_i2v_s_fast_portrait_ultra":   {"label": "Veo 3.1 Fast · I2V · 9:16",        "mode": "i2v", "credits": 20, "portrait": True},
    "veo_3_1_i2v_s_fast_ultra_fl":         {"label": "Veo 3.1 Fast · First+Last · 16:9", "mode": "fl",  "credits": 20},
    "veo_3_1_i2v_s_fast_portrait_ultra_fl": {"label": "Veo 3.1 Fast · First+Last · 9:16", "mode": "fl",  "credits": 20, "portrait": True},
    "veo_3_1_r2v_fast_landscape_ultra":    {"label": "Veo 3.1 Fast · R2V · 16:9",        "mode": "r2v", "credits": 20},
    "veo_3_1_r2v_fast_portrait_ultra":     {"label": "Veo 3.1 Fast · R2V · 9:16",        "mode": "r2v", "credits": 20, "portrait": True},
    "veo_3_1_r2v_lite":                    {"label": "Veo 3.1 Lite · R2V",               "mode": "r2v", "credits": 10},
    # Veo 3.1 Quality
    "veo_3_1_t2v":                 {"label": "Veo 3.1 Quality · T2V · 16:9",        "mode": "t2v", "credits": 100},
    "veo_3_1_t2v_portrait":        {"label": "Veo 3.1 Quality · T2V · 9:16",        "mode": "t2v", "credits": 100, "portrait": True},
    "veo_3_1_i2v_s":               {"label": "Veo 3.1 Quality · I2V · 16:9",        "mode": "i2v", "credits": 100},
    "veo_3_1_i2v_s_portrait":      {"label": "Veo 3.1 Quality · I2V · 9:16",        "mode": "i2v", "credits": 100, "portrait": True},
    "veo_3_1_i2v_s_fl":            {"label": "Veo 3.1 Quality · First+Last · 16:9", "mode": "fl",  "credits": 100},
    "veo_3_1_i2v_s_portrait_fl":   {"label": "Veo 3.1 Quality · First+Last · 9:16", "mode": "fl",  "credits": 100, "portrait": True},
    # Veo 3.1 clip 4s / 6s — key tu catalog UI Flow (HTrJv, 2026-10-06): KHONG co hau to _ultra / _portrait,
    # mot key nhan ca 16:9 va 9:16 qua aspectRatio. Quality 4s/6s khong co t2v-portrait rieng. Catalog TeSt 02 (tier 3):
    # Fast 10, Lite 5, Quality 100, Lite [Low] khong co gia — giu credits = ban 8s cung dong de nhat quan voi registry.
    "veo_3_1_t2v_fast_4s": {"label": "Veo 3.1 Fast · T2V · 4s", "mode": "t2v", "credits": 20},
    "veo_3_1_i2v_s_fast_4s": {"label": "Veo 3.1 Fast · I2V · 4s", "mode": "i2v", "credits": 20},
    "veo_3_1_i2v_s_fast_4s_fl": {"label": "Veo 3.1 Fast · First+Last · 4s", "mode": "fl", "credits": 20},
    "veo_3_1_t2v_fast_6s": {"label": "Veo 3.1 Fast · T2V · 6s", "mode": "t2v", "credits": 20},
    "veo_3_1_i2v_s_fast_6s": {"label": "Veo 3.1 Fast · I2V · 6s", "mode": "i2v", "credits": 20},
    "veo_3_1_i2v_s_fast_6s_fl": {"label": "Veo 3.1 Fast · First+Last · 6s", "mode": "fl", "credits": 20},
    "veo_3_1_t2v_lite_4s": {"label": "Veo 3.1 Lite · T2V · 4s", "mode": "t2v", "credits": 10},
    "veo_3_1_i2v_s_lite_4s": {"label": "Veo 3.1 Lite · I2V · 4s", "mode": "i2v", "credits": 10},
    "veo_3_1_i2v_s_lite_4s_fl": {"label": "Veo 3.1 Lite · First+Last · 4s", "mode": "fl", "credits": 10},
    "veo_3_1_t2v_lite_6s": {"label": "Veo 3.1 Lite · T2V · 6s", "mode": "t2v", "credits": 10},
    "veo_3_1_i2v_s_lite_6s": {"label": "Veo 3.1 Lite · I2V · 6s", "mode": "i2v", "credits": 10},
    "veo_3_1_i2v_s_lite_6s_fl": {"label": "Veo 3.1 Lite · First+Last · 6s", "mode": "fl", "credits": 10},
    "veo_3_1_t2v_lite_4s_low_priority": {"label": "Veo 3.1 Lite [Low] · T2V · 4s", "mode": "t2v", "credits": 0},
    "veo_3_1_i2v_s_lite_4s_low_priority": {"label": "Veo 3.1 Lite [Low] · I2V · 4s", "mode": "i2v", "credits": 0},
    "veo_3_1_i2v_s_lite_4s_fl_low_priority": {"label": "Veo 3.1 Lite [Low] · First+Last · 4s", "mode": "fl", "credits": 0},
    "veo_3_1_t2v_lite_6s_low_priority": {"label": "Veo 3.1 Lite [Low] · T2V · 6s", "mode": "t2v", "credits": 0},
    "veo_3_1_i2v_s_lite_6s_low_priority": {"label": "Veo 3.1 Lite [Low] · I2V · 6s", "mode": "i2v", "credits": 0},
    "veo_3_1_i2v_s_lite_6s_fl_low_priority": {"label": "Veo 3.1 Lite [Low] · First+Last · 6s", "mode": "fl", "credits": 0},
    "veo_3_1_t2v_quality_4s": {"label": "Veo 3.1 Quality · T2V · 4s", "mode": "t2v", "credits": 100},
    "veo_3_1_i2v_s_quality_4s": {"label": "Veo 3.1 Quality · I2V · 4s", "mode": "i2v", "credits": 100},
    "veo_3_1_i2v_s_quality_4s_fl": {"label": "Veo 3.1 Quality · First+Last · 4s", "mode": "fl", "credits": 100},
    "veo_3_1_t2v_quality_6s": {"label": "Veo 3.1 Quality · T2V · 6s", "mode": "t2v", "credits": 100},
    "veo_3_1_i2v_s_quality_6s": {"label": "Veo 3.1 Quality · I2V · 6s", "mode": "i2v", "credits": 100},
    "veo_3_1_i2v_s_quality_6s_fl": {"label": "Veo 3.1 Quality · First+Last · 6s", "mode": "fl", "credits": 100},
    # Upsampler
    "veo_3_1_upsampler_1080p": {"label": "Veo 3.1 · Upsample 1080p", "mode": "upsample", "credits": 0},
    "veo_3_1_upsampler_4k":    {"label": "Veo 3.1 · Upsample 4K",    "mode": "upsample", "credits": 50},
}

# --- Omni 1.1 Flash (abra_*) ---------------------------------------------------
# MOI CHE DO MOT KEY RIENG, ca 720p lan 360p (catalog HTrJv 2026-11-10). Truoc day abra_t2v_*
# duoc danh dau "da che do" -> kem anh ma khong gui mode thi backend suy ra i2v/r2v va gui key
# t2v toi endpoint i2v/r2v -> Google 400 INVALID_ARGUMENT (2026-11-06). Credit = catalog (3 tier nhu nhau).
_OMNI11_CREDITS = {4: (7, 4), 6: (10, 5), 8: (12, 6), 10: (15, 7)}   # dur -> (720p, 360p)
for _mode, _lbl, _fmt in (
    ("t2v", "Text-to-Video",      "abra_t2v_{d}s{p}"),
    ("i2v", "Image-to-Video",     "abra_i2v_{d}s{p}"),
    ("r2v", "Reference-to-Video", "abra_r2v_{d}s{p}"),
    ("fl",  "First + Last",       "omni_flash_i2v_{d}s_first_last{p}"),
):
    for _d, (_c720, _c360) in _OMNI11_CREDITS.items():
        for _p360 in (False, True):
            VIDEO_MODELS[_fmt.format(d=_d, p="_360p" if _p360 else "")] = {
                "label": f"Omni 1.1 Flash · {_lbl} · {_d}s · {'360p' if _p360 else '720p'}",
                "mode": _mode,
                "credits": _c360 if _p360 else _c720,
            }
VIDEO_MODELS["abra_edit"] = {"label": "Omni 1.1 Flash · Edit video (V2V) · 720p", "mode": "edit", "credits": 20}
VIDEO_MODELS["abra_edit_360p"] = {"label": "Omni 1.1 Flash · Edit video (V2V) · 360p", "mode": "edit", "credits": 10}

# --- Omni 1.2 Flash (macaron_cookie_*) — them 2026-11-06 ---------------------
# Google dat ten noi bo "Omni 1.2 Flash" = ho key macaron_cookie_* (xac nhan tu
# catalog RPC HTrJv). KHAC Omni 1.1 (abra_*, mot key dung chung moi che do): moi
# che do mot key rieng, first+last la _i2v_fl_ (khong phai _first_last nhu 1.1).
# Bat theo TUNG tai khoan (vd dinhvanvu.sd7 co, hphungvan359 cung tier2 thi khong)
# — tai khoan chua duoc mo gui key nay -> Google 404 -> MODEL_NOT_AVAILABLE.
# credits = cong thuc catalog (720p=dur*3 hoac (dur-5)*6; 360p=dur*1 hoac (dur-5)*2).
# Da do khop voi phi THUC Google tru (2026-11-06, tier2): t2v_4s_360p=4, t2v_8s_360p=8.
# Extend (keo dai video, 3-10s, chi tier 2/3): UI goi batchexecute fZytfe voi
# [[null, mediaId, 0, 96], prompt] + "macaron_cookie_extend_4s_360p" (capture 2026-11-10);
# REST tuong ung la video:batchAsyncGenerateVideoExtendVideo (dung videoInput nhu edit).
def _omni12_credits(dur: int, p360: bool) -> int:
    base = dur if dur <= 10 else (dur - 5) * 2
    return base if p360 else base * 3


for _mode, _lbl, _infix, _durs in (
    ("t2v", "Text-to-Video",      "t2v",     range(3, 16)),
    ("i2v", "Image-to-Video",     "i2v",     range(3, 16)),
    ("r2v", "Reference-to-Video", "r2v",     range(3, 16)),
    ("fl",  "First + Last",       "i2v_fl",  range(3, 11)),
    ("extend", "Extend video",    "extend",  range(3, 11)),
):
    for _d in _durs:
        for _p360 in (False, True):
            _res = "360p" if _p360 else "720p"
            VIDEO_MODELS[f"macaron_cookie_{_infix}_{_d}s{'_360p' if _p360 else ''}"] = {
                "label": f"Omni 1.2 Flash · {_lbl} · {_d}s · {_res}",
                "mode": _mode,
                "credits": _omni12_credits(_d, _p360),
            }
for _p360 in (False, True):
    VIDEO_MODELS[f"macaron_cookie_edit{'_360p' if _p360 else ''}"] = {
        "label": f"Omni 1.2 Flash · Edit video (V2V) · {'360p' if _p360 else '720p'}",
        "mode": "edit",
        "credits": 0,
    }

# Voice preset cho referenceAudio (gui [{"mediaId": "<ten>"}], chi r2v / edit). Lay tu tab
# "Giong noi" cua UI Flow 2026-11-10 (30 giong Gemini TTS). Google tra cuu ten nhu entity:
# "zephyr", "puck" OK; ten sai -> 404 (VOICE_NOT_FOUND). Flow KHONG co upload file audio:
# giong rieng = preset + mo ta dac diem, luu thanh "giong noi moi" tren server.
VOICE_PRESETS: Dict[str, str] = {
    "achernar": "Female, soft, high pitch",
    "achird": "Male, friendly, mid pitch",
    "algenib": "Male, gravelly, low pitch",
    "algieba": "Male, easy-going, mid-low pitch",
    "alnilam": "Male, firm, mid-low pitch",
    "aoede": "Female, breezy, mid pitch",
    "autonoe": "Female, bright, mid pitch",
    "callirrhoe": "Female, easy-going, mid pitch",
    "charon": "Male, informative, lower pitch",
    "despina": "Female, smooth, mid pitch",
    "enceladus": "Male, breathy, lower pitch",
    "erinome": "Female, clear, mid pitch",
    "fenrir": "Male, excitable, younger pitch",
    "gacrux": "Female, mature, mid pitch",
    "iapetus": "Male, clear, mid-low pitch",
    "kore": "Female, firm, mid pitch",
    "laomedeia": "Female, upbeat, mid-high pitch",
    "leda": "Female, youthful, mid-high pitch",
    "orus": "Male, firm, mid-low pitch",
    "puck": "Male, upbeat, mid pitch",
    "pulcherrima": "Ungendered, forward, mid-high pitch",
    "rasalgethi": "Male, informative, mid pitch",
    "sadachbia": "Male, lively, low pitch",
    "sadaltager": "Male, knowledgeable, mid pitch",
    "schedar": "Male, even, mid-low pitch",
    "sulafat": "Female, warm, mid pitch",
    "umbriel": "Male, smooth, lower pitch",
    "vindemiatrix": "Female, gentle, mid pitch",
    "zephyr": "Female, bright, mid-high pitch",
    "zubenelgenubi": "Male, casual, mid-low pitch",
}


VIDEO_ENDPOINTS = {
    "t2v":      "video:batchAsyncGenerateVideoText",
    "i2v":      "video:batchAsyncGenerateVideoStartImage",
    "fl":       "video:batchAsyncGenerateVideoStartAndEndImage",
    "r2v":      "video:batchAsyncGenerateVideoReferenceImages",
    "edit":     "video:batchAsyncGenerateVideoEditVideo",
    "upsample": "video:batchAsyncGenerateVideoUpsampleVideo",
    "extend":   "video:batchAsyncGenerateVideoExtendVideo",
}


def _omni_mode_key(t2v_key: str, mode: str) -> Optional[str]:
    """Key Omni dung cho `mode` cung thoi luong / do phan giai voi key t2v.

    None = khong phai key t2v cua Omni (khong kiem tra); "" = Omni nhung khong co key cho che do do
    (vd first+last chi toi 10s). Chi de GOI Y trong loi — backend khong tu doi key client gui.
    """
    m = re.fullmatch(r"(abra|macaron_cookie)_t2v_(\d+)s(_360p)?", t2v_key)
    if not m:
        return None
    fam, d, p = m.group(1), m.group(2), m.group(3) or ""
    cand = {
        "i2v": f"{fam}_i2v_{d}s{p}",
        "r2v": f"{fam}_r2v_{d}s{p}",
        "fl": (f"omni_flash_i2v_{d}s_first_last{p}" if fam == "abra" else f"{fam}_i2v_fl_{d}s{p}"),
        "edit": f"{fam}_edit{p}",
        "extend": f"{fam}_extend_{d}s{p}",
    }.get(mode, "")
    return cand if cand in VIDEO_MODELS else ""


def _model_info(key: str) -> dict:
    info = VIDEO_MODELS.get(key)
    if not info:
        raise HTTPException(400, detail={
            "success": False, "error": "UNKNOWN_VIDEO_MODEL",
            "message": f"videoModelKey '{key}' khong co trong registry V3.",
            "hint": "GET /api/flow/v3/models de xem danh sach hop le.",
        })
    return info


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _relaunch_chrome_and_mint(minter, action: str, restart: bool) -> str:
    """Bat (restart=False) hoac kill + bat lai (restart=True) Chrome cua instance roi mint lai.

    restart=False: Chrome chua chay / da bi dong (khong noi duoc cong CDP) -> ensure_chrome.
    restart=True: Chrome treo renderer (CDP con nghe, tab khong chay JS) -> ensure_chrome
    khong du vi cong CDP van dang nghe, phai kill roi bat lai.
    """
    services = getattr(get_captcha_service(), "_services", None) or []
    if not services:
        raise RuntimeError("khong co captcha service de bat Chrome")
    from ..captcha.service import _executor
    loop = asyncio.get_running_loop()
    await minter.close()
    start = services[0].restart_chrome if restart else services[0].ensure_chrome
    port = await loop.run_in_executor(_executor, start)
    logger.info("V3: da %s Chrome tren CDP port %s, mint lai",
                "khoi dong lai" if restart else "bat", port)
    minter.cdp_port = port
    return await minter.mint(action)


def _chrome_unreachable(e: BaseException) -> bool:
    """Khong noi duoc cong CDP (Chrome chua chay / da bi dong)."""
    return isinstance(e, (aiohttp.ClientConnectorError, ConnectionError, OSError))


def _not_logged_in_http(e: BaseException, minter) -> HTTPException:
    return HTTPException(503, detail={
        "success": False, "error": "FLOW_NOT_LOGGED_IN",
        "message": str(e),
        "hint": ("Mo Chrome cua profile nay va dang nhap Google Flow. "
                 "Chua dang nhap thi flow.google.com chuyen ve /about va "
                 "khong nap reCAPTCHA nen khong the mint token."),
        "cdpPort": minter.cdp_port,
    })


async def _mint(action: str, use_pool: bool = True) -> str:
    """Mint reCAPTCHA token bang ban goc (khong bi Flow dau doc)."""
    from ..captcha import remote
    from ..captcha.pristine import NotLoggedInError
    minter = get_pristine_minter()
    try:
        if remote.enabled():
            return await remote.mint_remote(action)
        token = await _timed_mint(minter, action, use_pool)  # pool mint san neu FC_MINT_POOL_SIZE > 0
        await _capture_browser_headers(minter)   # header goi Google = trinh duyet da mint
        return token
    except NotLoggedInError as e:
        raise _not_logged_in_http(e, minter)
    except Exception as e:
        # Tab Flow khong chay JS (RendererHungError, xem pristine._ensure_ready_unlocked):
        # thu lai vo ich, moi lan ton ~40s -> kill + bat lai Chrome. Khong noi duoc cong
        # CDP (Chrome chua chay / bi dong): bat Chrome. Roi mint lai, nhu V2 _mint_recaptcha.
        hung = isinstance(e, RendererHungError)
        if not hung and not _chrome_unreachable(e):
            raise HTTPException(503, detail={
                "success": False, "error": "RECAPTCHA_MINT_FAILED",
                "message": str(e),
                "hint": "Can mot Chrome dang chay voi --remote-debugging-port va da dang nhap Flow.",
            })
        logger.warning("V3: %r -> %s Chrome roi mint lai", e, "khoi dong lai" if hung else "bat")
        try:
            token = await _relaunch_chrome_and_mint(minter, action, restart=hung)
            await _capture_browser_headers(minter)
            return token
        except NotLoggedInError as e3:
            raise _not_logged_in_http(e3, minter)
        except Exception as e2:
            raise HTTPException(503, detail={
                "success": False,
                "error": "CHROME_RENDERER_HUNG" if hung else "CHROME_NOT_RUNNING",
                "message": f"{e}; {'khoi dong lai' if hung else 'bat'} Chrome that bai: {e2!r}",
                "hint": "Dong Chrome cua profile nay (cong CDP ben duoi) roi mo lai.",
                "cdpPort": minter.cdp_port,
            })


def _ctx(project_id: str, recaptcha_token: str,
         paygate_tier: str = "PAYGATE_TIER_TWO") -> dict:
    ctx: dict = {
        "recaptchaContext": {
            "token": recaptcha_token,
            "applicationType": "RECAPTCHA_APPLICATION_TYPE_WEB",
        },
        "projectId": project_id,
        "tool": "PINHOLE",
        "sessionId": f";{int(time.time() * 1000)}",
    }
    if paygate_tier:
        ctx["userPaygateTier"] = paygate_tier
    return ctx


# userPaygateTier trong clientContext. Enum cua Flow (bundle UI 2026-10-09):
# 1 = PAYGATE_TIER_ONE (Pro), 2 = PAYGATE_TIER_TWO (Ultra). Truoc day V3 luon gui TIER_TWO,
# ke ca voi tai khoan Pro. Gio: client gui paygateTier thi dung, khong thi tu doc tu /v1/credits.
DEFAULT_PAYGATE_TIER = "PAYGATE_TIER_TWO"
PAYGATE_ALIASES = {
    "pro": "PAYGATE_TIER_ONE", "one": "PAYGATE_TIER_ONE", "1": "PAYGATE_TIER_ONE",
    "tier_one": "PAYGATE_TIER_ONE",
    "ultra": "PAYGATE_TIER_TWO", "two": "PAYGATE_TIER_TWO", "2": "PAYGATE_TIER_TWO",
    "tier_two": "PAYGATE_TIER_TWO",
}


def _normalize_paygate(value: Optional[str]) -> Optional[str]:
    """'pro' / 'ultra' / 'PAYGATE_TIER_ONE' ... -> ten day du. '' / 'auto' -> None (tu doc)."""
    v = (value or "").strip()
    if not v or v.lower() == "auto":
        return None
    if v.upper().startswith("PAYGATE_TIER_"):
        return v.upper()
    tier = PAYGATE_ALIASES.get(v.lower())
    if not tier:
        raise HTTPException(400, detail={
            "success": False, "error": "INVALID_PAYGATE_TIER",
            "message": f"paygateTier '{value}' khong hop le.",
            "valid": ["auto", "pro", "ultra", "PAYGATE_TIER_ONE", "PAYGATE_TIER_TWO"],
        })
    return tier


def _credits_headers(token: str, cookies: str = "") -> dict:
    headers = {
        "Authorization": f"Bearer {token}",
        "Origin": "https://labs.google",
        "Referer": "https://labs.google/fx/tools/flow",
        "Content-Type": "text/plain;charset=UTF-8",
        "User-Agent": UA,
        "accept": "*/*",
    }
    if cookies:
        headers["Cookie"] = cookies
    return headers


async def _fetch_paygate(token: str, cookies: str = "") -> Optional[str]:
    """Doc tier that cua tai khoan tu GET /v1/credits (Google tra field 'tier')."""
    async with aiohttp.ClientSession() as s:
        async with s.get(CREDITS_URL, headers=_credits_headers(token, cookies),
                         timeout=aiohttp.ClientTimeout(total=15)) as resp:
            if resp.status != 200:
                logger.warning("V3: doc paygate tier that bai HTTP %s", resp.status)
                return None
            data = await resp.json(content_type=None)
    tier = data.get("userPaygateTier") or data.get("tier") or data.get("paygateTier")
    return tier if isinstance(tier, str) and tier.startswith("PAYGATE_TIER_") else None


async def _resolve_paygate(req, token: str) -> str:
    """paygateTier client gui > /v1/credits (doc moi request, khong cache) > mac dinh TIER_TWO."""
    explicit = _normalize_paygate(getattr(req, "paygateTier", None))
    if explicit:
        return explicit
    if not token:
        return DEFAULT_PAYGATE_TIER
    try:
        tier = await _fetch_paygate(token, getattr(req, "cookies", "") or "")
    except Exception as e:
        logger.warning("V3: doc paygate tier loi: %s", e)
        tier = None
    return tier or DEFAULT_PAYGATE_TIER


def _seed(explicit: Optional[int]) -> int:
    return explicit if explicit is not None else int(time.time() * 1000) % 1000000


def _register(req) -> tuple[str, str]:
    """Luu session neu client gui kem, roi chon session dung."""
    if getattr(req, "cookies", "") and req.projectId and req.projectId != "auto":
        _token_store[req.projectId] = TokenSession(req.accessToken, req.cookies)
    return _pick_session(req.projectId, req.accessToken)


# mediaId -> projectId da tao ra no. Thao tac tren media da ton tai (status,
# upscale) PHAI goi dung project chu so huu; neu de "auto" xoay vong sang project
# khac thi Google tra "Media not found" -> client tuong that bai.
_media_owner: Dict[str, str] = {}
_MEDIA_OWNER_MAX = 5000


def _remember_media(project_id: str, *media_ids: Optional[str]):
    for mid in media_ids:
        if mid:
            _media_owner[mid] = project_id
    if len(_media_owner) > _MEDIA_OWNER_MAX:          # chong phinh bo nho
        for k in list(_media_owner)[:len(_media_owner) - _MEDIA_OWNER_MAX]:
            _media_owner.pop(k, None)


def _sessions_for_media(req, media_ids: List[str]) -> List[tuple[str, str]]:
    """Danh sach (projectId, token) can thu, theo thu tu uu tien.

    1. projectId client chi dinh -> dung dung cai do, khong xoay vong.
    2. Da biet chu so huu cua media -> dung project do.
    3. Con lai: thu LAN LUOT moi session (khong phai round-robin mot cai roi thoi).
    """
    pid = getattr(req, "projectId", "") or ""
    if pid and pid != "auto":
        return [_register(req)]

    ordered: List[tuple[str, str]] = []
    seen = set()
    for mid in media_ids:
        owner = _media_owner.get(mid)
        if owner and owner not in seen and owner in _token_store:
            ordered.append((owner, _token_store[owner].access_token))
            seen.add(owner)
    for opid, sess in _token_store.items():
        if opid not in seen and sess.access_token:
            ordered.append((opid, sess.access_token))
            seen.add(opid)
    if not ordered:
        ordered.append(_register(req))
    return ordered


def _register_owning(req, media_id: str) -> tuple[str, str]:
    """Nhu _register nhung uu tien project DA TAO ra media_id.

    Dung cho upscale: media phai thuoc project duoc goi, khong the xoay vong.
    """
    pid = getattr(req, "projectId", "") or ""
    if (not pid or pid == "auto") and media_id:
        owner = _media_owner.get(media_id)
        if owner and owner in _token_store:
            logger.info("V3: media %s thuoc project %s", media_id[:8], owner[:8])
            return owner, _token_store[owner].access_token
    return _register(req)


def _media_not_found(meta: dict) -> bool:
    """Google bao 'Media not found' = hoi nham project, KHONG phai job that bai."""
    st = (meta.get("mediaStatus", {}) or {})
    msg = ((st.get("error") or {}).get("message") or "")
    reasons = " ".join(st.get("failureReasons") or [])
    return "not found" in (msg + " " + reasons).lower()


async def _resolve_image_b64(b64: Optional[str], url: Optional[str]) -> Optional[str]:
    if url:
        data = await _download_image_url(url)
        return base64.b64encode(data).decode()
    if b64:
        # Client hay gui nguyen data URI ("data:image/jpeg;base64,....") -> Google
        # bao "Base64 decoding failed". Bo tien to va khoang trang thua.
        if b64.startswith("data:"):
            b64 = b64.split(",", 1)[-1]
        b64 = b64.strip().replace("\n", "").replace("\r", "")
    return b64


VIDEO_FPS = 24


async def _source_end_frame(token: str, project_id: str, media_id: str) -> Optional[int]:
    """So frame cua video nguon (24fps) tu dimensions.length ("4s"); None neu khong doc duoc."""
    try:
        r = await _flow_request("POST", f"{FLOW_API_BASE}/video:batchCheckAsyncVideoGenerationStatus",
                                token, {"media": [{"name": media_id, "projectId": project_id}]},
                                project_id=project_id)
    except HTTPException as e:
        logger.warning("V3: khong doc duoc do dai video nguon %s (HTTP %s)", media_id[:8], e.status_code)
        return None
    length = ((((r.get("media") or [{}])[0].get("video") or {}).get("dimensions") or {})
              .get("length") or "")
    try:
        return round(float(length.rstrip("s")) * VIDEO_FPS) if length.endswith("s") else None
    except ValueError:
        return None


async def _wait_video_ready(token: str, project_id: str, media_id: str,
                            timeout_s: float = 120, interval_s: float = 3) -> int:
    """Doi video vua upload chuyen sang SUCCESSFUL. Tra ve so ms da doi.

    Video upload xong o PENDING ~40s (do 2026-10-10: upload xong 8s, san sang 48s). Gui edit
    luc con PENDING -> Google nhan job roi FAILED (code 13) khong ghi ly do.
    """
    t0 = time.monotonic()
    body = {"media": [{"name": media_id, "projectId": project_id}]}
    status = ""
    while True:
        try:
            r = await _flow_request("POST", f"{FLOW_API_BASE}/video:batchCheckAsyncVideoGenerationStatus",
                                    token, body, project_id=project_id)
            meta = ((r.get("media") or [{}])[0].get("mediaMetadata") or {})
            # vua upload co the chua hien ra ("Media not found") -> coi nhu chua san sang
            status = ("" if _media_not_found(meta)
                      else (meta.get("mediaStatus") or {}).get("mediaGenerationStatus", ""))
        except HTTPException as e:
            if e.status_code not in (429,) and e.status_code < 500:
                raise
            logger.warning("V3: check video nguon %s loi HTTP %s, thu lai", media_id[:8], e.status_code)
        if status == "MEDIA_GENERATION_STATUS_SUCCESSFUL":
            waited = int((time.monotonic() - t0) * 1000)
            logger.info("V3: video nguon %s san sang sau %dms", media_id[:8], waited)
            return waited
        if status in ("MEDIA_GENERATION_STATUS_FAILED", "MEDIA_GENERATION_STATUS_BLOCKED"):
            raise HTTPException(400, detail={
                "success": False, "error": "VIDEO_UPLOAD_FAILED",
                "message": "Google khong xu ly duoc video nguon (%s)." % status,
                "videoMediaId": media_id,
            })
        if time.monotonic() - t0 > timeout_s:
            raise HTTPException(504, detail={
                "success": False, "error": "VIDEO_UPLOAD_NOT_READY",
                "message": f"Video nguon chua san sang sau {timeout_s:.0f}s (trang thai: {status or 'chua thay'}).",
                "videoMediaId": media_id,
                "hint": "Thu lai bang videoMediaId nay sau it phut (khong can upload lai).",
            })
        await asyncio.sleep(interval_s)


async def _upload_image_for_video(
    token: str, project_id: str, image_b64: str, mime_type: str = "image/jpeg",
) -> str:
    """Upload anh dung lam start/end frame hoac reference cho video.

    Dung chung payload day du cua V1 (_upload_reference_image: fileName, mimeType,
    isHidden, isUserUploaded, sessionId). Da test 2026-09-29: mediaId tra ve chay
    duoc voi batchAsyncGenerateVideoStartImage (I2V SUCCESSFUL).
    Payload toi gian {"clientContext", "imageBytes"} (khong mimeType) -> Google 400.
    """
    return await _upload_reference_image(token, project_id, image_b64, mime_type or "image/jpeg",
                                         mint_fn=_mint)


async def _missing_media(token: str, project_id: str, media_ids: list) -> list:
    """mediaId ma tai khoan nay khong thay (cua tai khoan khac / da xoa). Mien phi, khong can reCAPTCHA.

    Do 2026-12-16: media cua tai khoan khac hoac khong ton tai -> "Media not found."; anh cua chinh
    tai khoan (ca project khac) -> "Operation data for media not found.". Khong hoi duoc -> [].
    """
    ids = list(dict.fromkeys(m for m in media_ids if m))
    if not ids:
        return []
    try:
        r = await _flow_request("POST", f"{FLOW_API_BASE}/video:batchCheckAsyncVideoGenerationStatus",
                                token, {"media": [{"name": m, "projectId": project_id} for m in ids]},
                                project_id=project_id)
    except HTTPException:
        return []
    return [m.get("name") for m in (r.get("media") or [])
            if ((((m.get("mediaMetadata") or {}).get("mediaStatus") or {}).get("error") or {})
                .get("message") or "").strip() == "Media not found."]


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------

class V3ImageGenerateRequest(BaseModel):
    accessToken: str = ""
    cookies: str = ""
    projectId: str = "auto"
    promptText: str
    imageModel: str = "GEM_PIX_2"
    aspectRatio: str = "IMAGE_ASPECT_RATIO_LANDSCAPE"
    seed: Optional[int] = None
    count: int = 1
    referenceImages: Optional[List[ImageReference]] = None
    referenceMediaIds: Optional[List[str]] = None   # media da co tren Flow: dung thang, khong upload
    paygateTier: Optional[str] = None      # pro | ultra | PAYGATE_TIER_ONE/TWO; bo trong = tu doc /v1/credits
    # NB3 (BELUGA_THINKING_MED) only
    thinkingLevel: Optional[str] = None    # low | medium | high
    imageResolution: Optional[str] = None  # 1k | 2k


class V3ImageUpscaleRequest(BaseModel):
    accessToken: str = ""
    cookies: str = ""
    projectId: str = "auto"
    mediaId: str
    targetResolution: str = "UPSAMPLE_IMAGE_RESOLUTION_4K"
    paygateTier: Optional[str] = None      # pro | ultra | PAYGATE_TIER_ONE/TWO; bo trong = tu doc /v1/credits


_SEGMENT_ACTIONS = ("prompt", "remove", "recolor", "removeBackground", "extract")
_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


class V3SegmentEdit(BaseModel):
    box: List[int]                     # [ymin, xmin, ymax, xmax], chuan hoa 0..1000
    label: str = ""                    # nhan vung, vd "Dog" (tu /images/segments)
    priority: Optional[int] = None     # = category cua /images/segments; UI gui kem
    action: str = "prompt"             # prompt | remove | recolor | removeBackground | extract
    prompt: Optional[str] = None       # bat buoc khi action=prompt
    hexColor: Optional[str] = None     # bat buoc khi action=recolor, vd "#10B981"


class V3ImageEditRequest(BaseModel):
    accessToken: str = ""
    cookies: str = ""
    projectId: str = "auto"
    mediaId: str                       # anh goc
    edits: List[V3SegmentEdit]
    imageModel: Optional[str] = None   # bo trong = model cua anh goc
    aspectRatio: Optional[str] = None  # bo trong = ti le cua anh goc
    seed: Optional[int] = None
    count: int = 1
    paygateTier: Optional[str] = None
    thinkingLevel: Optional[str] = None    # NB3: low | medium | high
    imageResolution: Optional[str] = None  # NB3: 1k | 2k
    sameWorkflow: bool = True          # gan ket qua vao lich su edit cua anh goc (nhu UI)


class V3ImageSegmentsRequest(BaseModel):
    cookies: str = ""                  # cookie Google cua tai khoan so huu anh
    projectId: str = "auto"
    mediaId: str


class V3VideoGenerateRequest(BaseModel):
    accessToken: str = ""
    cookies: str = ""
    projectId: str = "auto"
    promptText: str
    videoModelKey: str = "veo_3_1_t2v_fast"
    mode: Optional[str] = None             # ep che do: t2v|i2v|fl|r2v|edit|extend (mac dinh suy tu model)
    aspectRatio: Optional[str] = None      # tu suy ra tu model neu bo trong
    seed: Optional[int] = None
    # i2v / fl
    startImageBase64: Optional[str] = None
    startImageUrl: Optional[str] = None
    startImageMediaId: Optional[str] = None   # anh da co tren Flow: dung thang, khong upload
    startImageMimeType: str = "image/jpeg"
    startImageAspectRatio: str = "IMAGE_ASPECT_RATIO_LANDSCAPE"
    endImageBase64: Optional[str] = None
    endImageUrl: Optional[str] = None
    endImageMediaId: Optional[str] = None     # anh da co tren Flow: dung thang, khong upload
    endImageMimeType: str = "image/jpeg"
    endImageAspectRatio: str = "IMAGE_ASPECT_RATIO_LANDSCAPE"
    # r2v / edit
    referenceImages: Optional[List[ReferenceImage]] = None
    referenceMediaIds: Optional[List[str]] = None   # anh da co tren Flow lam reference: dung thang, khong upload
    referenceVideos: Optional[List[ReferenceVideo]] = None
    referenceAudio: Optional[str] = None
    videoMediaId: str = ""
    videoUrl: Optional[str] = None
    startFrameIndex: int = 0
    endFrameIndex: int = 240
    paygateTier: Optional[str] = None      # pro | ultra | PAYGATE_TIER_ONE/TWO; bo trong = tu doc /v1/credits


class V3VideoUpscaleRequest(BaseModel):
    accessToken: str = ""
    cookies: str = ""
    projectId: str = "auto"
    videoMediaId: str
    videoModelKey: str = "veo_3_1_upsampler_1080p"
    aspectRatio: str = "VIDEO_ASPECT_RATIO_LANDSCAPE"
    seed: Optional[int] = None
    paygateTier: Optional[str] = None      # pro | ultra | PAYGATE_TIER_ONE/TWO; bo trong = tu doc /v1/credits


class V3ImageUploadRequest(BaseModel):
    accessToken: str = ""
    cookies: str = ""
    projectId: str = "auto"
    imageBase64: Optional[str] = None     # base64 thuan hoac data URI
    imageUrl: Optional[str] = None
    mimeType: str = "image/jpeg"


class V3StatusOperation(BaseModel):
    operationName: str
    sceneId: str = ""


class V3VideoStatusRequest(BaseModel):
    accessToken: str = ""
    cookies: str = ""
    projectId: str = "auto"
    mediaIds: Optional[List[str]] = None
    operations: Optional[List[V3StatusOperation]] = None


class V3CreditsRequest(BaseModel):
    accessToken: str = ""
    cookies: str = ""
    projectId: str = "auto"


# ---------------------------------------------------------------------------
# Meta endpoints
# ---------------------------------------------------------------------------

@router.get("/models")
async def list_models():
    """Danh sach model anh + video kem mode va so credit."""
    return {
        "success": True,
        "imageModels": [
            {"key": k, **{kk: vv for kk, vv in v.items()}}
            for k, v in IMAGE_MODELS.items()
        ],
        "videoModels": [
            {"key": k, **v, "endpoint": VIDEO_ENDPOINTS[v["mode"]]}
            for k, v in VIDEO_MODELS.items()
        ],
        "modes": {
            "t2v": "Text-to-Video — chi can promptText",
            "i2v": "Image-to-Video — can startImageBase64/startImageUrl/startImageMediaId",
            "fl": "First+Last frame — can startImage* va endImage* (Base64/Url/MediaId)",
            "r2v": "Reference-to-Video — can referenceImages[] hoac referenceMediaIds[]",
            "edit": "Edit video (V2V) — can videoMediaId hoac videoUrl",
            "extend": "Keo dai video — can videoMediaId hoac videoUrl; ket qua = video nguon + N giay",
            "upsample": "Upsample video — dung /videos/upscale",
        },
    }


@router.get("/captcha/status")
async def captcha_status():
    """Kiem tra minter da san sang chua (co bat duoc ban goc execute khong)."""
    from ..captcha import remote
    t0 = time.time()
    if remote.enabled():
        try:
            st = await remote.service_status()
        except Exception as e:
            return {"success": False, "ready": False, "error": str(e), "mintService": True,
                    "elapsedMs": int((time.time() - t0) * 1000)}
        ready = any(s.get("state") == "ready" for s in st.get("slots", []))
        return {"success": True, "ready": ready, "mintService": st,
                "elapsedMs": int((time.time() - t0) * 1000)}
    from ..captcha.proxy import get_proxy_manager
    mgr = get_proxy_manager()
    diag = {"proxy": mgr.health() if mgr else None,                 # suc khoe proxy cua instance
            "accountGuard": get_account_guard().snapshot()}          # project dang bi tam chan
    minter = get_pristine_minter()
    try:
        ready = await minter.ensure_ready()
    except Exception as e:
        return {"success": False, "ready": False, "error": str(e), "cdpPort": minter.cdp_port, **diag,
                "elapsedMs": int((time.time() - t0) * 1000)}
    from ..captcha.local_pool import get_local_pool
    pool = get_local_pool()
    return {"success": True, "ready": ready, "cdpPort": minter.cdp_port,
            # {action: {ready, inFlight, servedPool, servedLive, expired, ...}}; None = pool tat
            "pool": pool.info() if pool else None, **diag,
            "elapsedMs": int((time.time() - t0) * 1000)}


@router.get("/voices")
async def list_voices():
    """Voice preset dung cho referenceAudio (mode r2v / edit). Flow khong co upload file audio."""
    return {
        "success": True,
        "field": "referenceAudio",
        "modes": ["r2v", "edit"],
        "voices": [{"name": k, "description": v} for k, v in VOICE_PRESETS.items()],
    }


@router.post("/captcha/token")
async def captcha_token(action: str = "IMAGE_GENERATION"):
    """Mint thu mot token — tien cho viec debug."""
    t0 = time.time()
    token = await _mint(action)
    return {"success": True, "action": action, "tokenLength": len(token),
            "tokenHead": token[:32], "elapsedMs": int((time.time() - t0) * 1000)}


@router.post("/credits")
async def get_credits(req: V3CreditsRequest):
    """So credit con lai cua tai khoan.

    Luu y: endpoint nay dung Authorization: Bearer <access_token>.
    Dang `?key=<access_token>` KHONG duoc ho tro (tra 401 API keys are not supported).
    """
    project_id, token = _register(req)
    t0 = time.time()
    headers = _credits_headers(token, req.cookies)
    async with aiohttp.ClientSession() as s:
        async with s.get(CREDITS_URL, headers=headers,
                         timeout=aiohttp.ClientTimeout(total=60)) as resp:
            text = await resp.text()
            if resp.status != 200:
                raise HTTPException(resp.status, detail={
                    "success": False, "error": "CREDITS_FAILED",
                    "statusCode": resp.status, "body": text[:500],
                })
            import json as _json
            data = _json.loads(text)
    return {"success": True, "elapsedMs": int((time.time() - t0) * 1000), **data}


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------

def _bad_param(msg: str):
    raise HTTPException(400, detail={"success": False, "error": "INVALID_PARAM", "message": msg})


def _nb3_fields(image_model: str, thinking: Optional[str], resolution: Optional[str]) -> dict:
    """thinkingLevel/imageResolution -> enum so (Google tu choi chuoi). Chi NB3 dung duoc."""
    is_nb3 = image_model == "BELUGA_THINKING_MED"
    out: dict = {}
    if thinking:
        if not is_nb3:
            _bad_param("thinkingLevel chi dung voi BELUGA_THINKING_MED (Nano Banana 3)")
        if thinking not in ("low", "medium", "high"):
            _bad_param(f"thinkingLevel '{thinking}' khong hop le. Chon: low, medium, high")
        out["thinkingLevel"] = _THINKING_LEVEL_ENUM[thinking]
    if resolution:
        if not is_nb3:
            _bad_param("imageResolution chi dung voi BELUGA_THINKING_MED (Nano Banana 3)")
        if resolution not in ("1k", "2k"):
            _bad_param(f"imageResolution '{resolution}' khong hop le. Chon: 1k, 2k")
        out["imageResolution"] = _IMAGE_RESOLUTION_ENUM[resolution]
    return out


def _image_media_out(project_id: str, result: dict) -> list:
    media_out = []
    for m in result.get("media", []):
        gen = m.get("image", {}).get("generatedImage", {})
        media_out.append({
            "mediaName": m.get("name"),
            "mediaId": gen.get("mediaId"),
            "fifeUrl": gen.get("fifeUrl"),
            "seed": gen.get("seed"),
            "prompt": gen.get("prompt"),
            "aspectRatio": gen.get("aspectRatio"),
            "dimensions": m.get("image", {}).get("dimensions"),
        })
        _remember_media(project_id, m.get("name"), gen.get("mediaId"))
    return media_out


def _segment_edit_body(e: V3SegmentEdit, idx: int) -> dict:
    if len(e.box) != 4:
        _bad_param(f"edits[{idx}].box phai co 4 so [ymin, xmin, ymax, xmax]")
    ymin, xmin, ymax, xmax = e.box
    if not all(0 <= v <= 1000 for v in e.box) or ymin >= ymax or xmin >= xmax:
        _bad_param(f"edits[{idx}].box ngoai khoang 0..1000 hoac min >= max: {e.box}")
    segment: dict = {"boundingBox2d": {"ymin": ymin, "xmin": xmin, "ymax": ymax, "xmax": xmax}}
    if e.label:
        segment["label"] = e.label
    if e.priority is not None:
        segment["priority"] = e.priority
    out: dict = {"segments": [segment]}
    if e.action == "prompt":
        if not (e.prompt or "").strip():
            _bad_param(f"edits[{idx}]: action=prompt can 'prompt'")
        out["promptEdit"] = {"structuredPrompt": {"parts": [{"text": e.prompt}]}}
    elif e.action == "recolor":
        if not _HEX_COLOR_RE.match(e.hexColor or ""):
            _bad_param(f"edits[{idx}]: action=recolor can hexColor dang #RRGGBB")
        out["recolor"] = {"hexColor": e.hexColor}
    elif e.action in ("remove", "extract", "removeBackground"):
        out[e.action] = {}
    else:
        _bad_param(f"edits[{idx}].action '{e.action}' khong hop le. Chon: {', '.join(_SEGMENT_ACTIONS)}")
    return out


def _parse_segments(inner: Optional[str]) -> list:
    """CsdYNb: [[ [[ymin,xmin,ymax,xmax], label, category], ... ]]; null = 0."""
    if not inner:
        return []
    data = json.loads(inner)
    rows = data[0] if data and isinstance(data[0], list) else []
    out = []
    for row in rows:
        if not isinstance(row, list) or len(row) < 2:
            continue
        box = [int(v or 0) for v in (row[0] or [])][:4]
        out.append({
            "box": box + [0] * (4 - len(box)),       # [ymin, xmin, ymax, xmax], 0..1000
            "label": row[1],
            "category": row[2] if len(row) > 2 else None,
        })
    return out


@router.post("/images/generate")
async def v3_generate_image(req: V3ImageGenerateRequest):
    """Tao anh. Ho tro referenceImages (i2i) va count > 1."""
    t0 = time.time()
    request_id = str(uuid.uuid4())
    ref_media_ids = [m.strip() for m in (req.referenceMediaIds or []) if m and m.strip()]
    # media co san phai dung project da tao ra no (nhu upscale), khong xoay vong "auto"
    project_id, token = (_register_owning(req, ref_media_ids[0]) if ref_media_ids
                         else _register(req))
    get_account_guard().check(project_id)   # tai khoan dang bi tam chan -> 429 truoc khi mint

    image_model = _resolve_image_model(req.imageModel)
    if image_model not in IMAGE_MODELS:
        raise HTTPException(400, detail={
            "success": False, "error": "UNKNOWN_IMAGE_MODEL",
            "message": f"imageModel '{req.imageModel}' khong hop le.",
            "valid": list(IMAGE_MODELS),
        })
    if not req.promptText.strip():
        raise HTTPException(400, detail={
            "success": False, "error": "INVALID_PROMPT",
            "message": "promptText khong duoc de trong",
        })

    is_nb3 = image_model == "BELUGA_THINKING_MED"
    nb3 = _nb3_fields(image_model, req.thinkingLevel, req.imageResolution)

    image_inputs: list = []
    if req.referenceImages:
        ref_ids = await asyncio.gather(*[
            _upload_image_ref(token, project_id, r, mint_fn=_mint) for r in req.referenceImages
        ])
        image_inputs = [
            {"name": rid, "imageInputType": "IMAGE_INPUT_TYPE_REFERENCE"} for rid in ref_ids
        ]
    image_inputs += [
        {"name": mid, "imageInputType": "IMAGE_INPUT_TYPE_REFERENCE"} for mid in ref_media_ids
    ]

    recaptcha, paygate = await asyncio.gather(_mint("IMAGE_GENERATION"), _resolve_paygate(req, token))
    ctx = _ctx(project_id, recaptcha, paygate)
    seed = _seed(req.seed)
    batch_id = str(uuid.uuid4())

    requests_list = []
    for i in range(max(1, req.count)):
        item = {
            "clientContext": ctx,
            "imageModelName": image_model,
            "imageAspectRatio": _image_aspect(req.aspectRatio),
            "structuredPrompt": {"parts": [{"text": req.promptText}]},
            "seed": seed + i,
            "imageInputs": image_inputs,
            **nb3,
        }
        requests_list.append(item)

    body = {
        "clientContext": ctx,
        "mediaGenerationContext": {"batchId": batch_id},
        "useNewMedia": True,
        "requests": requests_list,
    }

    result = await _flow_request_keys(
        "POST", f"{FLOW_API_BASE}/projects/{project_id}/flowMedia:batchGenerateImages",
        token, body, project_id=project_id, mint_fn=_mint, action="IMAGE_GENERATION",
    )

    media_out = _image_media_out(project_id, result)

    resp = {
        "success": True,
        "requestId": request_id,
        "projectId": project_id,
        "batchId": batch_id,
        "model": image_model,
        "aliasApplied": image_model != req.imageModel,
        "mode": "i2i" if image_inputs else "t2i",
        "paygateTier": paygate,
        "media": media_out,
        "remainingCredits": result.get("remainingCredits"),
        "elapsedMs": int((time.time() - t0) * 1000),
    }
    if is_nb3:
        resp["thinkingLevel"] = req.thinkingLevel or "medium"
        resp["imageResolution"] = req.imageResolution or "1k"
    return resp


@router.post("/images/upscale")
async def v3_upscale_image(req: V3ImageUpscaleRequest):
    """Upscale anh len 2K/4K. Tra base64 JPEG."""
    t0 = time.time()
    project_id, token = _register_owning(req, req.mediaId)
    get_account_guard().check(project_id)   # tai khoan dang bi tam chan -> 429 truoc khi mint

    # client gui nhieu dang: 4K, 2k, RESOLUTION_2K, UPSAMPLE_IMAGE_4K, UPSAMPLE_IMAGE_RESOLUTION_4K
    res_key = (req.targetResolution or "4K").strip().upper()
    for prefix in ("UPSAMPLE_IMAGE_RESOLUTION_", "UPSAMPLE_IMAGE_", "RESOLUTION_"):
        if res_key.startswith(prefix):
            res_key = res_key[len(prefix):]
            break
    if res_key not in ("2K", "4K", "8K"):   # 8K: Flow UI chi mo cho anh goc 2K
        raise HTTPException(400, detail={
            "success": False, "error": "INVALID_PARAM",
            "message": f"targetResolution '{req.targetResolution}' khong hop le. Chon: 2K, 4K, 8K",
        })
    resolution = f"UPSAMPLE_IMAGE_RESOLUTION_{res_key}"
    # 8K: enum so 3 trong proto cua Flow (JS: {1:2K, 2:4K, 3:"..._E"}), ten that bi an -> REST tu choi
    # chuoi "UPSAMPLE_IMAGE_RESOLUTION_8K" ("Invalid value at 'target_resolution'"). Gui dang so.
    wire_resolution = 3 if res_key == "8K" else resolution

    recaptcha, paygate = await asyncio.gather(
        _mint("IMAGE_GENERATION", use_pool=False),  # upscale: khong dung pool
        _resolve_paygate(req, token))
    body = {
        "mediaId": req.mediaId,
        "targetResolution": wire_resolution,
        "clientContext": _ctx(project_id, recaptcha, paygate),
    }
    result = await _flow_request(
        "POST", f"{FLOW_API_BASE}/flow/upsampleImage",
        token, body, timeout_s=300, project_id=project_id,
    )
    encoded = result.get("encodedImage") or (result.get("image", {}) or {}).get("encodedImage")
    return {
        "success": True,
        "projectId": project_id,
        "mediaId": req.mediaId,
        "targetResolution": resolution,
        "paygateTier": paygate,
        "hasImage": bool(encoded),
        "imageBase64Length": len(encoded) if encoded else 0,
        "encodedImage": encoded,
        "remainingCredits": result.get("remainingCredits"),
        "elapsedMs": int((time.time() - t0) * 1000),
    }


@router.post("/images/edit")
async def v3_edit_image(req: V3ImageEditRequest):
    """Sua anh theo vung (Mask Area cua Flow): moi edit = 1 bbox + 1 hanh dong."""
    t0 = time.time()
    if not req.edits:
        _bad_param("edits khong duoc rong")
    segment_edits = [_segment_edit_body(e, i) for i, e in enumerate(req.edits)]

    project_id, token = _register_owning(req, req.mediaId)
    get_account_guard().check(project_id)

    # doc anh goc truoc khi mint: sai project/mediaId thi bao loi ngay, khong ton reCAPTCHA
    src = await _flow_request("GET", f"{FLOW_API_BASE}/flowMedia/{req.mediaId}",
                              token, None, project_id=project_id)
    src_img = (src.get("image") or {}).get("generatedImage") or {}

    src_model = _resolve_image_model(src_img.get("modelNameType") or "")
    image_model = (_resolve_image_model(req.imageModel) if req.imageModel
                   else src_model if src_model in IMAGE_MODELS else "BELUGA_THINKING_MED")
    if image_model not in IMAGE_MODELS:
        raise HTTPException(400, detail={
            "success": False, "error": "UNKNOWN_IMAGE_MODEL",
            "message": f"imageModel '{image_model}' khong hop le.", "valid": list(IMAGE_MODELS),
        })
    nb3 = _nb3_fields(image_model, req.thinkingLevel, req.imageResolution)
    aspect = _image_aspect(req.aspectRatio) or src_img.get("aspectRatio") or "IMAGE_ASPECT_RATIO_LANDSCAPE"

    recaptcha, paygate = await asyncio.gather(_mint("IMAGE_GENERATION"), _resolve_paygate(req, token))
    ctx = _ctx(project_id, recaptcha, paygate)
    workflow_id = src.get("workflowId")
    if req.sameWorkflow and workflow_id:
        ctx["workflowId"] = workflow_id
    seed = _seed(req.seed)
    batch_id = str(uuid.uuid4())

    requests_list = [{
        "clientContext": ctx,
        "imageModelName": image_model,
        "imageAspectRatio": aspect,
        "seed": seed + i,
        "imageInputs": [{"name": req.mediaId, "imageInputType": "IMAGE_INPUT_TYPE_BASE_IMAGE"}],
        "segmentEdits": segment_edits,
        **nb3,
    } for i in range(max(1, req.count))]
    body = {
        "clientContext": ctx,
        "mediaGenerationContext": {"batchId": batch_id},
        "useNewMedia": True,
        "requests": requests_list,
    }
    result = await _flow_request_keys(
        "POST", f"{FLOW_API_BASE}/projects/{project_id}/flowMedia:batchGenerateImages",
        token, body, project_id=project_id, mint_fn=_mint, action="IMAGE_GENERATION",
    )
    return {
        "success": True,
        "projectId": project_id,
        "batchId": batch_id,
        "sourceMediaId": req.mediaId,
        "workflowId": ctx.get("workflowId"),
        "model": image_model,
        "mode": "segment_edit",
        "edits": [e.action for e in req.edits],
        "paygateTier": paygate,
        "media": _image_media_out(project_id, result),
        "remainingCredits": result.get("remainingCredits"),
        "elapsedMs": int((time.time() - t0) * 1000),
    }


@router.post("/images/segments")
async def v3_image_segments(req: V3ImageSegmentsRequest):
    """Cac vung (bbox + nhan) cua anh, nhu nut 'Tim phan doan' tren Flow. Can cookie Google."""
    t0 = time.time()
    pid = req.projectId if req.projectId and req.projectId != "auto" else _media_owner.get(req.mediaId, "")
    cookies = req.cookies or (_token_store[pid].cookies if pid in _token_store else "")
    if not cookies:
        raise HTTPException(400, detail={
            "success": False, "error": "MISSING_COOKIE",
            "message": "Endpoint nay can cookie Google cua flow.google.com (tai khoan so huu anh).",
        })
    source_path = f"/project/{pid}" if pid else "/"
    status, inner = await _flow_batchexecute("CsdYNb", [req.mediaId], cookies, source_path)
    if status != 200:
        raise HTTPException(401 if status in (401, 403) else 502, detail={
            "success": False, "error": "SEGMENTS_FAILED", "statusCode": status,
            "message": "flow.google.com tu choi (cookie het han / khong dang nhap / khong so huu anh).",
        })
    return {
        "success": True,
        "projectId": pid or None,
        "mediaId": req.mediaId,
        "segments": _parse_segments(inner),
        "elapsedMs": int((time.time() - t0) * 1000),
    }


@router.post("/images/upload")
async def v3_upload_image(req: V3ImageUploadRequest):
    """Upload 1 anh len Flow, tra mediaId. Khong ton credit.

    mediaId chi dung duoc trong DUNG tai khoan da upload (project khac cua tai khoan do van duoc).
    Tu 2026-12-16 media cua tai khoan khac -> /videos/generate tra 404 MEDIA_NOT_FOUND.
    """
    t0 = time.time()
    if not (req.imageBase64 or req.imageUrl):
        raise HTTPException(400, detail={
            "success": False, "error": "MISSING_IMAGE_DATA",
            "message": "Can imageBase64 hoac imageUrl.",
        })
    project_id, token = _register(req)
    b64 = await _resolve_image_b64(req.imageBase64, req.imageUrl)
    media_id = await _upload_image_for_video(token, project_id, b64, req.mimeType)
    _remember_media(project_id, media_id)
    return {
        "success": True,
        "mediaId": media_id,
        "projectId": project_id,
        "elapsedMs": int((time.time() - t0) * 1000),
    }


# ---------------------------------------------------------------------------
# Videos
# ---------------------------------------------------------------------------

@router.post("/videos/generate")
async def v3_generate_video(req: V3VideoGenerateRequest):
    """Tao video. Mode duoc suy ra tu videoModelKey (t2v/i2v/fl/r2v/edit)."""
    t0 = time.time()
    request_id = str(uuid.uuid4())
    ref_media_ids = [m.strip() for m in (req.referenceMediaIds or []) if m and m.strip()]
    start_media_id = (req.startImageMediaId or "").strip() or None
    end_media_id = (req.endImageMediaId or "").strip() or None
    src_video_id = (req.videoMediaId or "").strip() or None
    # media co san phai dung project da tao ra no (nhu upscale), khong xoay vong "auto"
    owning_id = next((m for m in (src_video_id, start_media_id, end_media_id, *ref_media_ids) if m),
                     None)
    project_id, token = (_register_owning(req, owning_id) if owning_id else _register(req))
    get_account_guard().check(project_id)   # tai khoan dang bi tam chan -> 429 truoc khi mint

    model_key = req.videoModelKey   # gui nguyen key client chon, khong tu doi (vd them _ultra)
    registered = model_key in VIDEO_MODELS
    if not registered:
        # Flow hay them key moi (vd ban 360p) truoc khi registry kip cap nhat -> khong chan,
        # gui thang cho Google voi mode suy tu input (hoac req.mode). Key sai / tai khoan
        # khong co quyen thi Google tu tra loi, khong ton credit.
        logger.warning("V3: videoModelKey '%s' chua co trong registry, gui thang cho Google",
                       model_key)
    info = VIDEO_MODELS.get(model_key) or {}
    has_start = bool(req.startImageBase64 or req.startImageUrl or start_media_id)
    has_end = bool(req.endImageBase64 or req.endImageUrl or end_media_id)
    # Che do ma INPUT client gui ngu y (dung cho key ngoai registry va de bat key sai che do)
    if "_extend_" in model_key or model_key.endswith("_extend"):
        input_mode = "extend"
    elif src_video_id or req.videoUrl or req.referenceVideos:
        input_mode = "edit"
    elif req.referenceImages or ref_media_ids:
        input_mode = "r2v"
    elif has_start and has_end:
        input_mode = "fl"
    elif has_start:
        input_mode = "i2v"
    else:
        input_mode = "t2v"
    if req.mode:
        mode = req.mode
    elif info:
        mode = info["mode"]
        suggested = _omni_mode_key(model_key, input_mode)
        if mode == "t2v" and input_mode != "t2v" and suggested is not None:
            # Key Omni t2v kem anh/video: gui di thi Google 400 (endpoint i2v/r2v nhan key t2v),
            # con ep t2v thi anh bi bo qua. Bao loi ngay, KHONG tu doi key (quy tac du an).
            raise HTTPException(400, detail={
                "success": False, "error": "MODEL_MODE_MISMATCH",
                "message": (f"'{model_key}' chi tao Text-to-Video nhung request co input cua che do "
                            f"'{input_mode}'. "
                            + (f"Dung key '{suggested}'." if suggested
                               else "Model nay khong co key cho che do do o thoi luong nay.")),
                "requestedModel": model_key,
                "inputMode": input_mode,
                "suggestedModel": suggested or None,
            })
    else:
        mode = input_mode                       # key ngoai registry: suy tu input
    if mode not in VIDEO_ENDPOINTS:
        raise HTTPException(400, detail={
            "success": False, "error": "UNKNOWN_MODE",
            "message": f"mode '{mode}' khong hop le.",
            "valid": list(VIDEO_ENDPOINTS),
        })
    if mode == "upsample":
        raise HTTPException(400, detail={
            "success": False, "error": "WRONG_ENDPOINT",
            "message": f"'{req.videoModelKey}' la model upsample, dung POST /api/flow/v3/videos/upscale.",
        })
    if not req.promptText.strip() and mode != "edit":
        raise HTTPException(400, detail={
            "success": False, "error": "INVALID_PROMPT",
            "message": "promptText khong duoc de trong",
        })

    aspect = req.aspectRatio or (
        "VIDEO_ASPECT_RATIO_PORTRAIT" if info.get("portrait") else "VIDEO_ASPECT_RATIO_LANDSCAPE"
    )

    # --- kiem tra input theo mode ---
    if mode == "i2v" and not has_start:
        raise HTTPException(400, detail={
            "success": False, "error": "MISSING_START_IMAGE",
            "message": (f"Model '{req.videoModelKey}' la Image-to-Video, "
                        "can startImageBase64, startImageUrl hoac startImageMediaId."),
        })
    if mode == "fl" and not (has_start and has_end):
        raise HTTPException(400, detail={
            "success": False, "error": "MISSING_FRAMES",
            "message": f"Model '{req.videoModelKey}' can CA startImage* va endImage*.",
        })
    if mode == "r2v" and not (req.referenceImages or ref_media_ids):
        raise HTTPException(400, detail={
            "success": False, "error": "MISSING_REFERENCE_IMAGES",
            "message": (f"Model '{req.videoModelKey}' la Reference-to-Video, "
                        "can referenceImages[] hoac referenceMediaIds[]."),
        })
    if mode in ("edit", "extend") and not (src_video_id or req.videoUrl or req.referenceVideos):
        raise HTTPException(400, detail={
            "success": False, "error": "MISSING_SOURCE_VIDEO",
            "message": f"Mode {mode} can videoMediaId, videoUrl hoac referenceVideos[].",
        })

    # --- upload input ---
    start_id, end_id = start_media_id, end_media_id   # mediaId co san: dung thang, khong upload
    ref_image_ids: list = []
    video_media_id = src_video_id
    source_wait_ms = None    # ms doi video nguon (vua upload) san sang
    source_frames = None     # extend: endFrameIndex thuc te da gui

    if mode in ("i2v", "fl"):
        # Dung flow/uploadImage (tra UUID mediaId) — giong V2.
        # :uploadUserImage (legacy) tra id khac format -> Google 400 INVALID_ARGUMENT.
        async def _up_frame(b64_in, url_in, mime):
            b64 = await _resolve_image_b64(b64_in, url_in)
            return await _upload_image_for_video(token, project_id, b64, mime)
        need_start = has_start and not start_id
        need_end = mode == "fl" and has_end and not end_id
        up_start, up_end = await asyncio.gather(
            _up_frame(req.startImageBase64, req.startImageUrl, req.startImageMimeType)
            if need_start else asyncio.sleep(0),
            _up_frame(req.endImageBase64, req.endImageUrl, req.endImageMimeType)
            if need_end else asyncio.sleep(0),
        )
        if need_start:
            start_id = up_start
        if need_end:
            end_id = up_end

    if req.referenceImages:
        async def _up_ref(r: ReferenceImage):
            b64 = await _resolve_image_b64(r.base64, r.url)
            return await _upload_image_for_video(token, project_id, b64, r.mimeType)
        ref_image_ids = list(await asyncio.gather(*[_up_ref(r) for r in req.referenceImages]))
    ref_image_ids += ref_media_ids     # anh da co tren Flow: dung thang mediaId, khong upload

    if mode in ("edit", "extend") and not video_media_id:
        if req.videoUrl:
            vid_bytes = await _download_url(req.videoUrl)
        else:
            v = req.referenceVideos[0]
            if v.url:
                vid_bytes = await _download_url(v.url)
            else:
                try:
                    vid_bytes = base64.b64decode(v.base64)
                except Exception as e:
                    raise HTTPException(400, detail={
                        "success": False, "error": "INVALID_VIDEO_BASE64",
                        "message": f"Khong decode duoc base64 video: {e}",
                    })
        up = await _upload_video(token, project_id, vid_bytes, "video/mp4")
        video_media_id = up.get("mediaId") or up.get("mediaServerId")
        if not video_media_id:
            raise HTTPException(500, detail={
                "success": False, "error": "VIDEO_UPLOAD_NO_ID",
                "message": "Upload video xong nhung khong nhan duoc mediaId.",
            })
        _remember_media(project_id, video_media_id)
        # Gui edit khi video con PENDING -> job FAILED (code 13): doi video san sang truoc.
        source_wait_ms = await _wait_video_ready(token, project_id, video_media_id)

    # --- dung payload ---
    recaptcha, paygate = await asyncio.gather(_mint("VIDEO_GENERATION"), _resolve_paygate(req, token))
    ctx = _ctx(project_id, recaptcha, paygate)
    seed = _seed(req.seed)
    batch_id = str(uuid.uuid4())

    req_item: dict = {
        "aspectRatio": aspect,
        "seed": seed,
        "videoModelKey": model_key,
        "metadata": {},
    }

    # Tat ca mode deu dung structuredPrompt (theo payload cua UI hien tai)
    req_item["textInput"] = {"structuredPrompt": {"parts": [{"text": req.promptText}]}}

    if mode == "t2v":
        body = {
            "mediaGenerationContext": {"batchId": batch_id},
            "clientContext": ctx,
            "useV2ModelConfig": True,
            "requests": [req_item],
        }
    elif mode == "i2v":
        req_item["startImage"] = {"mediaId": start_id}
        body = {
            "mediaGenerationContext": {"batchId": batch_id},
            "clientContext": ctx,
            "useV2ModelConfig": True,
            "requests": [req_item],
        }
    elif mode == "fl":
        req_item["startImage"] = {"mediaId": start_id}
        req_item["endImage"] = {"mediaId": end_id}
        body = {
            "mediaGenerationContext": {"batchId": batch_id},
            "clientContext": ctx,
            "useV2ModelConfig": True,
            "requests": [req_item],
        }
    elif mode == "r2v":
        req_item["referenceImages"] = [
            {"mediaId": mid, "imageUsageType": "IMAGE_USAGE_TYPE_ASSET"} for mid in ref_image_ids
        ]
        if req.referenceAudio:
            req_item["referenceAudio"] = [{"mediaId": req.referenceAudio}]
        body = {
            "mediaGenerationContext": {"batchId": batch_id},
            "clientContext": ctx,
            "useV2ModelConfig": True,
            "requests": [req_item],
        }
    elif mode == "extend":
        # UI gui dung so frame cua clip nguon ([0, 96] cho 4s). Mac dinh 240 (=10s) cua edit
        # khong hop voi clip ngan -> client khong tu dat endFrameIndex thi doc do dai video nguon.
        end_frame = req.endFrameIndex
        if "endFrameIndex" not in req.model_fields_set:
            end_frame = await _source_end_frame(token, project_id, video_media_id) or end_frame
        source_frames = end_frame
        req_item["videoInput"] = {
            "mediaId": video_media_id,
            "startFrameIndex": req.startFrameIndex,
            "endFrameIndex": end_frame,
        }
        body = {
            "clientContext": ctx,
            "mediaGenerationContext": {"batchId": batch_id},
            "useV2ModelConfig": True,
            "requests": [req_item],
        }
    else:  # edit
        if ref_image_ids:
            req_item["referenceImages"] = [
                {"mediaId": mid, "imageUsageType": "IMAGE_USAGE_TYPE_ASSET"} for mid in ref_image_ids
            ]
        req_item["videoInput"] = {
            "mediaId": video_media_id,
            "startFrameIndex": req.startFrameIndex,
            "endFrameIndex": req.endFrameIndex,
        }
        if req.referenceAudio:
            req_item["referenceAudio"] = [{"mediaId": req.referenceAudio}]
        body = {
            "clientContext": ctx,
            "mediaGenerationContext": {
                "batchId": batch_id,
                "audioFailurePreference": "BLOCK_SILENCED_VIDEOS",
            },
            "requests": [req_item],
        }

    endpoint = f"{FLOW_API_BASE}/{VIDEO_ENDPOINTS[mode]}"
    try:
        result = await _flow_request_keys("POST", endpoint, token, body, project_id=project_id,
                                          mint_fn=_mint)
    except HTTPException as e:
        # 403/404: "tai khoan khong dung duoc model nay", hoac 404 vi media dau vao khong thuoc
        # tai khoan (hoi Google de biet chac). Ngoai le: reCAPTCHA bi tu choi
        # (PUBLIC_ERROR_UNUSUAL_ACTIVITY*) -> giu nguyen, khong gan nham thanh model.
        g_err = e.detail.get("error") if isinstance(e.detail, dict) else None
        if e.status_code in (403, 404) and not str(g_err or "").startswith("PUBLIC_ERROR_UNUSUAL_ACTIVITY"):
            missing = (await _missing_media(token, project_id,
                                            [start_id, end_id, *ref_image_ids, video_media_id])
                       if e.status_code == 404 else [])
            if missing:
                raise HTTPException(404, detail={
                    "success": False,
                    "error": "MEDIA_NOT_FOUND",
                    "message": (f"Tai khoan nay khong co media {', '.join(missing)} — media duoc upload/tao bang "
                                "tai khoan khac hoac da bi xoa."),
                    "hint": "Upload anh bang chinh accessToken tao video (hoac gui thang base64/url).",
                    "missingMediaIds": missing,
                    "mode": mode,
                    "requestedModel": req.videoModelKey,
                    "projectId": project_id,
                    "googleError": e.detail,
                })
            alts = [k for k, v in VIDEO_MODELS.items()
                    if v["mode"] == mode and k != model_key]
            voice = req.referenceAudio if req.referenceAudio and "referenceAudio" in req_item else None
            if voice and e.status_code == 404:
                # Google tra cuu referenceAudio nhu mot entity: ten voice sai -> 404 y het model sai
                # (2026-11-10: macaron_cookie_r2v_4s_360p + "zephyr"/"puck" OK, + "notavoice" 404).
                raise HTTPException(404, detail={
                    "success": False,
                    "error": "VOICE_NOT_FOUND",
                    "message": (f"Google tra 404 cho model '{model_key}' kem referenceAudio '{voice}' — "
                                "thuong la ten voice khong hop le; neu bo referenceAudio van 404 thi "
                                "tai khoan khong dung duoc model nay."),
                    "hint": "referenceAudio la ten voice preset (vd zephyr, puck), khong phai mediaId audio upload.",
                    "mode": mode,
                    "requestedModel": req.videoModelKey,
                    "referenceAudio": voice,
                    "googleError": e.detail,
                })
            raise HTTPException(e.status_code, detail={
                "success": False,
                "error": "MODEL_NOT_AVAILABLE",
                "message": (f"Tai khoan khong dung duoc model '{model_key}' "
                            f"(Google tra {e.status_code})."),
                "hint": "Quyen model khac nhau theo tung tai khoan VA tung mode.",
                "mode": mode,
                "requestedModel": req.videoModelKey,
                "alternatives": alts,
                "googleError": e.detail,
            })
        raise

    ops = _parse_video_response(result)
    for op in ops:
        _remember_media(project_id, op.get("mediaId"), op.get("operationName"))

    return {
        "success": True,
        "requestId": request_id,
        "projectId": project_id,
        "batchId": batch_id,
        "model": model_key,
        "registeredModel": registered,
        "mode": mode,
        "aspectRatio": aspect,
        "paygateTier": paygate,
        "referenceImageIds": ref_image_ids,
        "startImageId": start_id if mode in ("i2v", "fl") else None,
        "endImageId": end_id if mode == "fl" else None,
        "sourceVideoMediaId": video_media_id if mode in ("edit", "extend") else None,
        "sourceVideoWaitMs": source_wait_ms,
        "sourceEndFrame": source_frames,
        "endpoint": VIDEO_ENDPOINTS[mode],
        "estimatedCredits": info.get("credits"),
        "operations": ops,
        "remainingCredits": result.get("remainingCredits"),
        "elapsedMs": int((time.time() - t0) * 1000),
    }


@router.post("/videos/upscale")
async def v3_upscale_video(req: V3VideoUpscaleRequest):
    """Upsample video len 1080p hoac 4K."""
    t0 = time.time()
    project_id, token = _register_owning(req, req.videoMediaId)
    get_account_guard().check(project_id)   # tai khoan dang bi tam chan -> 429 truoc khi mint
    info = _model_info(req.videoModelKey)
    if info["mode"] != "upsample":
        raise HTTPException(400, detail={
            "success": False, "error": "NOT_UPSAMPLE_MODEL",
            "message": f"'{req.videoModelKey}' khong phai model upsample.",
            "valid": [k for k, v in VIDEO_MODELS.items() if v["mode"] == "upsample"],
        })

    resolution = ("VIDEO_RESOLUTION_4K" if req.videoModelKey.endswith("_4k")
                  else "VIDEO_RESOLUTION_1080P")

    recaptcha, paygate = await asyncio.gather(
        _mint("VIDEO_GENERATION", use_pool=False),  # upscale: khong dung pool
        _resolve_paygate(req, token))
    ctx = _ctx(project_id, recaptcha, paygate)
    batch_id = str(uuid.uuid4())
    body = {
        "mediaGenerationContext": {"batchId": batch_id},
        "clientContext": ctx,
        "requests": [{
            "aspectRatio": req.aspectRatio,
            "videoModelKey": req.videoModelKey,
            "seed": _seed(req.seed),
            "metadata": {},
            "videoInput": {"mediaId": req.videoMediaId},
            "resolution": resolution,
        }],
    }
    endpoint = f"{FLOW_API_BASE}/{VIDEO_ENDPOINTS['upsample']}"
    already = False
    try:
        result = await _flow_request("POST", endpoint, token, body, project_id=project_id)
        up_ops = _parse_video_response(result)
    except HTTPException as e:
        # 409 ALREADY_IN_PROGRESS: video nay da co upscale (<mediaId>_upsampled) dang chay,
        # thuong do client gui trung. Tra operation co san thay vi bao loi.
        up_ops = _existing_upsample_ops(e, req.videoMediaId)
        if up_ops is None:
            raise
        already, result = True, {}
        logger.warning("V3 [%s] upscale %s: Google bao da co upscale dang chay -> tra %s de client poll",
                       project_id[:8], req.videoMediaId[:8], up_ops[0]["mediaId"])
    for op in up_ops:
        _remember_media(project_id, op.get("mediaId"), op.get("operationName"))

    return {
        "success": True,
        "projectId": project_id,
        "batchId": batch_id,
        "model": req.videoModelKey,
        "resolution": resolution,
        "paygateTier": paygate,
        "estimatedCredits": info.get("credits"),
        "alreadyInProgress": already,
        "operations": up_ops,
        "remainingCredits": result.get("remainingCredits"),
        "elapsedMs": int((time.time() - t0) * 1000),
    }


DONE_STATES = {"MEDIA_GENERATION_STATUS_SUCCESSFUL", "MEDIA_GENERATION_STATUS_FAILED",
               "MEDIA_GENERATION_STATUS_BLOCKED"}


@router.post("/videos/status")
async def v3_video_status(req: V3VideoStatusRequest):
    """Trang thai job video. KHONG can reCAPTCHA.

    Body gui Google: {"media": [{"name": <mediaId>, "projectId": <pid>}]}
    """
    t0 = time.time()

    media_ids = list(req.mediaIds or [])
    media_ids += [op.operationName for op in (req.operations or []) if op.operationName]
    if not media_ids:
        raise HTTPException(400, detail={
            "success": False, "error": "MISSING_MEDIA_IDS",
            "message": "Can mediaIds[] (hoac operations[].operationName).",
        })

    # Thu tung session cho toi khi tim duoc project THAT SU chua media.
    # "auto" xoay vong mu quang la nguyen nhan bao FAILED gia.
    candidates = _sessions_for_media(req, media_ids)
    result: dict = {}
    project_id, token = candidates[0]
    tried = []
    for cand_pid, cand_token in candidates:
        body = {"media": [{"name": mid, "projectId": cand_pid} for mid in media_ids]}
        try:
            r = await _flow_request(
                "POST", f"{FLOW_API_BASE}/video:batchCheckAsyncVideoGenerationStatus",
                cand_token, body, project_id=cand_pid,
            )
        except HTTPException as e:
            tried.append({"projectId": cand_pid, "error": f"HTTP {e.status_code}"})
            continue
        found = [m for m in r.get("media", [])
                 if not _media_not_found(m.get("mediaMetadata", {}) or {})]
        tried.append({"projectId": cand_pid, "found": len(found)})
        if not result:
            result, project_id, token = r, cand_pid, cand_token
        if found:                       # dung project -> chot
            result, project_id, token = r, cand_pid, cand_token
            _remember_media(cand_pid, *media_ids)
            break

    cookies = ""
    if project_id in _token_store:
        cookies = _token_store[project_id].cookies or ""
    cookies = getattr(req, "cookies", "") or cookies

    out = []
    for m in result.get("media", []):
        meta = m.get("mediaMetadata", {}) or {}
        status = (meta.get("mediaStatus", {}) or {}).get("mediaGenerationStatus", "")
        video = (m.get("video", {}) or {}).get("generatedVideo", {}) or {}
        dims = (m.get("video", {}) or {}).get("dimensions", {}) or {}
        not_found = _media_not_found(meta)
        if not_found:
            # KHONG phai that bai: chi la hoi nham project / media chua hien ra.
            # De done=False de client tiep tuc poll thay vi bo cuoc va mat credit.
            status = "MEDIA_GENERATION_STATUS_NOT_FOUND"
        successful = status == "MEDIA_GENERATION_STATUS_SUCCESSFUL"

        fife = video.get("fifeUrl") or m.get("fifeUrl")
        if successful and not fife and cookies:
            # v1 co buoc nay, v3 truoc day thieu -> SUCCESSFUL nhung khong co URL
            fife = await _get_media_url(m.get("name", ""), cookies, project_id)

        item = {
            "mediaId": m.get("name"),
            "projectId": project_id,
            "workflowId": m.get("workflowId"),
            "status": status,
            "done": (status in DONE_STATES) and not not_found,
            "successful": successful,
            "notFound": not_found,
            "fifeUrl": fife,
            "servingBaseUri": video.get("servingBaseUri"),
            "model": video.get("model"),
            "seed": video.get("seed"),
            "aspectRatio": video.get("aspectRatio"),
            "dimensions": dims or None,
        }
        if not_found:
            item["hint"] = (
                "Media khong nam trong project nay. Truyen dung projectId da tao "
                "ra no (response cua /videos/generate co truong projectId)."
            )
        elif status == "MEDIA_GENERATION_STATUS_FAILED":
            item["error"] = ((meta.get("mediaStatus", {}) or {}).get("error") or {}).get("message")
        out.append(item)

    return {
        "success": True,
        "projectId": project_id,
        "media": out,
        "allDone": bool(out) and all(x["done"] for x in out),
        "triedProjects": tried if len(tried) > 1 else None,
        "raw": result,
        "elapsedMs": int((time.time() - t0) * 1000),
    }


@router.get("/media/{media_id}")
async def v3_get_media(media_id: str, accessToken: str = "", projectId: str = "auto"):
    """GET /v1/media/{mediaId} — revalidate mediaId con song."""
    t0 = time.time()
    project_id, token = _pick_session(projectId, accessToken)
    headers = {
        "Authorization": f"Bearer {token}",
        "Origin": "https://labs.google",
        "Referer": "https://labs.google/fx/tools/flow",
        "User-Agent": UA,
        "accept": "*/*",
    }
    import json as _json
    async with aiohttp.ClientSession() as s:
        async with s.get(f"{FLOW_API_BASE}/media/{media_id}", headers=headers,
                         timeout=aiohttp.ClientTimeout(total=60)) as resp:
            text = await resp.text()
            status = resp.status
    if status != 200:
        raise HTTPException(status, detail={
            "success": False, "error": "GET_MEDIA_FAILED",
            "statusCode": status, "body": text[:400],
        })
    return {"success": True, "mediaId": media_id, "media": _json.loads(text),
            "elapsedMs": int((time.time() - t0) * 1000)}


class V3SignedUrlRequest(BaseModel):
    cookies: str = ""
    mediaId: str
    projectId: str = ""


@router.post("/media/signed-url")
async def v3_signed_url(req: V3SignedUrlRequest):
    """Lay signed URL cua video.

    Xac thuc bang COOKIE (khong phai Bearer ya29): tRPC labs.google (cookie session-token)
    truoc, khong co URL thi flow.google.com batchexecute Iyc41d (cookie Google SID...).
    """
    t0 = time.time()
    cookie = req.cookies
    if not cookie:
        for sess in _token_store.values():
            if sess.cookies:
                cookie = sess.cookies
                break
    if not cookie:
        raise HTTPException(400, detail={
            "success": False, "error": "MISSING_COOKIE",
            "message": "Endpoint nay can cookie cua tab Flow (labs.google).",
        })

    url = ("https://labs.google/fx/api/trpc/media.getMediaUrlRedirect"
           f"?name={req.mediaId}")
    headers = {"Cookie": cookie, "User-Agent": UA,
               "Referer": "https://labs.google/fx/tools/flow", "accept": "*/*"}
    async with aiohttp.ClientSession() as s:
        async with s.get(url, headers=headers, allow_redirects=False,
                         timeout=aiohttp.ClientTimeout(total=60)) as resp:
            location = resp.headers.get("Location")
            text = await resp.text()
    if not location:
        try:
            flow_url = await _flow_batch_get_media_url(req.mediaId, cookie, req.projectId)
        except Exception as e:
            logger.warning("V3 signed-url: Iyc41d loi %r", e)
            flow_url = None
        if flow_url:
            return {"success": True, "mediaId": req.mediaId, "statusCode": 200,
                    "signedUrl": flow_url, "source": "flow.google.com", "body": None,
                    "elapsedMs": int((time.time() - t0) * 1000)}
    return {
        "success": bool(location),
        "mediaId": req.mediaId,
        "statusCode": resp.status,
        "signedUrl": location,
        "body": None if location else text[:500],
        "elapsedMs": int((time.time() - t0) * 1000),
    }
