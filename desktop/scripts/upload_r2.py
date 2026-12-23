"""Đăng bộ cài FlowCaptcha Manager lên CDN (Cloudflare R2 bucket của SnapTik → https://cdn.plenxai.com/downloads/).

Cùng cách đăng bản build của SeedanceUnlimited: credentials R2 đọc từ file .env (mặc định
SnapTik/backend/.env), chạy bằng Python có boto3 + python-dotenv (venv của SnapTik):

    E:/DockerContainer/Python/SnapTik/backend/venv/Scripts/python.exe desktop/scripts/upload_r2.py \
        desktop/release-YYYYMMDD-HHMM [--force]

Key trên R2: downloads/FlowCaptchaManager_Setup_v<ver>.exe và downloads/FlowCaptchaManager_v<ver>_Portable.exe.
Không in credentials. Key đã tồn tại cùng kích thước thì bỏ qua (trừ khi --force).
"""
import argparse
import os
import re
import sys
from pathlib import Path

import boto3
from boto3.s3.transfer import TransferConfig
from dotenv import load_dotenv

DEFAULT_ENV = r"E:\DockerContainer\Python\SnapTik\backend\.env"
PATTERNS = [   # tên file electron-builder -> tên trên CDN (không dấu cách)
    (re.compile(r"^FlowCaptcha Manager Setup (\d+\.\d+\.\d+)\.exe$"), "FlowCaptchaManager_Setup_v{}.exe"),
    (re.compile(r"^FlowCaptcha Manager (\d+\.\d+\.\d+) Portable\.exe$"), "FlowCaptchaManager_v{}_Portable.exe"),
]


def targets(release_dir: Path):
    out = []
    for f in sorted(release_dir.iterdir()):
        for pat, fmt in PATTERNS:
            m = pat.match(f.name)
            if m:
                out.append((f, "downloads/" + fmt.format(m.group(1))))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("release_dir", type=Path)
    ap.add_argument("--env", default=DEFAULT_ENV)
    ap.add_argument("--force", action="store_true", help="ghi đè key đã có")
    a = ap.parse_args()

    if not load_dotenv(a.env):
        print(f"Không đọc được {a.env}", file=sys.stderr)
        return 1
    need = ["R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET_NAME", "R2_PUBLIC_URL"]
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        print(f"Thiếu biến trong .env: {missing}", file=sys.stderr)
        return 1
    bucket, public = os.environ["R2_BUCKET_NAME"], os.environ["R2_PUBLIC_URL"].rstrip("/")
    s3 = boto3.client(
        "s3", region_name="auto",
        endpoint_url=f"https://{os.environ['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
    )
    files = targets(a.release_dir)
    if not files:
        print(f"Không thấy bộ cài trong {a.release_dir}", file=sys.stderr)
        return 1
    cfg = TransferConfig(multipart_threshold=64 * 1024 * 1024, multipart_chunksize=64 * 1024 * 1024, max_concurrency=8)
    for path, key in files:
        size = path.stat().st_size
        try:
            head = s3.head_object(Bucket=bucket, Key=key)
            if head["ContentLength"] == size and not a.force:
                print(f"BỎ QUA (đã có, cùng kích thước): {public}/{key}")
                continue
        except s3.exceptions.ClientError:
            pass
        print(f"Upload {path.name} ({size / 1e6:.1f} MB) -> {key} ...", flush=True)
        s3.upload_file(str(path), bucket, key, Config=cfg,
                       ExtraArgs={"ContentType": "application/x-msdownload"})
        got = s3.head_object(Bucket=bucket, Key=key)["ContentLength"]
        if got != size:
            print(f"LỖI: kích thước trên R2 {got} != {size}", file=sys.stderr)
            return 1
        print(f"OK: {public}/{key}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
