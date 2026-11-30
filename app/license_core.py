# -*- coding: utf-8 -*-
"""本机授权文件：绑定网卡，复制到其他电脑无效。"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

LICENSE_NAME = "tdk.auth"
MACHINE_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "税务问答助手"
_LICENSE_MARK = b"\x89TDK\x01"


def _norm_mac(value: str) -> str:
    hexed = re.sub(r"[^0-9a-fA-F]", "", str(value or "")).lower()
    return hexed if len(hexed) == 12 and hexed != "000000000000" else ""


def machine_macs() -> list[str]:
    found = set()
    mac = _norm_mac(f"{uuid.getnode():012x}")
    if mac:
        found.add(mac)
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        raw = subprocess.check_output(["getmac", "/fo", "csv", "/nh"], creationflags=flags, timeout=4)
        text = raw.decode("utf-16le", "replace") if raw[:2] == b"\xff\xfe" else raw.decode("mbcs", "replace")
        for line in text.splitlines():
            item = _norm_mac(line.split(",")[0].strip().strip('"'))
            if item:
                found.add(item)
    except Exception:
        pass
    return sorted(found)


def machine_code() -> str:
    macs = machine_macs() or ["nomac"]
    digest = hashlib.sha1(("|".join(macs) + "|" + socket.gethostname().lower()).encode("utf-8")).hexdigest()
    return digest[:16].upper()


def license_paths() -> list[Path]:
    paths = [MACHINE_DIR / LICENSE_NAME]
    if getattr(sys, "frozen", False):
        paths.insert(0, Path(sys.executable).resolve().parent / LICENSE_NAME)
    else:
        paths.insert(0, Path(__file__).resolve().parent.parent / LICENSE_NAME)
    out = []
    seen = set()
    for path in paths:
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        out.append(path)
    return out


def _xor_bytes(data: bytes, key: bytes) -> bytes:
    return bytes(item ^ key[index % len(key)] for index, item in enumerate(data))


def encode_license(macs: list[str] | None = None) -> bytes:
    key = os.environ.get("TDK_LICENSE_KEY", "").encode("utf-8")
    if not key:
        raise RuntimeError("请先设置 TDK_LICENSE_KEY 环境变量。")
    items = [_norm_mac(item) for item in (macs or machine_macs())]
    items = [item for item in items if item] or machine_macs()
    body = json.dumps(
        {"a": "TDK", "m": items, "h": socket.gethostname().lower(), "t": int(time.time())},
        separators=(",", ":"),
    ).encode("utf-8")
    sig = hmac.new(key, body, hashlib.sha256).digest()
    return _LICENSE_MARK + _xor_bytes(sig + body, key)


def decode_license(blob: bytes) -> dict | None:
    key = os.environ.get("TDK_LICENSE_KEY", "").encode("utf-8")
    if not key or not blob.startswith(_LICENSE_MARK):
        return None
    packed = _xor_bytes(blob[len(_LICENSE_MARK):], key)
    if len(packed) <= 32:
        return None
    sig, body = packed[:32], packed[32:]
    if not hmac.compare_digest(sig, hmac.new(key, body, hashlib.sha256).digest()):
        return None
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or data.get("a") != "TDK":
        return None
    return data


def write_license_file(dest: Path, macs: list[str] | None = None) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(encode_license(macs))
    return dest


def license_is_valid(blob: bytes | None = None) -> bool:
    if blob is None:
        for path in license_paths():
            if not path.is_file():
                continue
            try:
                data = path.read_bytes()
            except OSError:
                continue
            if license_is_valid(data):
                return True
        return False
    data = decode_license(blob)
    if not data:
        return False
    licensed = {_norm_mac(item) for item in (data.get("m") or []) if _norm_mac(item)}
    current = set(machine_macs())
    return bool(licensed and current and licensed.intersection(current))
