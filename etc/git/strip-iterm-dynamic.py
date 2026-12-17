#!/usr/bin/env python3
"""从 Git 接收的 iTerm2 plist 中去掉由动态 Profile 生成的副本。"""

import plistlib
import subprocess
import sys


def convert(data: bytes, fmt: str) -> bytes:
    return subprocess.check_output(
        ["/usr/bin/plutil", "-convert", fmt, "-o", "-", "-"], input=data
    )


def clean(data: bytes) -> bytes:
    # iTerm2 的热键可能包含原始 ESC 字符，plistlib 无法直接解析这种 XML。
    prefs = plistlib.loads(convert(data, "binary1"))
    profiles = prefs.get("New Bookmarks")
    if not isinstance(profiles, list):
        return data

    static = [p for p in profiles if p.get("Is Dynamic Profile") is not True]
    if len(static) == len(profiles):
        return data

    prefs["New Bookmarks"] = static
    return convert(plistlib.dumps(prefs, fmt=plistlib.FMT_BINARY), "xml1")


if __name__ == "__main__":
    sys.stdout.buffer.write(clean(sys.stdin.buffer.read()))
