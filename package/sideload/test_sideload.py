"""离线测试，所有设备、Xcode 和网络操作均使用替身。"""

import hashlib
import io
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import call, patch

import sideload
import sidestore

BASE = "org.example.Reader"
TEAM = "12345ABCDE"
OTHER = "ABCDEF9876"
BUNDLE = f"{BASE}.{TEAM}"
DEVICE = {"name": "Moon’s iPhone", "paired": True, "udid": "test-phone", "virtual": False}
APP = {"bundleIdentifier": BUNDLE, "version": "1.0", "bundleVersion": "9"}
LATEST = {"version": "1.0", "buildVersion": "10", "downloadURL": "https://example.org/app.ipa"}
SWIPT_COMMAND = ["swipt", "sideload", "update", "-d", "Moons-iPhone"]
MISSING_DEVICE = "the device is neither connected to this computer nor found on the local network: test-phone"
SCREEN = "io.nekohasekai.screensharing"
SCREEN_SOURCE = "https://github.com/nekohasekai/open-screen-sharing/releases/latest/download/altstore.json"
SCREEN_ID = f"{SCREEN}.{TEAM}"
SCREEN_APP = {"bundleIdentifier": SCREEN_ID, "version": "1.1.1", "bundleVersion": "109"}
SCREEN_ENTRY = dict(LATEST, version="1.1.1", buildVersion="109", minOSVersion="15.0")


def profile(bundle=BUNDLE, team=TEAM, age=1):
    start = datetime.now(UTC) - timedelta(days=age)
    return {
        "teamIdentifier": team,
        "name": "iOS Team Provisioning Profile: " + bundle,
        "creationDate": start.isoformat(),
        "expirationDate": (start + timedelta(days=7)).isoformat(),
        "uuid": "new-profile",
    }


def ipa(path, build="9", bundle=BASE, version="1.0"):
    info = {"CFBundleIdentifier": bundle, "CFBundleShortVersionString": version, "CFBundleVersion": build}
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Payload/Reader.app/Info.plist", plistlib.dumps(info))
    return path


class SideloadTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sleep = self.enterContext(patch("time.sleep"))
        self.enterContext(patch.object(sideload, "CACHE", self.root))
        self.real_driver = sideload.driver
        self.driver = self.enterContext(patch.object(sideload, "driver"))
        self.run_command = self.enterContext(patch.object(subprocess, "run"))
        self.real_attempt = sideload.swipt_attempt
        self.enterContext(patch.object(sideload, "swipt_attempt", side_effect=AssertionError))
        self.fetch = self.enterContext(patch.object(sidestore, "fetch"))
        self.real_sign = sideload.sign
        self.sign = self.enterContext(patch.object(sideload, "sign"))
        self.sign.return_value = [{"UUID": "NEW-PROFILE", "ExpirationDate": datetime.now(UTC)}]
        self.out = self.enterContext(redirect_stdout(io.StringIO()))
        self.err = self.enterContext(redirect_stderr(io.StringIO()))

    def cli(self, *options):
        with patch.object(sys, "argv", ["sideload.py", "-d", "Moons-iPhone", "--app", BASE, *options]):
            return sideload.main()

    def batch(self, *options):
        argv = [
            "sideload.py",
            "-d",
            "Moons-iPhone",
            "--swipt",
            "--target",
            "Reader",
            BASE,
            "https://example.org/source.json",
            "--target",
            "Screen Sharing",
            SCREEN,
            SCREEN_SOURCE,
            *options,
        ]
        with patch.object(sys, "argv", argv):
            return sideload.main()

    def test_batch_preview_uses_one_snapshot_and_separate_sources(self):
        self.driver.side_effect = [[DEVICE], [APP, SCREEN_APP], [profile(), profile(SCREEN_ID)]]
        with patch.object(sidestore, "versions", side_effect=[[LATEST], [SCREEN_ENTRY]]) as versions:
            self.assertEqual(self.batch("--dry-run"), 0)
        self.assertEqual(
            versions.call_args_list,
            [call("https://example.org/source.json", BASE), call(SCREEN_SOURCE, SCREEN)],
        )
        self.assertEqual([c.args[0] for c in self.driver.call_args_list], ["list", "apps", "profiles"])
        output = self.out.getvalue()
        self.assertEqual(output.count("==> Swipt"), 1)
        self.assertIn("将从源下载", output.split("==> Screen Sharing")[0])
        self.assertIn("暂不需要续签", output.split("==> Screen Sharing")[1])
        self.sign.assert_not_called()
        self.fetch.assert_not_called()

    def test_batch_failure_does_not_block_screen_renewal(self):
        self.driver.side_effect = [
            [DEVICE],
            [APP, SCREEN_APP],
            [profile(age=6), profile(SCREEN_ID, age=6)],
            None,
            [SCREEN_APP],
            [profile(SCREEN_ID)],
        ]
        ipa(sideload.cached_ipa(SCREEN, ("1.1.1", "109")), "109", SCREEN, "1.1.1")
        self.fetch.side_effect = OSError("offline")
        with patch.object(sideload, "swipt_attempt", return_value=(0, "")) as attempt:
            self.assertEqual(self.batch(), 1)
        attempt.assert_called_once_with(SWIPT_COMMAND)
        self.assertEqual(self.sign.call_args.args[1:4], (SCREEN, SCREEN_ID, TEAM))
        self.assertEqual(self.driver.call_args_list[3].args[-1], SCREEN_ID)
        self.assertIn("安装验证通过", self.out.getvalue())

    def test_batch_renews_both_once_and_verifies_each_install(self):
        apps = [APP, SCREEN_APP]
        self.driver.side_effect = [
            [DEVICE],
            apps,
            [profile(age=6), profile(SCREEN_ID, age=6)],
            None,
            apps,
            [profile()],
            None,
            apps,
            [profile(SCREEN_ID)],
        ]
        ipa(sideload.cached_ipa(BASE, ("1.0", "9")))
        ipa(sideload.cached_ipa(SCREEN, ("1.1.1", "109")), "109", SCREEN, "1.1.1")
        with (
            patch.object(sideload, "swipt_attempt", return_value=(0, "")) as attempt,
            patch.object(
                sidestore, "versions", side_effect=[[dict(LATEST, buildVersion="9")], [SCREEN_ENTRY]]
            ),
        ):
            self.assertEqual(self.batch(), 0, self.err.getvalue())
        attempt.assert_called_once_with(SWIPT_COMMAND)
        self.fetch.assert_not_called()
        self.assertEqual([c.args[2] for c in self.sign.call_args_list], [BUNDLE, SCREEN_ID])
        calls = self.driver.call_args_list
        self.assertEqual([c.args[-1] for c in calls if c.args[0] == "install"], [BUNDLE, SCREEN_ID])
        self.assertEqual(self.out.getvalue().count("安装验证通过"), 2)

    def test_batch_rejects_duplicate_targets_and_first_installs_before_device_access(self):
        for options in [("--target", "Duplicate", SCREEN, SCREEN_SOURCE), ("--install",)]:
            with self.subTest(options=options), self.assertRaises(SystemExit) as error:
                self.batch(*options)
            self.assertEqual(error.exception.code, 2)
        self.driver.assert_not_called()

    def test_first_install_from_source_checks_compatibility_and_caches_ipa(self):
        self.driver.side_effect = [[DEVICE], [APP], [profile()], None, [SCREEN_APP], [profile(SCREEN_ID)]]
        self.fetch.side_effect = lambda url, dest: ipa(dest, "109", SCREEN, "1.1.1")
        future = dict(SCREEN_ENTRY, buildVersion="110", minOSVersion="99.0")
        with (
            patch.object(sidestore, "versions", return_value=[future, SCREEN_ENTRY]),
            patch.object(sideload, "ios_version", return_value="27.3.1") as ios,
        ):
            self.assertEqual(self.cli("--app", SCREEN, "--source", SCREEN_SOURCE, "--install"), 0)
        ios.assert_called_once_with(DEVICE["udid"])
        self.assertEqual(self.sign.call_args.args[1:4], (SCREEN, SCREEN_ID, TEAM))
        self.assertTrue(sideload.cached_ipa(SCREEN, ("1.1.1", "109")).is_file())

    def test_source_install_requires_compatible_version_and_explicit_opt_in(self):
        self.driver.side_effect = [[DEVICE], [APP], [profile()]] * 2
        with patch.object(sidestore, "versions", return_value=[SCREEN_ENTRY]) as versions:
            self.assertEqual(self.cli("--app", SCREEN, "--source", SCREEN_SOURCE), 1)
            versions.assert_not_called()
            with patch.object(sideload, "ios_version", return_value="14.0"):
                self.assertEqual(self.cli("--app", SCREEN, "--source", SCREEN_SOURCE, "--install"), 1)
        self.fetch.assert_not_called()
        self.sign.assert_not_called()

    def test_offline(self):
        self.driver.return_value = [
            dict(DEVICE, paired=False),
            dict(DEVICE, virtual=True),
            dict(DEVICE, name="another device"),
        ]
        self.assertEqual(self.cli("--swipt", "--source", "https://example.org"), 0)
        self.assertEqual(self.driver.call_args_list, [call("list", timeout=8)] * 3)
        self.assertEqual(self.sleep.call_args_list, [call(1), call(2)])
        self.run_command.assert_not_called()
        self.fetch.assert_not_called()
        self.sign.assert_not_called()

    def test_ambiguous_device(self):
        self.driver.return_value = [DEVICE, dict(DEVICE, udid="second", name="Moon's iPhone")]
        self.assertEqual(self.cli("--swipt"), 1)
        self.sleep.assert_not_called()
        self.run_command.assert_not_called()

    def test_discovery_recovers_from_timeout_and_unrelated_device(self):
        self.driver.side_effect = [
            subprocess.TimeoutExpired("list", 8),
            [dict(DEVICE, name="other")],
            [DEVICE],
            [APP],
            [profile()],
        ]
        self.assertEqual(self.cli(), 0)
        self.assertEqual(self.sleep.call_args_list, [call(1), call(2)])
        self.assertEqual(self.out.getvalue().count("重试"), 2)

    def test_retry_shown_under_target_before_app_queries(self):
        self.driver.side_effect = self.real_driver
        with (
            patch.object(
                sideload,
                "driver_request",
                side_effect=[[DEVICE], sideload.DeviceUnavailable(), [APP], [profile()]],
            ) as request,
            patch.object(sideload, "swipt_attempt", return_value=(0, "")),
        ):
            self.assertEqual(self.cli("--swipt"), 0)
        output = self.out.getvalue()
        self.assertLess(output.index("==> Swipt"), output.index("==> Reader"))
        self.assertLess(output.index("==> Reader"), output.index("重试"))
        self.assertLess(output.index("重试"), output.index("当前版本"))
        self.assertEqual([c.args[0] for c in request.call_args_list], ["list", "apps", "apps", "profiles"])

    def test_preview_retries_shared_query_in_device_section_only(self):
        self.driver.side_effect = self.real_driver
        with patch.object(
            sideload,
            "driver_request",
            side_effect=[[DEVICE], [APP], sideload.DeviceUnavailable(), [profile()]],
        ) as request:
            self.assertEqual(self.cli("--swipt", "--dry-run"), 0)
        output = self.out.getvalue()
        self.assertLess(output.index("重试"), output.index("==> Swipt"))
        self.assertEqual(
            [c.args[0] for c in request.call_args_list], ["list", "apps", "profiles", "profiles"]
        )
        self.run_command.assert_not_called()

    def test_swipt_failure_does_not_block_ipa(self):
        self.driver.side_effect = [[DEVICE], [APP], [profile(age=5)], None, [APP], [profile()]]
        ipa(sideload.cached_ipa(BASE, ("1.0", "9")))
        with patch.object(sideload, "swipt_attempt", return_value=(1, "error: HTTP 403")) as attempt:
            self.assertEqual(self.cli("--swipt"), 1)
        attempt.assert_called_once_with(SWIPT_COMMAND)
        self.assertEqual(self.driver.call_args_list[3].args[0], "install")
        self.assertNotIn("IPA 更新失败", self.err.getvalue())

    def test_retry_swipt_read_only_discovery_and_pairing_check(self):
        self.driver.side_effect = [[DEVICE], [APP], [profile()]]
        missing = "looking for devices\nerror: No iPhone, iPad or Android device is connected to this computer or found on the local network; connect one and unlock it.\n"
        pairing = (
            "\r\033[2K⠏ 正在查找设备\r\033[2K⠙ 正在检查最新版本\r"
            "\033[31m✖\033[0m 正在检查 Moon's iPhone 上的 Swipt 2s\n"
            f"\033[?25h错误：{MISSING_DEVICE}\n"
        )
        with patch.object(
            sideload, "swipt_attempt", side_effect=[(1, missing), (1, pairing), (0, "")]
        ) as attempt:
            self.assertEqual(self.cli("--swipt"), 0)
        self.assertEqual(attempt.call_args_list, [call(SWIPT_COMMAND)] * 3)
        self.assertEqual(self.sleep.call_args_list, [call(1), call(2)])
        swipt = self.out.getvalue().split("==> Reader")[0]
        self.assertEqual(swipt.count("重试检查"), 2)
        self.assertIn("Swipt 重试成功", swipt)
        self.assertNotIn("更新失败", self.err.getvalue())

    def test_swipt_retry_exhaustion_still_checks_ipa(self):
        self.driver.side_effect = [[DEVICE], [APP], [profile()]]
        msg = f"checking Swipt on phone\nerror: {MISSING_DEVICE}"
        with patch.object(sideload, "swipt_attempt", return_value=(1, msg)) as attempt:
            self.assertEqual(self.cli("--swipt"), 1)
        self.assertEqual(attempt.call_count, 3)
        self.assertIn("Swipt 更新失败", self.err.getvalue())
        self.assertIn("暂不需要续签", self.out.getvalue())

    def test_never_replay_swipt_after_write_or_uncertain_error(self):
        for steps in ("正在安装到手机", "正在通过 Xcode 准备签名", "正在配对", "unknown step", ""):
            with self.subTest(steps=steps):
                self.driver.side_effect = [[DEVICE], [APP], [profile()]]
                log = (
                    f"正在查找设备\r⠙ {steps}\r正在检查 手机 上的 Swipt\n错误：{MISSING_DEVICE}"
                    if steps
                    else f"错误：{MISSING_DEVICE}"
                )
                with patch.object(sideload, "swipt_attempt", return_value=(1, log)) as attempt:
                    self.assertEqual(self.cli("--swipt"), 1)
                attempt.assert_called_once_with(SWIPT_COMMAND)
        self.sleep.assert_not_called()

    def test_swipt_timeout_does_not_repeat_or_block_ipa(self):
        self.driver.side_effect = [[DEVICE], [APP], [profile()]]
        with patch.object(
            sideload, "swipt_attempt", side_effect=subprocess.TimeoutExpired(SWIPT_COMMAND, 300)
        ) as attempt:
            self.assertEqual(self.cli("--swipt"), 1)
        attempt.assert_called_once_with(SWIPT_COMMAND)
        self.sleep.assert_not_called()
        self.assertIn("暂不需要续签", self.out.getvalue())

    def test_swipt_captures_and_relays_progress_in_both_modes(self):
        emit = "import sys\nsys.stderr.write(sys.argv[1 if sys.stderr.isatty() else 2])\nsys.exit(1)"
        spinner = "\r\033[?7l\033[2K⠙ 正在查找设备\033[?7h\r"
        message = "错误：没有名为 Moons-iPhone 的已连接设备；已连接的设备：\nother\n"
        tty_log, pipe_log = spinner + message, "正在查找设备\n" + message
        command = [sys.executable, "-c", emit, tty_log, pipe_log]
        for terminal in (False, True):
            with self.subTest(terminal=terminal):
                log = tty_log if terminal else pipe_log
                with patch.object(sys, "stderr") as stream:
                    stream.isatty.return_value = terminal
                    stream.buffer = io.BytesIO()
                    self.assertEqual(self.real_attempt(command), (1, log))
                    self.assertEqual(stream.buffer.getvalue(), log.encode())
                self.assertTrue(sideload.swipt_discovery_failed(log))

    def test_auto_team_and_multiple_installs(self):
        second = dict(APP, bundleIdentifier=f"{BASE}.{OTHER}")
        with self.assertRaisesRegex(RuntimeError, "--team"):
            sideload.resolve_target([APP, second], [], BASE, None, False)
        target = sideload.resolve_target([APP, second], [], BASE, TEAM, False)
        self.assertEqual(target, (BUNDLE, TEAM, ("1.0", "9")))
        with self.assertRaises(RuntimeError):
            sideload.resolve_target([APP], [], BASE, OTHER, True)

    def test_new_app_requires_explicit_action_and_confirmed_team(self):
        with self.assertRaises(RuntimeError):
            sideload.resolve_target([APP], [profile()], "org.other", None, False)
        with self.assertRaises(RuntimeError):
            sideload.resolve_target([APP], [], "org.other", None, True)
        self.assertEqual(
            sideload.resolve_target([APP], [profile()], "org.other", None, True),
            (f"org.other.{TEAM}", TEAM, None),
        )

    def test_explicit_first_install(self):
        existing = "io.nekohasekai.swipt." + TEAM
        self.driver.side_effect = [
            [DEVICE],
            [dict(APP, bundleIdentifier=existing)],
            [profile(existing)],
            None,
            [APP],
            [profile()],
        ]
        local = ipa(self.root / "new.ipa")
        self.assertEqual(self.cli("--install", str(local)), 0, self.err.getvalue())
        self.assertEqual(self.driver.call_args_list[3].args[-1], BUNDLE)

    def test_exact_unsuffixed_id_needs_profile(self):
        bare = dict(APP, bundleIdentifier=BASE)
        with self.assertRaises(RuntimeError):
            sideload.resolve_target([bare], [], BASE, TEAM, True)
        self.assertEqual(
            sideload.resolve_target([bare], [profile(BASE)], BASE, None, False), (BASE, TEAM, ("1.0", "9"))
        )

    def test_select_latest_exact_profile_and_skip_before_half(self):
        self.driver.side_effect = [[DEVICE], [APP], [profile(age=6), profile(), profile(age=5)]]
        self.assertEqual(self.cli(), 0)
        self.sign.assert_not_called()
        self.assertIsNone(sideload.current_profile([profile("*"), profile(team=OTHER)], BUNDLE, TEAM))

    def test_dry_run_never_signs_or_installs(self):
        self.driver.side_effect = [[DEVICE], [APP], [profile(age=8)]]
        with patch.object(sidestore, "versions", return_value=[LATEST]):
            self.assertEqual(self.cli("--swipt", "--source", "https://example.org", "--dry-run"), 0)
        self.fetch.assert_not_called()
        self.run_command.assert_not_called()
        self.sign.assert_not_called()
        self.assertEqual(self.driver.call_count, 3)

    def test_preview_separates_apps_and_uses_plain_text_in_logs(self):
        swipt_id = "io.nekohasekai.swipt." + TEAM
        apps = [dict(APP, bundleIdentifier=swipt_id), dict(APP, name="Reader")]
        self.driver.side_effect = [[DEVICE], apps, [profile(swipt_id), profile()]]
        self.assertEqual(self.cli("--swipt", "--dry-run"), 0)
        output = self.out.getvalue()
        self.assertNotIn("\033", output)
        device, swipt, reader = output.strip().split("\n\n")
        self.assertIn("Moons-iPhone", device)
        self.assertIn("预览", device)
        self.assertTrue(swipt.startswith("==> Swipt\n"))
        self.assertIn(swipt_id, swipt)
        self.assertIn("swipt sideload update -d Moons-iPhone", swipt)
        self.assertTrue(reader.startswith("==> Reader\n"))
        self.assertIn(BUNDLE, reader)
        self.assertIn("暂不需要续签", reader)
        self.assertNotIn("swipt", reader)

    def test_color_only_on_interactive_terminals(self):
        self.driver.return_value = []
        with patch.object(self.out, "isatty", return_value=True), patch.dict(os.environ, TERM="xterm"):
            os.environ.pop("NO_COLOR", None)
            self.cli()
            self.assertIn("\033[", self.out.getvalue())
            self.out.seek(0)
            self.out.truncate()
            os.environ["NO_COLOR"] = "1"
            self.cli()
            self.assertNotIn("\033[", self.out.getvalue())

    def test_force_refresh_only_target_and_report_verified_result(self):
        self.driver.side_effect = [[DEVICE], [APP], [profile()], None, [APP], [profile()]]
        ipa(sideload.cached_ipa(BASE, ("1.0", "9")))
        self.assertEqual(self.cli("--force"), 0, self.err.getvalue())
        self.run_command.assert_not_called()
        self.fetch.assert_not_called()
        self.sign.assert_called_once()
        self.assertEqual(
            [c.args[0] for c in self.driver.call_args_list],
            ["list", "apps", "profiles", "install", "apps", "profiles"],
        )
        self.assertEqual(self.driver.call_args_list[3].args[-1], BUNDLE)
        output = self.out.getvalue()
        self.assertIn("\n\n==> 强制续签", output)
        self.assertIn("安装验证通过", output)
        self.assertIn("签名到期", output)

    def test_install_new_build_and_cache_original(self):
        def fetch(url, dest=None):
            if dest is not None:
                self.assertEqual(url, LATEST["downloadURL"])
                ipa(dest, build="10")
                return b""
            return json.dumps(
                {
                    "apps": [
                        {"bundleIdentifier": "other.app"},
                        {"bundleIdentifier": BASE, "versions": [LATEST]},
                    ]
                }
            )

        self.fetch.side_effect = fetch
        self.driver.side_effect = [
            [DEVICE],
            [APP],
            [profile()],
            None,
            [dict(APP, bundleVersion="10")],
            [profile()],
        ]
        self.assertEqual(self.cli("--source", "https://example.org"), 0, self.err.getvalue())
        self.assertEqual(self.driver.call_args_list[3].args[-1], BUNDLE)
        self.assertEqual(self.sign.call_args.args[1:5], (BASE, BUNDLE, TEAM, DEVICE["udid"]))
        self.assertTrue(sideload.cached_ipa(BASE, ("1.0", "10")).is_file())

    def test_failed_source_still_renews(self):
        self.driver.side_effect = [[DEVICE], [APP], [profile(age=4)], None, [APP], [profile()]]
        self.fetch.side_effect = OSError("offline")
        ipa(sideload.cached_ipa(BASE, ("1.0", "9")))
        self.assertEqual(self.cli("--source", "https://example.org"), 0, self.err.getvalue())
        self.sign.assert_called_once()

    def test_broken_update_renews_from_history_when_cache_missing(self):
        current = dict(LATEST, buildVersion="9", downloadURL="https://example.org/current.ipa")

        def fetch(url, dest):
            if url == LATEST["downloadURL"]:
                raise OSError("unavailable")
            self.assertEqual(url, current["downloadURL"])
            ipa(dest)

        self.fetch.side_effect = fetch
        self.driver.side_effect = [[DEVICE], [APP], [profile(age=4)], None, [APP], [profile()]]
        with patch.object(sidestore, "versions", return_value=[LATEST, current]):
            self.assertEqual(self.cli("--source", "https://example.org"), 0, self.err.getvalue())
        self.assertTrue(sideload.cached_ipa(BASE, ("1.0", "9")).is_file())
        self.assertEqual(self.fetch.call_count, 2)
        self.sign.assert_called_once()

    def test_malformed_checksum_keeps_cached_renewal_available(self):
        self.fetch.side_effect = lambda url, dest: ipa(dest, build="10")
        ipa(sideload.cached_ipa(BASE, ("1.0", "9")))
        self.driver.side_effect = [[DEVICE], [APP], [profile(age=4)], None, [APP], [profile()]]
        with patch.object(sidestore, "versions", return_value=[dict(LATEST, sha256=123)]):
            self.assertEqual(self.cli("--source", "https://example.org"), 0, self.err.getvalue())
        self.assertIn("SHA-256", self.err.getvalue())
        self.assertIn("安装版本  1.0 (9)", self.out.getvalue())
        self.sign.assert_called_once()

    def test_select_compatible_build(self):
        newer = dict(LATEST, buildVersion="11", minOSVersion="28.0")
        older = dict(LATEST, minOSVersion="26.0", maxOSVersion="27.4")
        with patch.object(sideload, "ios_version", return_value="27.3.1") as os_version:
            entry = sidestore.update([newer, older], ("1.0", "9"), os_version)
            self.assertEqual(entry, older)
            os_version.assert_called_once()
        self.assertIsNone(sidestore.update([newer], ("1.0", "9"), lambda: "27.3.1"))

    def test_reject_unsafe_ipa_path(self):
        path = ipa(self.root / "unsafe.ipa")
        with zipfile.ZipFile(path, "a") as archive:
            archive.writestr("Payload/Reader.app/../../unrelated", "invalid")
        with zipfile.ZipFile(path) as archive, self.assertRaises(ValueError):
            folder, _ = sideload.metadata(archive)
            sideload.extract(archive, folder, self.root)

    def test_renewal_refuses_wrong_ipa(self):
        for bundle, build in [("other.app", "9"), (BASE, "8"), (BASE, "10")]:
            with self.subTest(bundle=bundle, build=build):
                self.driver.side_effect = [[DEVICE], [APP], []]
                local = ipa(self.root / "wrong.ipa", build, bundle)
                self.assertEqual(self.cli(str(local)), 1)
                self.sign.assert_not_called()

    def test_bad_manifest_and_download(self):
        self.assertTrue(sidestore.newer(LATEST, ("1.0", "9")))
        self.assertFalse(sidestore.newer(LATEST, ("1.0", "11")))
        self.assertFalse(sidestore.newer(LATEST, ("1.1", "1")))
        self.assertTrue(sidestore.newer(dict(LATEST, version="1.10"), ("1.9", "99")))
        self.fetch.return_value = json.dumps({"apps": [{"bundleIdentifier": BASE}] * 2})
        with self.assertRaises(ValueError):
            sidestore.versions("https://example.org", BASE)
        path = ipa(self.root / "wrong.ipa")
        with self.assertRaises(ValueError):
            sideload.check_ipa(path, BASE, ("1.0", "9"), LATEST)
        with self.assertRaises(ValueError):
            sidestore.download(dict(LATEST, size=1), path)
        with self.assertRaises(ValueError):
            sidestore.download(dict(LATEST, sha256="wrong"), path)
        with self.assertRaisesRegex(ValueError, "SHA-256 与源不符"):
            sidestore.download(dict(LATEST, sha256="0" * 64), path)
        sidestore.download(dict(LATEST, sha256=hashlib.sha256(path.read_bytes()).hexdigest().upper()), path)

    def test_install_result_checked(self):
        self.driver.side_effect = [[DEVICE], [APP], [], None, [APP], []]
        local = ipa(self.root / "local.ipa")
        self.assertEqual(self.cli(str(local)), 1)
        self.assertIn("未找到新描述文件", self.err.getvalue())
        self.assertNotIn("安装验证通过", self.out.getvalue())

    def test_disconnect_after_install_retries_only_readback(self):
        def response(result):
            return subprocess.CompletedProcess([], 0, json.dumps({"result": result}).encode(), b"")

        missing = subprocess.CompletedProcess([], 1, b'{"error":{"code":"device_not_listed"}}', b"")
        self.run_command.side_effect = [
            response(DEVICE),
            response([APP]),
            response([profile()]),
            response(None),
            missing,
            response([APP]),
            response([profile()]),
        ]
        self.driver.side_effect = self.real_driver
        ipa(sideload.cached_ipa(BASE, ("1.0", "9")))
        with patch("shutil.which", return_value="/fake/swipt"), patch("time.sleep"):
            self.assertEqual(self.cli("--force"), 0, self.err.getvalue())
        self.assertEqual(
            [c.args[0][2] for c in self.run_command.call_args_list],
            ["list", "apps", "profiles", "install", "apps", "apps", "profiles"],
        )
        self.assertIn("重试", self.out.getvalue())
        self.assertIn("安装验证通过", self.out.getvalue())

    def test_disconnect_does_not_repeat_install_or_retry_forever(self):
        self.run_command.return_value = subprocess.CompletedProcess(
            [], 1, b'{"error":{"code":"device_not_listed"}}', b""
        )
        with patch("shutil.which", return_value="/fake/swipt"), patch("time.sleep"):
            for action, count in [("install", 1), ("profiles", 3)]:
                self.run_command.reset_mock()
                with self.assertRaises(RuntimeError):
                    self.real_driver(action, "-d", DEVICE["udid"])
                self.assertEqual(self.run_command.call_count, count)

    def test_nested_code_signed_before_app(self):
        app = self.root / "Test.app"
        ext = app / "PlugIns/Widget.appex"
        framework = ext / "Frameworks/Test.framework"
        framework.mkdir(parents=True)
        for bundle, name in [(app, BASE), (ext, BASE + ".widget")]:
            (bundle / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": name}))
        mobile = self.root / "profile"
        mobile.write_bytes(b"profile")
        with (
            patch.object(sideload, "provision", return_value=(mobile, {}, "rights", "id")),
            patch.object(sideload, "signing_rights", return_value={}),
            patch.object(sideload, "run") as run,
        ):
            self.real_sign(app, BASE, BUNDLE, TEAM, "phone", self.root)
        self.assertEqual([cmd.args[-1] for cmd in run.call_args_list], [framework, ext, app, app])
        self.assertEqual(
            plistlib.loads((ext / "Info.plist").read_bytes())["CFBundleIdentifier"], BUNDLE + ".widget"
        )

    def test_stale_xcode_profile_restored_on_error(self):
        cache = self.root / "profiles"
        cache.mkdir()
        cached = cache / "uuid.mobileprovision"
        cached.write_bytes(b"original")
        temp = self.root / "work"
        now = datetime.now(UTC)
        stale = plistlib.dumps(
            {
                "UUID": "uuid",
                "TeamIdentifier": [TEAM],
                "ProvisionedDevices": ["phone"],
                "CreationDate": now - timedelta(days=6),
                "ExpirationDate": now + timedelta(days=1),
            },
            aware_datetime=True,
        )

        def build(command, *args, **kwargs):
            if command == "security":
                return stale
            stub = temp / "Products/Provision.app"
            if stub.exists():
                self.assertFalse(cached.exists())
                raise RuntimeError("renewal error")
            stub.mkdir(parents=True)
            (stub / "embedded.mobileprovision").write_bytes(b"original")

        with (
            patch.object(sideload, "PROFILES", cache),
            patch.object(sideload, "run", side_effect=build),
            self.assertRaisesRegex(RuntimeError, "renewal error"),
        ):
            sideload.provision(temp, BUNDLE, TEAM, "phone", {})
        self.assertEqual(cached.read_bytes(), b"original")


if __name__ == "__main__":
    unittest.main()
