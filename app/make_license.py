# -*- coding: utf-8 -*-
"""双击即可为本机生成授权文件，不需要安装 Python。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from license_core import (  # noqa: E402
    LICENSE_NAME,
    MACHINE_DIR,
    license_is_valid,
    machine_code,
    machine_macs,
    write_license_file,
)


def _notify(title: str, text: str) -> None:
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, title, 0x40)
        return
    except Exception:
        pass
    print(text)


def issue_local(macs: list[str] | None = None) -> list[Path]:
    targets = [MACHINE_DIR / LICENSE_NAME]
    if getattr(sys, "frozen", False):
        targets.insert(0, Path(sys.executable).resolve().parent / LICENSE_NAME)
    written = []
    seen = set()
    for dest in targets:
        key = str(dest)
        if key in seen:
            continue
        seen.add(key)
        written.append(write_license_file(dest, macs))
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description="生成本机授权文件")
    parser.add_argument("--mac", action="append", default=[], help="指定网卡地址，可重复")
    parser.add_argument("--out", default="", help="额外输出路径")
    args = parser.parse_args()
    try:
        paths = issue_local(args.mac or None)
    except RuntimeError as exc:
        _notify("生成授权", str(exc))
        return 1
    if args.out:
        paths.append(write_license_file(Path(args.out), args.mac or None))
    ok = all(license_is_valid(path.read_bytes()) for path in paths)
    lines = [
        "已为本机生成授权文件。" if ok else "授权文件已写出，但当前电脑校验未通过。",
        "",
        "本机编号：" + machine_code(),
        "文件位置：",
        *[str(path) for path in paths],
        "",
        "把税务知识问答助手.exe 和同目录的 tdk.auth 放在一起即可使用。",
        "此授权绑定本机网卡，复制到其他电脑无效。",
    ]
    text = "\n".join(lines)
    if getattr(sys, "frozen", False) or sys.stdout is None:
        _notify("生成授权", text)
    else:
        print(text)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
