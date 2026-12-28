#!/usr/bin/env python3
"""使用 Swipt 的设备通道和 Xcode 自动签名，原位续签已安装的本地 IPA。"""

import argparse
import hashlib
import json
import os
import plistlib
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
import tty
import zipfile
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

import sidestore

CACHE = Path(__file__).resolve().parent / "ipa"
RETRY_DELAYS = (1, 2)

PROFILES = Path.home() / "Library/Developer/Xcode/UserData/Provisioning Profiles"
ERRORS = (
    OSError,
    ValueError,
    RuntimeError,
    subprocess.SubprocessError,
    zipfile.BadZipFile,
    KeyError,
    TypeError,
)


def color(text, code, *, error=False):
    stream = sys.stderr if error else sys.stdout
    if not stream.isatty() or "NO_COLOR" in os.environ or os.environ.get("TERM") == "dumb":
        return text
    return f"\033[{code}m{text}\033[0m"


def section(title, *, first=False):
    if not first:
        print()
    print(color("==>", "32"), color(title, "1"), flush=True)


def field(label, value):
    # 标签统一使用四个汉字，避免按字符数补空格导致中文列错位。
    print(f"    {color(label, '36')}  {value}", flush=True)


def progress(message):
    print(f"    {color('→', '34')} {message}", flush=True)


def success(message):
    print(f"    {color('✓', '32')} {message}", flush=True)


def problem(message, *, warning=False):
    mark = color("!" if warning else "✗", "33" if warning else "31", error=True)
    print(f"    {mark} {message}", file=sys.stderr, flush=True)


def run(*args, cwd=None, timeout=30, stdin=subprocess.DEVNULL):
    result = subprocess.run(args, stdin=stdin, capture_output=True, cwd=cwd, timeout=timeout, check=False)
    if result.returncode:
        message = (result.stderr + result.stdout).decode(errors="replace").strip()
        raise RuntimeError(f"{Path(args[0]).name} 失败 ({result.returncode}) {message}")
    return result.stdout


class DeviceUnavailable(RuntimeError):
    """Swipt 未在本次局域网发现中找到目标设备。"""


def driver_request(command, *args, timeout):
    # 与 swipt sideload 相同的设备列表和安装通道，不要求手机端 Swipt 正在运行。
    swipt = shutil.which("swipt")
    if not swipt:
        raise RuntimeError("找不到 swipt")
    binary = Path(swipt).resolve().with_name("swipt-driver")
    # driver 将 stdin 的 EOF 当作取消信号，必须让写端存活至命令退出。
    reader, writer = os.pipe()
    with os.fdopen(reader, "rb") as pipe, os.fdopen(writer, "wb"):
        result = subprocess.run(
            [binary, "device", command, *args], stdin=pipe, capture_output=True, timeout=timeout, check=False
        )
    if result.returncode:
        try:
            error = json.loads(result.stdout.splitlines()[-1])["error"]
        except (IndexError, KeyError, ValueError, TypeError):
            detail = (result.stderr or result.stdout).decode(errors="replace").strip()
            raise RuntimeError(f"swipt-driver {command} 失败 ({result.returncode}) {detail}") from None
        if error.get("code") == "device_not_listed":
            raise DeviceUnavailable("暂时找不到已配对的设备")
        raise RuntimeError(error.get("message") or f"swipt-driver {command} 失败")
    results = [json.loads(line)["result"] for line in result.stdout.splitlines()]
    if command == "list":
        return results
    if len(results) != 1:
        raise RuntimeError(f"swipt-driver device {command} 返回异常")
    return results[0]


def retry_query(query, label):
    for attempt, delay in enumerate(RETRY_DELAYS, 1):
        try:
            result = query()
            if result is not None:
                return result
        except (DeviceUnavailable, subprocess.TimeoutExpired):
            pass
        progress(f"设备暂时不可达，重试{label}（{attempt}/{len(RETRY_DELAYS)}）…")
        time.sleep(delay)
    return query()


