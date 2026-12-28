#!/usr/bin/env python3
"""Unit and offline end-to-end tests for scripts/owe-download.py."""

import contextlib
import importlib.util
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "owe-download.py"
SPEC = importlib.util.spec_from_file_location("owe_download", SCRIPT)
owe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(owe)

FAKE_STEAMCMD = '''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path

args = sys.argv[1:]
with Path(os.environ["FAKE_LOG"]).open("a") as fh:
    fh.write(json.dumps({
        "argv": args, "stdin": sys.stdin.read(),
        "home": os.environ.get("HOME"),
        "xdg_cache": os.environ.get("XDG_CACHE_HOME"),
        "xdg_data": os.environ.get("XDG_DATA_HOME"),
        "has_password_env": "STEAMCMD_PASSWORD" in os.environ,
        "has_guard_env": "STEAMCMD_GUARD_CODE" in os.environ,
    }) + "\\n")
force = args[args.index("+force_install_dir") + 1]
ids = []
i = 0
while i < len(args):
    if args[i] == "+workshop_download_item":
        ids.append(args[i + 2])
        i += 3
    else:
        i += 1
if os.environ.get("FAKE_ECHO_SECRET"):
    print(os.environ["FAKE_ECHO_SECRET"], flush=True)
if os.environ.get("FAKE_FAIL"):
    print("No subscription", flush=True)
    sys.exit(1)
missing = set(filter(None, os.environ.get("FAKE_MISSING", "").split(",")))
for item_id in ids:
    if item_id in missing:
        continue
    item = Path(force) / "steamapps/workshop/content/431960" / item_id
    item.mkdir(parents=True, exist_ok=True)
    (item / "project.json").write_text(os.environ.get("FAKE_CONTENT", "{}"), encoding="utf-8")
'''


def clean_env(**extra):
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": "/nonexistent-home",
        "XDG_DATA_HOME": "",
        "XDG_CACHE_HOME": "",
        "OWE_DOWNLOAD_DIR": "",
        "STEAMCMD_USER": "",
        "STEAMCMD_PASSWORD": "",
        "STEAMCMD_GUARD_CODE": "",
    }
    env.update(extra)
    return env


