"""Windows DPAPI encrypted secret storage for DeepSeek API Key.

The API Key is encrypted with the current Windows user's DPAPI credential context
(CryptProtectData / CryptUnprotectData) and stored in an isolated binary file,
never written to SQLite plaintext, logs, or exported Word documents.
"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path


class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_protect(plaintext: bytes) -> bytes:
    if os.name != "nt":
        return base64.b64encode(plaintext)
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = ctypes.create_string_buffer(plaintext)
    in_blob = DATA_BLOB(len(plaintext), in_buf)
    out_blob = DATA_BLOB()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "LiDuRoadPlanSecret",
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI CryptProtectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(ciphertext: bytes) -> bytes:
    if os.name != "nt":
        return base64.b64decode(ciphertext)
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = ctypes.create_string_buffer(ciphertext)
    in_blob = DATA_BLOB(len(ciphertext), in_buf)
    out_blob = DATA_BLOB()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI CryptUnprotectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


class SecretStore:
    def __init__(self, data_dir: Path):
        self.secret_file = data_dir / ".secrets.dpapi"
        data_dir.mkdir(parents=True, exist_ok=True)

    def _read_all(self) -> dict[str, str]:
        if not self.secret_file.exists():
            return {}
        try:
            raw = self.secret_file.read_bytes()
            plain = _dpapi_unprotect(raw)
            return json.loads(plain.decode("utf-8"))
        except Exception:
            return {}

    def _write_all(self, data: dict[str, str]) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        enc = _dpapi_protect(raw)
        self.secret_file.write_bytes(enc)

    def set_secret(self, key: str, value: str) -> None:
        data = self._read_all()
        if value:
            data[key] = value
        else:
            data.pop(key, None)
        self._write_all(data)

    def get_secret(self, key: str) -> str:
        return self._read_all().get(key, "")

    def mask_secret(self, key: str) -> str:
        val = self.get_secret(key)
        if not val:
            return ""
        if len(val) <= 8:
            return "****"
        return f"{val[:4]}••••{val[-4:]}"