def driver(command, *args, timeout=20):
    # 只重试只读请求。list 在匹配目标设备后再判断，install 永远只发一次。
    if command in ("apps", "profiles"):
        return retry_query(lambda: driver_request(command, *args, timeout=timeout), "查询")
    return driver_request(command, *args, timeout=timeout)


def find_device(name):
    def label(value):
        # swipt/internal/cli/connection.go 的 labelName
        parts = re.findall(r"[A-Za-z0-9]+", re.sub("['’]", "", value))
        return ("-".join(parts) or value).casefold()

    matches = {
        d["udid"]
        for d in driver("list", timeout=8)
        if not d.get("virtual")
        and d["paired"]
        and (name.casefold() == d["udid"].casefold() or label(name) == label(d["name"]))
    }
    if len(matches) > 1:
        raise RuntimeError(f"有多台同名设备 {name}，请指定 UDID")
    return next(iter(matches), None)


def swipt_attempt(command):
    # Swipt 只向 stderr 输出步骤。保留终端模式和实时进度，同时记录被动画擦掉的步骤。
    terminal = sys.stderr.isatty()
    reader, writer = os.openpty() if terminal else os.pipe()
    with os.fdopen(reader, "rb", buffering=0) as source, os.fdopen(writer, "wb") as dest:
        if terminal:
            tty.setraw(writer)
        os.set_blocking(reader, False)
        log = bytearray()
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stderr=dest) as process:
            deadline = time.monotonic() + 300
            try:
                # macOS 关闭伪终端写端时可能丢弃未读数据。子进程退出后先读完再关闭。
                while True:
                    code = process.poll()
                    chunk = source.read(8192)
                    if chunk:
                        log.extend(chunk)
                        sys.stderr.buffer.write(chunk)
                        sys.stderr.buffer.flush()
                    elif code is not None:
                        return code, log.decode(errors="replace")
                    else:
                        select.select([reader], [], [], 0.1)
                    if time.monotonic() >= deadline:
                        raise subprocess.TimeoutExpired(command, 300)
            finally:
                if process.poll() is None:
                    process.kill()


def swipt_discovery_failed(log):
    # 安装后也会显示「正在检查」。必须确认此前的每一步都是已知的只读操作。
    checked = False
    for line in re.sub(r"\033\[[0-9;?]*[a-zA-Z]", "", log).splitlines():
        line = re.sub(r"^[⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏✔✖]\s+| \d+s$", "", line.strip())
        if not line:
            continue
        if re.fullmatch(
            r"正在查找设备|正在检查最新版本|正在检查 .+ 上的 Swipt|"
            r"正在尋找裝置|正在檢查最新版本|正在檢查 .+ 上的 Swipt|"
            r"looking for devices|checking the latest release|checking Swipt on .+",
            line,
        ):
            checked = True
            continue
        return checked and bool(
            re.match(
                r"(?:错误：|錯誤：|error: )"
                r"(?:the device is neither connected to this computer nor found on the local network: \S+|"
                r"没有 iPhone、iPad 或 Android 设备连接到此电脑，在本地网络上也找不到|"
                r"没有名为 .+ 的已连接设备；已连接的设备：|"
                r"沒有 iPhone、iPad 或 Android 裝置連接到此電腦，在區域網路上也找不到|"
                r"沒有名為 .+ 的已連接裝置；已連接的裝置：|"
                r"No iPhone, iPad or Android device is connected to this computer or found on the local network|"
                r"No connected device is named .+; connected devices:)",
                line,
            )
        )
    return False


def update_swipt(command):
    for attempt in range(len(RETRY_DELAYS) + 1):
        code, log = swipt_attempt(command)
        if not code:
            if attempt:
                success("Swipt 重试成功")
            return
        if code != 1 or attempt == len(RETRY_DELAYS) or not swipt_discovery_failed(log):
            raise RuntimeError(f"命令退出码 {code}")
        progress(f"Swipt 暂时找不到设备，重试检查（{attempt + 1}/{len(RETRY_DELAYS)}）…")
        time.sleep(RETRY_DELAYS[attempt])


