"""Entry point cho ban dong goi (PyInstaller) — FlowCaptcha Manager goi exe nay.

    flowcaptcha-backend instance --port 8899
    flowcaptcha-backend mint --port 8950
    flowcaptcha-backend mint-login 1

Cau hinh van qua env FC_* / FM_* nhu khi chay uvicorn tu source.
"""
import argparse
import subprocess
import sys


def setup_process() -> None:
    """Chuan bi process chay detached duoi FlowCaptcha Manager.

    - stdout/stderr -> UTF-8, line-buffered: ban exe PyInstaller bo qua PYTHONIOENCODING /
      PYTHONUNBUFFERED, mac dinh la code page console (vd cp950) nen tieng Viet bi \\uXXXX
      hoac print() nem UnicodeEncodeError.
    - subprocess con mac dinh CREATE_NO_WINDOW: process detached khong co console, nen moi
      chuong trinh console no goi (taskkill, ffmpeg...) se bat mot cua so console moi.
    """
    for s in (sys.stdout, sys.stderr):
        if s is not None and hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    if sys.platform != "win32":
        return
    no_window = subprocess.CREATE_NO_WINDOW
    console_flags = subprocess.CREATE_NEW_CONSOLE | subprocess.DETACHED_PROCESS
    orig_init = subprocess.Popen.__init__

    def init(self, *args, creationflags=0, **kwargs):
        if not creationflags & console_flags:
            creationflags |= no_window
        orig_init(self, *args, creationflags=creationflags, **kwargs)

    subprocess.Popen.__init__ = init


def main() -> None:
    setup_process()
    p = argparse.ArgumentParser(prog="flowcaptcha-backend")
    sub = p.add_subparsers(dest="mode", required=True)
    pi = sub.add_parser("instance", help="API instance (app.main)")
    pi.add_argument("--host", default="0.0.0.0")
    pi.add_argument("--port", type=int, required=True)
    pm = sub.add_parser("mint", help="Mint service (app.mint_service.main)")
    pm.add_argument("--host", default="127.0.0.1")
    pm.add_argument("--port", type=int, default=8950)
    pl = sub.add_parser("mint-login", help="Mo profile mint de dang nhap Flow")
    pl.add_argument("slot", type=int)
    a = p.parse_args()

    if a.mode == "mint-login":
        from app.mint_service import login
        sys.argv = [sys.argv[0], str(a.slot)]
        login.main()
        return

    import uvicorn
    if a.mode == "instance":
        from app.main import app
    else:
        from app.mint_service.main import app
    uvicorn.run(app, host=a.host, port=a.port)


if __name__ == "__main__":
    main()