def make_fake_steamcmd(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    script = directory / "fake-steamcmd.sh"
    script.write_text(FAKE_STEAMCMD, encoding="utf-8")
    script.chmod(0o755)
    return script


def make_archive(path: Path, members: dict[str, bytes | tuple[bytes, int]]) -> Path:
    with tarfile.open(path, "w:gz") as tf:
        for name, payload in members.items():
            if isinstance(payload, tuple):
                data, mode = payload
            else:
                data, mode = payload, 0o644
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = mode
            tf.addfile(info, io.BytesIO(data))
    return path


class ParseItemIdTests(unittest.TestCase):
    def test_accepts_numeric_ids_and_workshop_urls(self):
        cases = [
            ("824911868", "824911868"),
            ("1", "1"),
            ("https://steamcommunity.com/sharedfiles/filedetails/?id=824911868", "824911868"),
            ("https://www.steamcommunity.com/sharedfiles/filedetails/?id=3004222851&t=0", "3004222851"),
            ("https://steamcommunity.com/sharedfiles/filedetails/?l=english&id=42", "42"),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(owe.parse_item_id(text), expected)

    def test_rejects_invalid_ids_and_urls(self):
        invalid = [
            "",
            "0",
            "0123",
            "-1",
            " 123",
            "123 ",
            "1" * 21,
            "123abc",
            "https://example.com/sharedfiles/filedetails/?id=123",
            "https://steamcommunity.com/sharedfiles/filedetails/?id=0",
            "https://steamcommunity.com/sharedfiles/filedetails/?id=1" + "0" * 20,
            "https://steamcommunity.com/sharedfiles/filedetails_evil/?id=123",
            "https://steamcommunity.com/workshop/filedetails/?id=123",
        ]
        for text in invalid:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    owe.parse_item_id(text)


class ParseAcfTests(unittest.TestCase):
    SAMPLE = '''"AppWorkshop"
{
    "appid"        "431960"
    "WorkshopItemsInstalled"
    {
        "824911868"
        {
            "size" "12345"
        }
    }
    // Only entries with a real subscribedby are subscriptions
    "workshopitemdetails"
    {
        "824911868"
        {
            "manifest" "111"
            "SUBSCRIBEDBY" "76561198000000001"
            "title" "A \\"quoted\\" wallpaper"
        }
        "3004222851"
        {
            "subscribedby" "0"
        }
        "5"
        {
            "subscribedby" ""
        }
        "9"
        {
            "subscribedby" "76561198000000002"
        }
    }
}
'''

    def test_reads_subscriptions_with_lua_semantics(self):
        self.assertEqual(owe.parse_acf(self.SAMPLE), ["9", "824911868"])

    def test_empty_details_is_empty_not_none(self):
        self.assertEqual(owe.parse_acf('"AppWorkshop" { "WorkshopItemDetails" { } }'), [])

    def test_rejects_malformed_or_truncated_acf(self):
        malformed = [
            '"AppWorkshop" { "WorkshopItemDetails" { "1" { "subscribedby" "765" }',
            '"AppWorkshop" { "WorkshopItemDetails" { "1" { "subscribedby" "765" } } } }',
            '"AppWorkshop" { "WorkshopItemDetails" { "1" { "title" "unterminated } } }',
            '"AppWorkshop" { "WorkshopItemDetails" { "1" { "subscribedby" ',
            '"AppWorkshop" { "WorkshopItemDetails" { "1" { "subscribedby" } "2" { "subscribedby" "765" } } }',
            '"SomethingElse" { "foo" "bar" }',
        ]
        for text in malformed:
            with self.subTest(text=text):
                self.assertIsNone(owe.parse_acf(text))

    def test_unquoted_tokens_and_comments(self):
        text = 'AppWorkshop { WorkshopItemDetails { 824911868 { subscribedby 76561198 // trailing\n } } }'
        self.assertEqual(owe.parse_acf(text), ["824911868"])


class DirectoryTests(unittest.TestCase):
    @staticmethod
    def args(**kwargs):
        return Namespace(**{"dir": None, "flatpak": False, **kwargs})

    def test_download_dir_priority(self):
        with mock.patch.dict(os.environ, clean_env(), clear=True):
            self.assertEqual(
                owe.resolve_download_dir(self.args()),
                Path("/nonexistent-home/.local/share/owe-wallpapers"),
            )
        with mock.patch.dict(os.environ, clean_env(HOME="/home/u"), clear=True):
            self.assertEqual(
                owe.resolve_download_dir(self.args()),
                Path("/home/u/.local/share/owe-wallpapers"),
            )
        with mock.patch.dict(os.environ, clean_env(XDG_DATA_HOME="/xdg/data"), clear=True):
            self.assertEqual(
                owe.resolve_download_dir(self.args()),
                Path("/xdg/data/owe-wallpapers"),
            )
        with mock.patch.dict(
            os.environ, clean_env(XDG_DATA_HOME="/xdg/data", OWE_DOWNLOAD_DIR="/env/dir"), clear=True
        ):
            self.assertEqual(owe.resolve_download_dir(self.args()), Path("/env/dir"))
        with mock.patch.dict(
            os.environ, clean_env(OWE_DOWNLOAD_DIR="/env/dir", XDG_DATA_HOME="/xdg/data"), clear=True
        ):
            self.assertEqual(owe.resolve_download_dir(self.args(dir="/cli/dir")), Path("/cli/dir"))

    def test_flatpak_download_dir(self):
        sandbox = Path("/home/u/.var/app/org.waywallen.waywallen")
        with mock.patch.dict(
            os.environ,
            clean_env(
                HOME="/home/u",
                OWE_DOWNLOAD_DIR="/env/dir",
                XDG_DATA_HOME="/xdg/data",
                XDG_CACHE_HOME="/xdg/cache",
            ),
            clear=True,
        ):
            args = self.args(flatpak=True)
            self.assertEqual(owe.resolve_download_dir(args), sandbox / "data/owe-wallpapers")
            self.assertEqual(owe.resolve_cache_dir(args), sandbox / "cache/owe-download")
            self.assertEqual(owe.steam_home(args), sandbox)
            self.assertEqual(owe.resolve_download_dir(self.args(dir="/cli/dir", flatpak=True)), Path("/cli/dir"))

    def test_cache_dir_priority(self):
        with mock.patch.dict(os.environ, clean_env(HOME="/home/u"), clear=True):
            self.assertEqual(owe.resolve_cache_dir(), Path("/home/u/.cache/owe-download"))
        with mock.patch.dict(os.environ, clean_env(XDG_CACHE_HOME="/xdg/cache"), clear=True):
            self.assertEqual(owe.resolve_cache_dir(), Path("/xdg/cache/owe-download"))


class CommandTests(unittest.TestCase):
    def test_anonymous_command(self):
        cmd = owe.build_command(Path("/opt/steamcmd.sh"), Path("/tmp/staging"), True, "", ["111", "222"])
        self.assertEqual(
            cmd,
            [
                "/opt/steamcmd.sh",
                "+force_install_dir",
                "/tmp/staging",
                "+login",
                "anonymous",
                "+workshop_download_item",
                "431960",
                "111",
                "+workshop_download_item",
                "431960",
                "222",
                "+quit",
            ],
        )

    def test_user_command_never_contains_credentials(self):
        cmd = owe.build_command(Path("/opt/steamcmd.sh"), Path("/tmp/staging"), False, "alice", ["111"])
        self.assertIn("alice", cmd)
        joined = " ".join(cmd)
        self.assertNotIn("secret-password", joined)
        self.assertNotIn("ABCDEF", joined)
        self.assertEqual(owe.redact("echo secret-password ABCDEF", ["secret-password", "ABCDEF"]), "echo *** ***")


class DiagnosticsTests(unittest.TestCase):
    def test_32bit_glibc_missing_from_steamcmd_sh(self):
        logs = [
            "/home/u/.cache/owe-download/steamcmd/steamcmd.sh: line 37: "
            "/home/u/.cache/owe-download/steamcmd/linux32/steamcmd: "
            "cannot execute: required file not found"
        ]
        hints = owe.diagnostics(logs, 127)
        self.assertTrue(any("glibc-32bit" in hint and "glibc.i686" in hint and "libc6:i386" in hint for hint in hints))

    def test_mobile_authenticator_confirmation_timeout(self):
        logs = [
            "This account is protected by a Steam Guard mobile authenticator.",
            "Please confirm the login in the Steam Mobile app on your phone.",
            "Waiting for confirmation...",
            "Wait for confirmation timed out.Timed out waiting for confirmation.",
            "ERROR (Timeout)",
        ]
        hints = owe.diagnostics(logs, 5)
        self.assertTrue(any("Steam Mobile app" in hint for hint in hints))
        self.assertFalse(any("STEAMCMD_PASSWORD" in hint for hint in hints))

    def test_zero_exit_missing_item_includes_log_tail(self):
        hints = owe.diagnostics(["some steamcmd output"], 0)
        self.assertTrue(any("some steamcmd output" in hint for hint in hints))


class ExtractArchiveTests(unittest.TestCase):
    def test_valid_archive_preserves_and_fixes_permissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = make_archive(
                root / "steamcmd.tar.gz",
                {
                    "steamcmd.sh": (b"#!/bin/sh\necho ok\n", 0o644),
                    "linux32/steamcmd": (b"binary", 0o644),
                    "linux32/lib.so": (b"lib", 0o644),
                },
            )
            target = root / "cache" / "steamcmd"
            owe.extract_archive(archive, target)
            self.assertEqual((target / "steamcmd.sh").read_bytes(), b"#!/bin/sh\necho ok\n")
            self.assertTrue(os.access(target / "steamcmd.sh", os.X_OK))
            self.assertTrue(os.access(target / "linux32/steamcmd", os.X_OK))
            self.assertEqual((target / "linux32/lib.so").stat().st_mode & 0o777, 0o644)

    def test_replaces_existing_stale_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = make_archive(root / "steamcmd.tar.gz", {"steamcmd.sh": b"#!/bin/sh\n"})
            target = root / "cache" / "steamcmd"
            target.mkdir(parents=True)
            (target / "stale.txt").write_text("old", encoding="utf-8")
            owe.extract_archive(archive, target)
            self.assertFalse((target / "stale.txt").exists())
            self.assertTrue((target / "steamcmd.sh").is_file())

    def test_rejects_unsafe_members(self):
        cases = [
            {"../escape": b"x", "steamcmd.sh": b"#!"},
            {"/absolute": b"x", "steamcmd.sh": b"#!"},
            {"steamcmd.sh": b"#!", "sub/../../escape": b"x"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for index, members in enumerate(cases):
                archive = make_archive(root / f"bad{index}.tar.gz", members)
                with self.assertRaises(ValueError):
                    owe.extract_archive(archive, root / f"target{index}")
                self.assertFalse((root / f"target{index}").exists())
                self.assertEqual(list(root.glob(".steamcmd-*")), [])

            with tarfile.open(root / "link.tar.gz", "w:gz") as tf:
                info = tarfile.TarInfo("steamcmd.sh")
                info.type = tarfile.SYMTYPE
                info.linkname = "/etc/passwd"
                tf.addfile(info)
            with self.assertRaises(ValueError):
                owe.extract_archive(root / "link.tar.gz", root / "link-target")

            with self.assertRaises(ValueError):
                owe.extract_archive(root / "archive.zip", root / "zip-target")


class EndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.directory = self.root / "wallpapers"
        self.cache = self.root / "cache"
        self.fake = make_fake_steamcmd(self.root / "bin")
        self.log = self.root / "steamcmd.log"
        self.env = clean_env(
            XDG_CACHE_HOME=str(self.cache),
            FAKE_LOG=str(self.log),
        )

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, argv, env=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env or self.env, clear=True), contextlib.redirect_stdout(
            out
        ), contextlib.redirect_stderr(err):
            code = owe.main(argv)
        return code, out.getvalue(), err.getvalue()

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def base_args(self, *extra):
        return ["--steamcmd", str(self.fake), "--dir", str(self.directory), "--anonymous", *extra]

    def test_download_then_skip_existing(self):
        code, out, err = self.run_cli(self.base_args("824911868", "3004222851"))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((self.directory / "824911868/project.json").read_text(), "{}")
        self.assertEqual((self.directory / "3004222851/project.json").read_text(), "{}")
        self.assertIn("[1/2] 824911868: downloaded ->", out)
        self.assertIn("Done: 2 downloaded, 0 skipped, 0 failed", out)
        self.assertEqual(len(self.calls()), 1)
        self.assertIn("824911868", self.calls()[0]["argv"])

        code, out, err = self.run_cli(self.base_args("824911868", "3004222851"))
        self.assertEqual((code, err), (0, ""))
        self.assertIn("already present", out)
        self.assertIn("Done: 0 downloaded, 2 skipped, 0 failed", out)
        self.assertEqual(len(self.calls()), 1)

    def test_force_redownloads_existing(self):
        self.run_cli(self.base_args("111"))
        (self.directory / "111/project.json").write_text("old", encoding="utf-8")
        code, out, err = self.run_cli(self.base_args("--force", "111"))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((self.directory / "111/project.json").read_text(), "{}")
        self.assertEqual(len(self.calls()), 2)

    def test_missing_item_fails_with_report(self):
        env = {**self.env, "FAKE_MISSING": "222"}
        code, out, err = self.run_cli(self.base_args("111", "222"), env)
        self.assertEqual(code, 1)
        self.assertIn("[1/2] 111: downloaded ->", out)
        self.assertIn("[2/2] 222: failed", err)
        self.assertIn("Done: 1 downloaded, 0 skipped, 1 failed", out)

    def test_steamcmd_error_emits_diagnostic(self):
        env = {**self.env, "FAKE_FAIL": "1"}
        code, out, err = self.run_cli(self.base_args("111"), env)
        self.assertEqual(code, 1)
        self.assertIn("No subscription", out + err)
        self.assertIn("hint:", err)
        self.assertIn("Wallpaper Engine", err)

    def test_dry_run_never_executes_steamcmd(self):
        code, out, err = self.run_cli(self.base_args("--dry-run", "111"))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.directory.exists())
        self.assertIn("steamcmd command:", out)
        self.assertIn("+force_install_dir", out)
        self.assertIn("111", out)

    def test_sync_unions_acf_and_positional_ids(self):
        acf = self.root / "appworkshop_431960.acf"
        acf.write_text(
            '"AppWorkshop" { "WorkshopItemDetails" { '
            '"111" { "subscribedby" "76561198000000001" } '
            '"222" { "subscribedby" "0" } } }',
            encoding="utf-8",
        )
        code, out, err = self.run_cli(self.base_args("--sync", "--acf", str(acf), "333"))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(list(owe.list_downloads(self.directory)), ["111", "333"])
        self.assertIn("Done: 2 downloaded, 0 skipped, 0 failed", out)

    def test_credentials_via_stdin_and_redacted_output(self):
        env = {
            **self.env,
            "STEAMCMD_USER": "alice",
            "STEAMCMD_PASSWORD": "secret-password-123",
            "STEAMCMD_GUARD_CODE": "ABCDEF",
            "FAKE_ECHO_SECRET": "secret-password-123 ABCDEF",
        }
        argv = ["--steamcmd", str(self.fake), "--dir", str(self.directory), "111"]
        code, out, err = self.run_cli(argv, env)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("*** ***", out)
        self.assertNotIn("secret-password-123", out + err)
        self.assertNotIn("ABCDEF", out + err)
        call = self.calls()[0]
        self.assertIn("alice", call["argv"])
        self.assertEqual(call["stdin"], "secret-password-123\nABCDEF\n")
        self.assertNotIn("secret-password-123", " ".join(call["argv"]))
        self.assertFalse(call["has_password_env"])
        self.assertFalse(call["has_guard_env"])

    def test_list_and_usage_errors(self):
        code, out, err = self.run_cli(["--dir", str(self.directory), "--list"])
        self.assertEqual((code, out, err), (0, "", ""))

        self.run_cli(self.base_args("111", "222"))
        code, out, err = self.run_cli(["--dir", str(self.directory), "--list"])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines(), ["111", "222"])

        for argv in [
            self.base_args("not-an-id"),
            ["--dir", str(self.directory), "111"],
            self.base_args("--sync", "--acf", str(self.root / "missing.acf")),
        ]:
            code, _, err = self.run_cli(argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("error:", err)

    def test_invalid_acf_is_not_treated_as_empty(self):
        acf = self.root / "broken.acf"
        acf.write_text('"AppWorkshop" { "WorkshopItemDetails" { "111" {', encoding="utf-8")
        code, _, err = self.run_cli(self.base_args("--sync", "--acf", str(acf)))
        self.assertEqual(code, 2)
        self.assertIn("ACF 解析失败", err)

    def test_flatpak_downloads_into_app_data_dir(self):
        home = self.root / "home"
        sandbox = home / ".var/app/org.waywallen.waywallen"
        env = {**self.env, "HOME": str(home)}
        argv = ["--steamcmd", str(self.fake), "--flatpak", "--anonymous", "111"]
        code, out, err = self.run_cli(argv, env)
        self.assertEqual((code, err), (0, ""))
        target = sandbox / "data/owe-wallpapers/111/project.json"
        self.assertTrue(target.is_file())
        self.assertIn(str(target.parent), out)
        self.assertTrue((sandbox / "cache/owe-download/.lock").is_file())
        call = self.calls()[0]
        self.assertEqual(call["home"], str(sandbox))
        self.assertEqual(call["xdg_cache"], str(sandbox / "cache"))
        self.assertEqual(call["xdg_data"], str(sandbox / "data"))
        self.assertIn(str(sandbox / "cache/owe-download/staging"), call["argv"])

        code, out, err = self.run_cli(["--flatpak", "--list"], env)
        self.assertEqual((code, out, err), (0, "111\n", ""))

    def test_flatpak_and_dir_are_mutually_exclusive(self):
        with mock.patch("sys.argv", ["owe-download.py", "--flatpak", "--dir", "/tmp/x", "111"]), contextlib.redirect_stderr(
            io.StringIO()
        ), self.assertRaises(SystemExit) as caught:
            owe.build_parser().parse_args()
        self.assertEqual(caught.exception.code, 2)


def write_steam_config(home: Path, accounts: list[str]) -> None:
    path = home / "Steam/config/config.vdf"
    path.parent.mkdir(parents=True, exist_ok=True)
    entries = "\n".join(f'"{name}" {{ "SteamID" "76561198000000001" }}' for name in accounts)
    path.write_text(
        '"InstallConfigStore" { "Software" { "Valve" { "Steam" { "Accounts" {\n'
        + entries
        + "\n} } } } }",
        encoding="utf-8",
    )


class CachedUserTests(unittest.TestCase):
    def test_reads_cached_accounts(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            write_steam_config(home, ["alice", "bob"])
            with mock.patch.object(Path, "home", return_value=home):
                self.assertEqual(owe.cached_usernames(), ["alice", "bob"])

    def test_missing_or_broken_config_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with mock.patch.object(Path, "home", return_value=home):
                self.assertEqual(owe.cached_usernames(), [])
            (home / "Steam/config").mkdir(parents=True)
            (home / "Steam/config/config.vdf").write_text('"InstallConfigStore" {', encoding="utf-8")
            with mock.patch.object(Path, "home", return_value=home):
                self.assertEqual(owe.cached_usernames(), [])

    def test_auto_selects_single_cached_user_and_downloads(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            write_steam_config(home, ["alice"])
            log = home / "steamcmd.log"
            fake = make_fake_steamcmd(home / "bin")
            env = clean_env(HOME=str(home), FAKE_LOG=str(log))
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(
                out
            ), contextlib.redirect_stderr(err):
                code = owe.main(["--steamcmd", str(fake), "--dir", str(home / "dl"), "111"])
            self.assertEqual((code, err.getvalue()), (0, ""))
            call = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(call["argv"][call["argv"].index("+login") + 1], "alice")
            self.assertTrue((home / "dl/111/project.json").is_file())

    def test_cached_user_does_not_prompt_for_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            write_steam_config(home, ["alice"])
            log = home / "steamcmd.log"
            fake = make_fake_steamcmd(home / "bin")
            env = clean_env(HOME=str(home), FAKE_LOG=str(log))
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, env, clear=True), mock.patch(
                "sys.stdin.isatty", return_value=True
            ), mock.patch.object(owe, "prompt_password", side_effect=AssertionError), mock.patch.object(
                owe, "prompt_guard_code", side_effect=AssertionError
            ), contextlib.redirect_stdout(
                out
            ), contextlib.redirect_stderr(err):
                code = owe.main(["--steamcmd", str(fake), "--dir", str(home / "dl"), "111"])
            self.assertEqual((code, err.getvalue()), (0, ""))
            self.assertEqual(json.loads(log.read_text(encoding="utf-8").splitlines()[0])["stdin"], "")

    def test_uncached_user_prompts_on_tty(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = clean_env(HOME=str(tmp))
            with mock.patch.dict(os.environ, env, clear=True), mock.patch(
                "sys.stdin.isatty", return_value=True
            ), mock.patch.object(owe, "prompt_password", return_value="pw"), mock.patch.object(
                owe, "prompt_guard_code", return_value="GD123"
            ):
                self.assertEqual(owe.credential_payload(False, "alice"), "pw\nGD123\n")

    def test_uncached_user_without_tty_requires_env_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = clean_env(HOME=str(tmp))
            with mock.patch.dict(os.environ, env, clear=True), mock.patch(
                "sys.stdin.isatty", return_value=False
            ):
                with self.assertRaises(owe.UsageError) as caught:
                    owe.credential_payload(False, "alice")
            self.assertIn("STEAMCMD_PASSWORD", str(caught.exception))

    def test_multiple_cached_users_require_explicit_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            write_steam_config(home, ["alice", "bob"])
            env = clean_env(HOME=str(home))
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(
                out
            ), contextlib.redirect_stderr(err):
                code = owe.main(["--dir", str(home / "dl"), "111"])
            self.assertEqual(code, 2)
            self.assertIn("alice", err.getvalue())
            self.assertIn("bob", err.getvalue())

    def test_flatpak_reads_cached_accounts_from_sandbox(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            write_steam_config(home / ".var/app/org.waywallen.waywallen", ["alice"])
            env = clean_env(HOME=str(home))
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(owe.cached_usernames(Namespace(dir=None, flatpak=True)), ["alice"])
                self.assertEqual(owe.cached_usernames(Namespace(dir=None, flatpak=False)), [])


if __name__ == "__main__":
    unittest.main()