def resolve_target(apps, profiles, original, team, allow_new):
    """先找目标应用自己的后缀。首次签名才从其他已安装应用推断团队。"""
    matches = []
    teams = set()
    for app in apps:
        bundle = app["bundleIdentifier"]
        base, _, suffix = bundle.rpartition(".")
        if not re.fullmatch("[A-Z0-9]{10}", suffix):
            continue
        if current_profile(profiles, bundle, suffix):
            teams.add(suffix)
        if base == original:
            if not team or team == suffix:
                matches.append((app, suffix))
            allow_new = False
    if len(matches) > 1:
        raise RuntimeError(f"{original} 有多个匹配的安装，请通过 --team 指定团队")
    if matches:
        app, team = matches[0]
        return app["bundleIdentifier"], team, (app["version"], app["bundleVersion"])
    # 无团队后缀的开发版必须有精确匹配的描述文件，避免覆盖同名商店版。
    for app in apps:
        if app["bundleIdentifier"] == original:
            owners = {
                p["teamIdentifier"]
                for p in profiles
                if p["name"] == "iOS Team Provisioning Profile: " + original
                and (not team or team == p["teamIdentifier"])
            }
            if len(owners) == 1:
                return original, owners.pop(), (app["version"], app["bundleVersion"])
            raise RuntimeError(f"无法确认 {original} 现有安装的签名团队")
    if not allow_new:
        raise RuntimeError(f"未找到 {original} 的匹配安装，请核对 IPA 和 --team")
    if not team:
        if len(teams) != 1:
            raise RuntimeError("无法确定唯一的签名团队，请通过 --team 指定")
        team = teams.pop()
    return f"{original}.{team}", team, None


def needs_renewal(created, expires):
    # 和 swipt 一样，剩余有效期不足一半时续签。
    return expires <= created or datetime.now(UTC) > created + (expires - created) / 2


def current_profile(profiles, bundle, team):
    # 不用其他应用的通配描述文件推断当前应用的到期日。
    matches = [
        p
        for p in profiles
        if p["teamIdentifier"] == team and p["name"] == "iOS Team Provisioning Profile: " + bundle
    ]
    return max(matches, key=lambda p: datetime.fromisoformat(p["expirationDate"]), default=None)


def show_installed(bundle, current, profile):
    field("应用标识", bundle)
    field("当前版本", f"{current[0]} ({current[1]})")
    if not profile:
        field("签名到期", "未找到描述文件")
        return True
    expires = datetime.fromisoformat(profile["expirationDate"])
    field("签名到期", f"{expires.astimezone():%Y-%m-%d %H:%M %Z}")
    return needs_renewal(datetime.fromisoformat(profile["creationDate"]), expires)


