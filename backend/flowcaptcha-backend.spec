# -*- mode: python ; coding: utf-8 -*-
# Build: venv\Scripts\python.exe -m PyInstaller flowcaptcha-backend.spec --noconfirm --clean
from PyInstaller.utils.hooks import collect_submodules

hidden = (
    collect_submodules("app")
    + collect_submodules("uvicorn")
    + ["aiosqlite", "sqlalchemy.dialects.sqlite.aiosqlite"]
)

a = Analysis(
    ["run_backend.py"],
    pathex=["."],
    datas=[("frontend", "frontend")],
    hiddenimports=hidden,
    # playwright chi dung o endpoint legacy /api/captcha (import luoi) — bo de giam ~100MB
    excludes=["playwright", "tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="flowcaptcha-backend",
    console=True,
)
coll = COLLECT(exe, a.binaries, a.datas, name="flowcaptcha-backend")
