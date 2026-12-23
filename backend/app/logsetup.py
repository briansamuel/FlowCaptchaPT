"""Ghi log instance ra file (ngoai stdout).

Cac instance chay bang start-all.bat chi in ra cua so cmd nen khi can tra loi
(vd. Google tra 409) khong con dau vet. FC_LOG_FILE=logs/captcha-01.log -> ghi them
ra file xoay vong (5 MB x 3), cung format voi stdout.
"""
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"


def add_file_handler(path: str, max_bytes: int = 5 * 1024 * 1024,
                     backup_count: int = 3) -> Optional[logging.Handler]:
    """Gan RotatingFileHandler vao root logger. path rong -> khong lam gi (None)."""
    if not path:
        return None
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    h = RotatingFileHandler(str(p), maxBytes=max_bytes, backupCount=backup_count,
                            encoding="utf-8")
    h.setFormatter(logging.Formatter(LOG_FORMAT))
    logging.getLogger().addHandler(h)
    return h