def metadata(archive):
    paths = [p for p in archive.namelist() if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", p)]
    if len(paths) != 1:
        raise ValueError("IPA 必须包含唯一的 Payload/*.app/Info.plist")
    info = plistlib.loads(archive.read(paths[0]))
    return Path(paths[0]).parent, info


def extract(archive, folder, dest):
    for member in archive.infolist():
        path = Path(member.filename)
        if not path.is_relative_to(folder):
            continue
        if ".." in path.parts or (member.external_attr >> 16) & 0o170000 == 0o120000:
            raise ValueError(f"IPA 内含不支持的路径或符号链接 {path}")
        target = Path(archive.extract(member, dest))
        if not member.is_dir() and member.external_attr >> 16 & 0o111:
            target.chmod(0o755)
    return dest / folder


def provision(work, bundle, team, udid, entitlements):
    work.mkdir()
    (work / "Provision.entitlements").write_bytes(plistlib.dumps(entitlements))
    project = work / "Provision.xcodeproj"
    project.mkdir()
    shutil.copyfile(Path(__file__).with_name("project.pbxproj"), project / "project.pbxproj")
    (work / "main.c").write_text("int main(void) { return 0; }\n")
    stub = work / "Products/Provision.app"
    profile = stub / "embedded.mobileprovision"

    def build():
        run(
            "xcodebuild",
            "-quiet",
            "-project",
            project,
            "-scheme",
            "Provision",
            "-configuration",
            "Release",
            "-destination",
            f"id={udid}",
            "-derivedDataPath",
            work / "DerivedData",
            f"CONFIGURATION_BUILD_DIR={stub.parent}",
            f"DEVELOPMENT_TEAM={team}",
            f"PRODUCT_BUNDLE_IDENTIFIER={bundle}",
            "CODE_SIGN_ENTITLEMENTS=Provision.entitlements",
            "-allowProvisioningUpdates",
            "build",
            cwd=work,
            timeout=180,
        )
        data = plistlib.loads(run("security", "cms", "-D", "-i", profile), aware_datetime=True)
        if team not in data["TeamIdentifier"] or udid not in data["ProvisionedDevices"]:
            raise ValueError("Xcode 描述文件与目标团队或设备不匹配")
        return data

    data = build()
    if needs_renewal(data["CreationDate"], data["ExpirationDate"]):
        # Xcode 有时会复用旧描述文件。只暂存与本次构建逐字节相同的文件。
        cached = PROFILES / (data["UUID"] + ".mobileprovision")
        if not cached.is_file() or cached.is_symlink() or cached.read_bytes() != profile.read_bytes():
            raise RuntimeError("Xcode 返回即将过期的描述文件，无法确认本地缓存")
        backup = work / cached.name
        cached.rename(backup)
        try:
            data = build()
        finally:
            if not cached.exists():
                backup.rename(cached)
        if needs_renewal(data["CreationDate"], data["ExpirationDate"]):
            raise RuntimeError("Xcode 未能续期描述文件")

    signed_rights = run("codesign", "-d", "--entitlements", "-", "--xml", stub)
    if plistlib.loads(signed_rights)["application-identifier"] != f"{team}.{bundle}":
        raise ValueError(f"Xcode 签名身份与 {bundle} 不匹配")
    rights = work / "entitlements.plist"
    rights.write_bytes(signed_rights)
    run("codesign", "-d", f"--extract-certificates={work}/cert", stub)
    identity = hashlib.sha1((work / "cert0").read_bytes()).hexdigest()
    return profile, data, rights, identity


def signing_rights(bundle, bundle_id):
    # 未签名发布包没有 entitlements。已有权限交给 Xcode 配置，签名身份由新团队生成。
    result = subprocess.run(
        ["codesign", "-d", "--entitlements", "-", "--xml", bundle],
        check=False,
        capture_output=True,
        timeout=15,
    )
    if result.returncode and (bundle / "_CodeSignature").exists():
        raise ValueError(f"无法读取 {bundle.name} 的签名权限")
    rights = plistlib.loads(result.stdout) if result.stdout else {}
    groups = rights.get("keychain-access-groups", [])
    if groups and groups != [rights.get("application-identifier")]:
        raise ValueError(f"{bundle.name} 使用了自定义钥匙串组，无法自动映射")
    for key in ("application-identifier", "com.apple.developer.team-identifier", "get-task-allow"):
        rights.pop(key, None)
    rights["keychain-access-groups"] = ["$(AppIdentifierPrefix)" + bundle_id]
    return rights


def sign(app, original, target, team, udid, work):
    # 先签内部代码，再签扩展和主应用。每个 appex 需要独立的描述文件。
    nested = sorted(app.rglob("*"), key=lambda p: len(p.parts), reverse=True)
    if any(p.suffix == ".app" for p in nested):
        raise ValueError("暂不支持嵌套的 Watch/App Clip 应用")
    identity = None
    profiles = []
    for index, bundle in enumerate([p for p in nested if p.suffix == ".appex"] + [app]):
        path = bundle / "Info.plist"
        info = plistlib.loads(path.read_bytes())
        old = info["CFBundleIdentifier"]
        if bundle == app and old != original:
            raise ValueError("解包后的应用标识与 IPA 不符")
        if bundle != app and not old.startswith(original + "."):
            raise ValueError(f"扩展标识与主应用不匹配 {old}")
        new = target + old[len(original) :]
        validate_id(new)
        profile, data, rights, cert = provision(
            work / f"sign-{index}", new, team, udid, signing_rights(bundle, new)
        )
        if identity and identity != cert:
            raise ValueError("扩展与主应用的签名证书不一致")
        identity = cert
        profiles.append(data)
        info["CFBundleIdentifier"] = new
        tasks = info.get("BGTaskSchedulerPermittedIdentifiers", [])
        for i, name in enumerate(tasks):
            if name.startswith(original + "."):
                tasks[i] = target + name[len(original) :]
        path.write_bytes(plistlib.dumps(info, fmt=plistlib.FMT_BINARY))
        shutil.copyfile(profile, bundle / "embedded.mobileprovision")
        args = ["codesign", "--force", "--sign", cert, "--timestamp=none"]
        for child in nested:
            if child.suffix in (".framework", ".dylib"):
                owner = next(p for p in child.parents if p.suffix in (".app", ".appex"))
                if owner == bundle:
                    run(*args, child)
        run(*args, "--entitlements", rights, bundle)
    run("codesign", "--verify", "--deep", "--strict", app)
    return profiles


def validate_id(value):
    if not re.fullmatch(r"[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+", value):
        raise ValueError(f"无效的 Bundle ID {value!r}")


def version(info):
    return info["CFBundleShortVersionString"], str(info["CFBundleVersion"])


def check_ipa(ipa, original, current, entry=None):
    with zipfile.ZipFile(ipa) as archive:
        _, info = metadata(archive)
    if info["CFBundleIdentifier"] != original:
        raise ValueError(f"IPA 不属于 {original}")
    actual = version(info)
    if entry and not sidestore.matches(entry, actual):
        raise ValueError("IPA 的版本或 build 与源不符")
    if current and actual != current and not (entry and sidestore.newer(entry, current)):
        raise ValueError(f"续签需要已安装的 {current}，IPA 为 {actual}")
    return actual


def cached_ipa(original, current):
    if not all(re.fullmatch(r"[a-zA-Z0-9.+-]+", field) for field in current):
        raise ValueError(f"无效的版本或 build {current}")
    return CACHE / f"{original}-{current[0]}-{current[1]}.ipa"


def ios_version(udid):
    output = run(
        "xcrun", "devicectl", "list", "devices", "--quiet", "--timeout", "6", "--json-output", "-", timeout=10
    )
    for device in json.loads(output)["result"]["devices"]:
        if device["hardwareProperties"].get("udid") == udid:
            return device["deviceProperties"]["osVersionNumber"]
    raise RuntimeError("未能确认设备 iOS 版本")


def download_ipa(args, entry, current, work):
    field("选定版本", f"{entry['version']} ({entry.get('buildVersion', '?')})")
    if args.dry_run:
        progress("将从源下载并核对 IPA")
        return None
    progress("正在下载并核对 IPA…")
    ipa = work / "download.ipa"
    sidestore.download(entry, ipa)
    return ipa, check_ipa(ipa, args.app, current, entry)


def choose_ipa(args, current, due, work, udid):
    """优先升级。源不可用时仍可用匹配的原包续签，绝不回退到旧版本。"""
    if args.ipa and (current is None or (args.sign_only and not args.source)):
        return args.ipa, check_ipa(args.ipa, args.app, None)
    if current is None:
        entries = sidestore.versions(args.source, args.app)
        entry = sidestore.update(entries, None, lambda: ios_version(udid))
        if not entry:
            raise ValueError("源中没有兼容当前 iOS 的版本")
        return download_ipa(args, entry, None, work)
    local = args.ipa or cached_ipa(args.app, current)
    entries = []
    if args.source:
        try:
            entries = sidestore.versions(args.source, args.app)
            latest = entries[0]
            field("源中最新", f"{latest['version']} ({latest.get('buildVersion', '?')})")
            entry = sidestore.update(entries, current, lambda: ios_version(udid))
            if entry:
                return download_ipa(args, entry, current, work)
        except ERRORS as error:
            problem(f"源更新失败，保留当前版本。{error}", warning=True)
    if not due:
        success("暂不需要续签")
        return None
    # 新版下载或校验失败时，同一份清单里仍可能有当前版本的原包。
    if entries and not local.is_file():
        entry = next((e for e in entries if sidestore.matches(e, current)), None)
        if not entry:
            raise ValueError("源中没有与手机匹配的版本")
        return download_ipa(args, entry, current, work)
    return local, check_ipa(local, args.app, current)


def verify_install(udid, bundle, expected, signed_profiles):
    progress("正在核对真机版本和描述文件…")
    try:
        updated = [a for a in driver("apps", "-d", udid) if a["bundleIdentifier"] == bundle]
        uuids = {p["uuid"].lower() for p in driver("profiles", "-d", udid)}
    except ERRORS as error:
        raise RuntimeError(f"安装命令已成功，真机回读未完成。{error}") from error
    if len(updated) != 1 or (updated[0]["version"], updated[0]["bundleVersion"]) != expected:
        raise RuntimeError("安装后应用信息与预期不符")
    if not all(p["UUID"].lower() in uuids for p in signed_profiles):
        raise RuntimeError("安装后未找到新描述文件")
    expiry = min(p["ExpirationDate"] for p in signed_profiles).astimezone()
    print()
    success("安装验证通过")
    field("安装版本", f"{expected[0]} ({expected[1]})")
    field("签名到期", f"{expiry:%Y-%m-%d %H:%M %Z}")


def read_installed(udid):
    return driver("apps", "-d", udid), driver("profiles", "-d", udid)


def preview_swipt(apps, profiles):
    for app in apps:
        identifier = app["bundleIdentifier"]
        if re.fullmatch(r"io\.nekohasekai\.swipt\.[A-Z0-9]{10}", identifier):
            profile = current_profile(profiles, identifier, identifier.rsplit(".", 1)[1])
            show_installed(identifier, (app["version"], app["bundleVersion"]), profile)


def refresh(args, udid, installed, name=None):
    if not args.app:
        with zipfile.ZipFile(args.ipa) as archive:
            info = metadata(archive)[1]
            args.app = info["CFBundleIdentifier"]
            name = info.get("CFBundleDisplayName") or info.get("CFBundleName")
    validate_id(args.app)
    section(name or args.app.rsplit(".", 1)[-1])
    apps, profiles = installed()
    bundle, team, current = resolve_target(
        apps, profiles, args.app, args.team, args.install or bool(args.sign_only and args.ipa)
    )
    if current:
        due = show_installed(bundle, current, current_profile(profiles, bundle, team))
    else:
        field("应用标识", bundle)
        field("安装状态", "尚未安装")
        due = True

    with tempfile.TemporaryDirectory(prefix="sideload-") as tmp:
        work = Path(tmp)
        choice = choose_ipa(args, current, due or args.force or bool(args.sign_only), work, udid)
        if not choice:
            return
        ipa, expected = choice
        if args.dry_run:
            progress(f"将使用 {ipa.name} 签名并安装")
            return
        if args.sign_only:
            section("导出签名包")
        elif not current:
            section("首次安装")
        elif expected != current:
            section("更新版本")
        else:
            section("强制续签" if args.force else "续签")
        field("签名团队", team)
        field("目标版本", f"{expected[0]} ({expected[1]})")
        progress("正在使用 Xcode 签名并验签…")
        with zipfile.ZipFile(ipa) as archive:
            folder, info = metadata(archive)
            if info["CFBundleIdentifier"] != args.app or version(info) != expected:
                raise ValueError("IPA 已发生变化")
            payload = extract(archive, folder, work)
        signed_profiles = sign(payload, args.app, bundle, team, udid, work)
        if args.sign_only:
            run("ditto", "-c", "-k", "--keepParent", "--norsrc", work / "Payload", work / "signed.ipa")
            with (work / "signed.ipa").open("rb") as signed, args.sign_only.open("xb") as output:
                shutil.copyfileobj(signed, output)
            success(f"已导出签名包，未安装  {args.sign_only}")
            return
        progress(f"正在安装到 {args.device}…")
        driver("install", "-d", udid, payload, bundle, timeout=180)
        verify_install(udid, bundle, expected, signed_profiles)
        if ipa.parent == work:
            CACHE.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=CACHE) as temp:
                staged = Path(temp) / "verified.ipa"
                shutil.copyfile(ipa, staged)
                staged.replace(cached_ipa(args.app, expected))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-d", "--device", required=True, help="Swipt 设备名或 UDID")
    parser.add_argument("ipa", type=Path, nargs="?", help="与当前安装版本相同的原始 IPA")
    parser.add_argument("--app", help="原始 Bundle ID，缺省从 IPA 读取")
    parser.add_argument("--source", help="SideStore/AltStore 的 HTTPS 源地址")
    parser.add_argument("--team", help="有多个匹配安装时指定团队 ID")
    parser.add_argument("--install", action="store_true", help="允许首次安装指定的本地 IPA 或源中应用")
    parser.add_argument(
        "--target",
        action="append",
        nargs=3,
        metavar=("NAME", "BUNDLE", "SOURCE"),
        help="批量更新已安装应用，可重复指定名称、原始 Bundle ID 和源地址",
    )
    parser.add_argument("--swipt", action="store_true", help="同时执行 swipt sideload update")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="只检查设备和更新，不下载 IPA 或安装")
    mode.add_argument("--force", action="store_true", help="立即重签，即使尚未到期")
    mode.add_argument("--sign-only", type=Path, metavar="OUTPUT", help="只输出签名后的 IPA，不安装")
    args = parser.parse_args()
    if args.target:
        if args.ipa or args.app or args.source or args.install or args.sign_only:
            parser.error("--target 仅用于批量更新，不能与单应用参数混用")
        if len({bundle for _, bundle, _ in args.target}) != len(args.target):
            parser.error("请勿重复指定同一应用")
    elif not args.app and not args.ipa:
        parser.error("需要 IPA、--app 或 --target")
    if args.install and (args.swipt or bool(args.ipa) == bool(args.source)):
        parser.error("--install 仅用于单个本地 IPA 或指定 --app 和 --source 的应用")
    if args.team and not re.fullmatch("[A-Z0-9]{10}", args.team):
        parser.error("无效的团队 ID")
    section("iPhone 侧载更新" + ("（预览）" if args.dry_run else ""), first=True)
    field("目标设备", args.device)
    try:
        udid = retry_query(lambda: find_device(args.device), "发现")
    except ERRORS as error:
        problem(f"设备探测失败：{error}")
        return 1
    if not udid:
        field("设备状态", "未发现已配对的设备，跳过侧载更新")
        return 0

    # 同一轮只读一次应用和描述文件。安装后的校验始终另外回读真机。
    @cache
    def installed():
        return read_installed(udid)

    status = 0
    if args.swipt and not args.sign_only:
        command = ["swipt", "sideload", "update", "-d", args.device]
        try:
            if args.dry_run:
                snapshot = installed()
                section("Swipt")
                field("预览命令", " ".join(command))
                preview_swipt(*snapshot)
            else:
                section("Swipt")
                field("执行命令", " ".join(command))
                update_swipt(command)
        except ERRORS as error:
            if args.dry_run:
                problem(f"设备预览失败：{error}")
                return 1
            problem(f"Swipt 更新失败：{error}")
            status = 1
    for name, bundle, source in args.target or [(None, args.app, args.source)]:
        task = argparse.Namespace(**vars(args))
        task.app, task.source = bundle, source
        try:
            refresh(task, udid, installed, name)
        except ERRORS as error:
            problem(f"{name or 'IPA'} 更新失败：{error}")
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
