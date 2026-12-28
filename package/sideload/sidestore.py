"""从指定的 SideStore/AltStore 源选择单个应用的版本。"""

import hashlib
import json
import re
import subprocess
from pathlib import Path


def fetch(url, dest=None):
    # 只跟随 HTTPS 跳转，设置总时限，避免根更新脚本一直等待。
    args = [
        "curl",
        "-q",
        "-gfsSL",
        "--proto",
        "=https",
        "--proto-redir",
        "=https",
        "--max-time",
        "120" if dest else "12",
    ]
    if dest:
        args.extend(["-o", dest])
    result = subprocess.run([*args, "--", url], capture_output=True, check=False, timeout=125 if dest else 15)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace").strip())
    return result.stdout


def versions(url, bundle):
    source = json.loads(fetch(url))
    apps = [app for app in source["apps"] if app["bundleIdentifier"] == bundle]
    if len(apps) != 1:
        raise ValueError(f"源中应有且只有一个 {bundle}，实际 {len(apps)} 个")
    entries = apps[0].get("versions") or [apps[0]]
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise ValueError("无效的版本列表")
    return entries


def number(value):
    if not re.fullmatch(r"\d+(?:\.\d+)*", value):
        raise ValueError(f"无法安全比较版本号 {value!r}")
    parts = [int(n) for n in value.split(".")]
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def newer(entry, current):
    version, build = current
    if number(entry["version"]) != number(version):
        return number(entry["version"]) > number(version)
    return bool(entry.get("buildVersion")) and number(str(entry["buildVersion"])) > number(build)


def update(entries, current, get_os):
    # SideStore 按发布时间倒序排列。最新包要求更高版本的 iOS 时继续找兼容版本。
    os_version = None
    for entry in entries:
        if current is not None and not newer(entry, current):
            continue
        if entry.get("minOSVersion") or entry.get("maxOSVersion"):
            if os_version is None:
                os_version = number(get_os())
            if entry.get("minOSVersion") and number(entry["minOSVersion"]) > os_version:
                continue
            if entry.get("maxOSVersion") and number(entry["maxOSVersion"]) < os_version:
                continue
        return entry
    return None


def matches(entry, actual):
    version, build = actual
    return entry["version"] == version and str(entry.get("buildVersion", build)) == build


def download(entry, dest: Path):
    if "sha256" in entry:
        checksum = entry["sha256"]
        if not isinstance(checksum, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", checksum):
            raise ValueError("源中的 SHA-256 格式无效")
    fetch(entry["downloadURL"], dest)
    if "size" in entry and dest.stat().st_size != int(entry["size"]):
        raise ValueError("IPA 大小与源不符")
    if "sha256" in entry:
        with dest.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != entry["sha256"].lower():
                raise ValueError("IPA 的 SHA-256 与源不符")
