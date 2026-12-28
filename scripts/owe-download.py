#!/usr/bin/env python3
"""Download Wallpaper Engine Workshop items without the Steam desktop client.

Requires Python 3.10+.

Uses Valve's steamcmd to fetch items into a staging directory, then moves each
completed item into a flat, configurable directory discovered by Waywallen.
Credentials are passed to steamcmd over stdin only, never in argv or logs.
"""

import argparse
import errno
import fcntl
import getpass
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import deque
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, urlparse

WE_APPID = "431960"
ITEM_ID_RE = re.compile(r"^[1-9][0-9]{0,19}$")
ACF_REL = Path("steamapps/workshop/appworkshop_431960.acf")
REPO_ROOT = Path(__file__).resolve().parent.parent
LOG_TAIL = 200
MAX_ARCHIVE_MEMBERS = 128
MAX_ARCHIVE_MEMBER_SIZE = 128 * 1024 * 1024
MAX_ARCHIVE_TOTAL_SIZE = 256 * 1024 * 1024
ESCAPES = {"n": "\n", "t": "\t", "r": "\r"}
STEAMCMD_ENTRIES = ("steamcmd.sh", "linux32/steamcmd")
FLATPAK_APP_ID = "org.waywallen.waywallen"
GLIBC_HINT = (
    "linux32/steamcmd 需要 32 位 glibc"
    "（openSUSE: glibc-32bit；Fedora: glibc.i686；Debian/Ubuntu: libc6:i386）。"
)


class UsageError(Exception):
    """Invalid arguments or environment; caller exits with status 2."""


def parse_item_id(text: str) -> str:
    """Return the numeric publishedfileid from a bare id or Workshop URL."""
    if ITEM_ID_RE.fullmatch(text):
        return text
    try:
        parsed = urlparse(text)
    except ValueError as exc:
        raise ValueError(f"无效的壁纸 ID 或链接：{text!r}") from exc
    host = (parsed.hostname or "").lower()
    if host in ("steamcommunity.com", "www.steamcommunity.com") and (
        parsed.path == "/sharedfiles/filedetails"
        or parsed.path.startswith("/sharedfiles/filedetails/")
    ):
        ids = parse_qs(parsed.query).get("id")
        if ids and ITEM_ID_RE.fullmatch(ids[0]):
            return ids[0]
    raise ValueError(f"无效的壁纸 ID 或链接：{text!r}")


def read_quoted(text: str, start: int) -> tuple[str, int] | None:
    """Read one quoted KeyValues token, returning (value, position after quote)."""
    index = start + 1
    chunks = []
    while True:
        stop = min((p for p in (text.find('"', index), text.find("\\", index)) if p != -1), default=-1)
        if stop == -1:
            return None
        chunks.append(text[index:stop])
        if text[stop] == '"':
            return "".join(chunks), stop + 1
        if stop + 1 >= len(text):
            return None
        escaped = text[stop + 1]
        chunks.append(ESCAPES.get(escaped, escaped))
        index = stop + 2


def parse_keyvalues(text: str) -> dict | None:
    """Minimal Valve KeyValues reader; returns None for malformed/truncated input."""
    root: dict = {}
    stack = [root]
    pending = None
    pos = 0
    size = len(text)
    while True:
        while pos < size and text[pos].isspace():
            pos += 1
        if pos >= size:
            break
        char = text[pos]
        token = None
        if char == "{":
            node = {}
            if pending is not None:
                stack[-1][pending] = node
                pending = None
            stack.append(node)
            pos += 1
        elif char == "}":
            if len(stack) == 1 or pending is not None:
                return None
            stack.pop()
            pos += 1
        elif text.startswith("//", pos):
            eol = text.find("\n", pos)
            if eol == -1:
                break
            pos = eol + 1
        elif char == '"':
            quoted = read_quoted(text, pos)
            if quoted is None:
                return None
            token, pos = quoted
        else:
            stop = pos
            while stop < size and not text[stop].isspace() and text[stop] not in '"{}':
                stop += 1
            token = text[pos:stop]
            pos = stop
        if token is not None:
            if pending is None:
                pending = token
            else:
                stack[-1][pending] = token
                pending = None
    if len(stack) != 1 or pending is not None:
        return None
    return root


def field(node, name: str):
    """Case-insensitive KeyValues field lookup."""
    if not isinstance(node, dict):
        return None
    direct = node.get(name)
    if direct is not None:
        return direct
    lowered = name.lower()
    for key, value in node.items():
        if isinstance(key, str) and key.lower() == lowered:
            return value
    return None


def parse_acf(text: str) -> list[str] | None:
    """Return sorted subscribed Workshop IDs, or None if the ACF is unreadable."""
    parsed = parse_keyvalues(text)
    if parsed is None:
        return None
    details = field(field(parsed, "AppWorkshop"), "WorkshopItemDetails")
    if not isinstance(details, dict):
        return None
    ids = set()
    for item_id, entry in details.items():
        if not isinstance(entry, dict):
            continue
        by = field(entry, "subscribedby")
        if by and by not in ("", "0") and isinstance(item_id, str) and ITEM_ID_RE.fullmatch(item_id):
            ids.add(item_id)
    return sorted(ids, key=int)


def flatpak_home() -> Path:
    return Path.home() / ".var/app" / FLATPAK_APP_ID


def resolve_download_dir(args) -> Path:
    if args.dir:
        return Path(args.dir).expanduser()
    if args.flatpak:
        return flatpak_home() / "data/owe-wallpapers"
    env_dir = os.environ.get("OWE_DOWNLOAD_DIR") or ""
    if env_dir:
        return Path(env_dir).expanduser()
    xdg_data = os.environ.get("XDG_DATA_HOME") or ""
    if xdg_data:
        base = Path(xdg_data).expanduser()
    else:
        home = os.environ.get("HOME") or ""
        if not home:
            raise UsageError("无法确定下载目录：请设置 --dir、--flatpak、OWE_DOWNLOAD_DIR 或 HOME")
        base = Path(home) / ".local/share"
    return base / "owe-wallpapers"


def resolve_cache_dir(args=None) -> Path:
    if getattr(args, "flatpak", False):
        base = flatpak_home() / "cache"
    else:
        xdg_cache = os.environ.get("XDG_CACHE_HOME") or ""
        if xdg_cache:
            base = Path(xdg_cache).expanduser()
        else:
            home = os.environ.get("HOME") or ""
            if not home:
                raise UsageError("无法确定缓存目录：请设置 XDG_CACHE_HOME 或 HOME")
            base = Path(home) / ".cache"
    return base / "owe-download"


def find_acf_file(args) -> Path:
    if args.acf:
        path = Path(args.acf).expanduser()
        if not path.is_file():
            raise UsageError(f"找不到 ACF 文件：{path}")
        return path
    home = Path.home()
    roots = [Path(root).expanduser() for root in args.steam_root] if args.steam_root else [
        home / ".steam/steam",
        home / ".local/share/Steam",
        home / ".var/app/com.valvesoftware.Steam/data/Steam",
    ]
    for root in roots:
        candidate = root / ACF_REL
        if candidate.is_file():
            return candidate
    raise UsageError(
        "找不到 appworkshop_431960.acf；请用 --acf 或 --steam-root 指定，或直接使用 ID/URL 下载"
    )


def subscription_ids(path: Path) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise UsageError(f"无法读取 ACF {path}：{exc}") from exc
    ids = parse_acf(text)
    if ids is None:
        raise UsageError(f"ACF 解析失败（可能损坏或被截断）：{path}")
    return ids


def steamcmd_in_dir(directory: Path) -> Path | None:
    for name in ("steamcmd.sh", "steamcmd"):
        candidate = directory / name
        if candidate.is_file():
            return candidate
    return None


def extract_archive(archive: Path, target: Path) -> None:
    """Safely extract a steamcmd tar.gz into target via a temporary directory."""
    name = archive.name.lower()
    if not (name.endswith(".tar.gz") or name.endswith(".tgz")):
        raise ValueError(f"仅支持 .tar.gz / .tgz 压缩包：{archive}")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".steamcmd-", dir=target.parent))
    try:
        count = 0
        total = 0
        root_resolved = tmp.resolve()
        with tarfile.open(archive, mode="r:gz") as tf:
            for member in tf:
                count += 1
                if count > MAX_ARCHIVE_MEMBERS:
                    raise ValueError(f"压缩包成员过多（上限 {MAX_ARCHIVE_MEMBERS}）")
                raw = member.name
                if not raw or raw.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", raw):
                    raise ValueError(f"压缩包包含绝对路径：{raw!r}")
                parts = PurePosixPath(raw).parts
                if ".." in parts:
                    raise ValueError(f"压缩包包含越界路径：{raw!r}")
                if member.issym() or member.islnk() or not (member.isfile() or member.isdir()):
                    raise ValueError(f"压缩包包含链接或特殊文件：{raw!r}")
                if member.size > MAX_ARCHIVE_MEMBER_SIZE:
                    raise ValueError(f"压缩包成员过大：{raw!r}")
                total += member.size
                if total > MAX_ARCHIVE_TOTAL_SIZE:
                    raise ValueError("压缩包解压总大小超过限制")
                dest = tmp.joinpath(*parts)
                if not dest.resolve().is_relative_to(root_resolved):
                    raise ValueError(f"压缩包成员越界：{raw!r}")
                if member.isdir():
                    dest.mkdir(parents=True, exist_ok=True)
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                src = tf.extractfile(member)
                if src is None:
                    raise ValueError(f"无法读取压缩包成员：{raw!r}")
                with src, dest.open("wb") as out:
                    shutil.copyfileobj(src, out, length=1024 * 1024)
                mode = (member.mode or 0o644) & 0o777
                if "/".join(parts) in STEAMCMD_ENTRIES:
                    mode |= 0o111
                dest.chmod(mode)
        if steamcmd_in_dir(tmp) is None:
            raise ValueError("压缩包中未找到 steamcmd.sh 或 steamcmd")
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        elif target.exists() or target.is_symlink():
            target.unlink()
        os.replace(tmp, target)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def find_steamcmd(args, cache: Path, dry_run: bool) -> Path:
    if args.steamcmd:
        given = Path(args.steamcmd).expanduser()
        if given.is_file():
            return given
        if given.is_dir():
            found = steamcmd_in_dir(given)
            if found:
                return found
        raise UsageError(f"找不到 steamcmd 可执行文件：{given}")

    install = cache / "steamcmd"
    found = steamcmd_in_dir(install)
    if found:
        return found

    archive = None
    if args.archive:
        archive = Path(args.archive).expanduser()
        if not archive.is_file():
            raise UsageError(f"找不到 steamcmd 压缩包：{archive}")
    else:
        bundled = REPO_ROOT / "steamcmd_linux.tar.gz"
        if bundled.is_file():
            archive = bundled
    if archive is not None:
        if dry_run:
            return install / "steamcmd.sh"
        try:
            extract_archive(archive, install)
        except (OSError, tarfile.TarError, ValueError) as exc:
            raise UsageError(f"解压 steamcmd 失败：{exc}") from exc
        found = steamcmd_in_dir(install)
        if found:
            return found
        raise UsageError(f"压缩包中未找到 steamcmd：{archive}")

    for name in ("steamcmd", "steamcmd.sh"):
        located = shutil.which(name)
        if located:
            return Path(located)
    home = Path.home()
    for candidate in (home / "steamcmd/steamcmd.sh", home / ".local/share/Steam/steamcmd/steamcmd.sh"):
        if candidate.is_file():
            return candidate
    raise UsageError(
        "找不到 steamcmd。请安装 steamcmd、用 --steamcmd 指定路径，"
        "或将 steamcmd_linux.tar.gz 放在仓库根目录后用 --archive 指定。"
    )


def build_command(
    steamcmd: Path, staging: Path, anonymous: bool, username: str, item_ids: list[str]
) -> list[str]:
    cmd = [
        str(steamcmd),
        "+force_install_dir",
        str(staging),
        "+login",
        "anonymous" if anonymous else username,
    ]
    for item_id in item_ids:
        cmd.extend(["+workshop_download_item", WE_APPID, item_id])
    cmd.append("+quit")
    return cmd


def redact(text: str, secrets: list[str]) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return text


def prompt_password() -> str:
    try:
        return getpass.getpass("Steam password: ")
    except EOFError as exc:
        raise UsageError("无法读取 Steam 密码：请设置 STEAMCMD_PASSWORD") from exc


def prompt_guard_code() -> str:
    try:
        return input("Steam Guard code (leave empty if not needed): ").strip()
    except EOFError as exc:
        raise UsageError("无法读取 Steam Guard 验证码：请设置 STEAMCMD_GUARD_CODE") from exc


def credential_payload(anonymous: bool, username: str, args=None, cached: bool | None = None) -> str:
    if anonymous:
        return ""
    if cached is None:
        cached = username in cached_usernames(args)
    password = os.environ.get("STEAMCMD_PASSWORD") or None
    guard = os.environ.get("STEAMCMD_GUARD_CODE") or None
    if not cached and password is None and guard is None:
        if not sys.stdin.isatty():
            raise UsageError(
                "没有缓存的 Steam 登录凭据，也无法交互输入：请设置 STEAMCMD_PASSWORD"
                "（需要时再设置 STEAMCMD_GUARD_CODE），或先用 steamcmd 登录一次"
            )
        password = prompt_password()
        guard = prompt_guard_code()
    if not password and not guard:
        return ""
    return (password or "") + "\n" + ((guard or "") + "\n" if guard else "")


def run_steamcmd(
    cmd: list[str], secrets: list[str], payload: str, env: dict[str, str] | None = None
) -> tuple[int | None, list[str]]:
    """Stream steamcmd output, redacting secrets; return (exit code, last lines)."""
    try:
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        )
    except OSError as exc:
        print(f"error: 无法启动 steamcmd：{exc}", file=sys.stderr)
        if exc.errno in (errno.ENOENT, errno.ENOEXEC):
            print(f"hint: {GLIBC_HINT}", file=sys.stderr)
        return None, []
    try:
        if proc.stdin is not None:
            try:
                proc.stdin.write(payload)
            except BrokenPipeError:
                pass
            finally:
                try:
                    proc.stdin.close()
                except BrokenPipeError:
                    pass
        tail: deque[str] = deque(maxlen=LOG_TAIL)
        assert proc.stdout is not None
        with proc.stdout as output:
            for line in output:
                clean = redact(line.rstrip("\r\n"), secrets)
                print(clean)
                tail.append(clean)
        return proc.wait(), list(tail)
    except KeyboardInterrupt:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        raise


def diagnostics(logs: list[str], returncode: int | None) -> list[str]:
    text = "\n".join(logs)
    hints = []
    if re.search(r"No subscription|not owned", text, re.IGNORECASE):
        hints.append("账号需拥有 Wallpaper Engine，或尝试 --anonymous。")
    if re.search(
        r"confirm the login in the Steam Mobile app|Timed out waiting for confirmation",
        text,
        re.IGNORECASE,
    ):
        hints.append(
            "账号启用了 Steam Guard 手机令牌确认：请在 Steam Mobile app 上确认本次登录，"
            "然后重试（登录态会缓存在 steamcmd/Steam/config）。"
        )
    elif re.search(r"Steam Guard|Two-factor|InvalidPassword", text, re.IGNORECASE):
        hints.append("请重新设置 STEAMCMD_PASSWORD / STEAMCMD_GUARD_CODE。")
    if returncode == 127 or (
        "linux32/steamcmd" in text
        and re.search(r"cannot execute: required file not found|No such file or directory", text, re.IGNORECASE)
    ):
        hints.append(GLIBC_HINT)
    if not hints and logs:
        hints.append("steamcmd 输出末尾：\n" + "\n".join(logs[-10:]))
    return hints


@contextmanager
def file_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def list_downloads(directory: Path) -> list[str]:
    if not directory.is_dir():
        return []
    return sorted(
        (entry.name for entry in directory.iterdir() if entry.is_dir() and ITEM_ID_RE.fullmatch(entry.name)),
        key=int,
    )


def split_missing(ids: list[str], directory: Path, force: bool) -> tuple[list[str], list[str]]:
    missing, present = [], []
    for item_id in ids:
        target = directory / item_id
        if not force and target.is_dir() and any(target.iterdir()):
            present.append(item_id)
        else:
            missing.append(item_id)
    return missing, present


def has_content(path: Path) -> bool:
    return path.is_dir() and any(path.iterdir())


def steam_home(args=None) -> Path:
    return flatpak_home() if getattr(args, "flatpak", False) else Path.home()


def cached_usernames(args=None) -> list[str]:
    """Usernames in SteamCMD's cached login config (<home>/Steam/config/config.vdf)."""
    path = steam_home(args) / "Steam/config/config.vdf"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    parsed = parse_keyvalues(text)
    if parsed is None:
        return []
    chain = parsed
    for name in ("InstallConfigStore", "Software", "Valve", "Steam"):
        chain = field(chain, name)
    accounts = field(chain, "Accounts")
    if not isinstance(accounts, dict):
        return []
    return sorted(
        name
        for name, entry in accounts.items()
        if isinstance(name, str) and name and not name.startswith("+") and isinstance(entry, dict)
    )


def run(args) -> int:
    if args.list:
        for item_id in list_downloads(resolve_download_dir(args)):
            print(item_id)
        return 0

    ids = []
    for raw in args.ids:
        try:
            ids.append(parse_item_id(raw))
        except ValueError as exc:
            raise UsageError(str(exc)) from exc
    if args.sync:
        ids.extend(subscription_ids(find_acf_file(args)))
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise UsageError("没有可下载的壁纸：请提供 ID/URL 或使用 --sync。")

    anonymous = args.anonymous
    if anonymous and args.user:
        raise UsageError("--anonymous 与 --user 不能同时使用")

    directory = resolve_download_dir(args)
    cache = resolve_cache_dir(args)
    staging = cache / "staging"

    cached = [] if anonymous else cached_usernames(args)
    username = args.user or os.environ.get("STEAMCMD_USER") or ""
    if not anonymous and not username:
        if len(cached) == 1:
            username = cached[0]
        elif len(cached) > 1:
            raise UsageError("缓存中有多个 Steam 账号：" + ", ".join(cached) + "；请用 --user 或 STEAMCMD_USER 指定")
    if not anonymous and not username:
        raise UsageError("请选择登录方式：--user NAME / STEAMCMD_USER，或 --anonymous")

    if args.dry_run:
        missing, present = split_missing(ids, directory, args.force)
        print(f"Download directory: {directory}")
        print("To download: " + (" ".join(missing) if missing else "(none)"))
        print("Already present: " + (" ".join(present) if present else "(none)"))
        steamcmd = find_steamcmd(args, cache, dry_run=True)
        cmd = build_command(steamcmd, staging, anonymous, username, missing)
        print("steamcmd command: " + shlex.join(cmd))
        return 0

    directory.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(cache, 0o700)

    with file_lock(cache / ".lock"):
        missing, present = split_missing(ids, directory, args.force)
        if not missing:
            for index, item_id in enumerate(ids, 1):
                print(f"[{index}/{len(ids)}] {item_id}: already present")
            print(f"Done: 0 downloaded, {len(ids)} skipped, 0 failed")
            return 0

        steamcmd = find_steamcmd(args, cache, dry_run=False)
        payload = credential_payload(anonymous, username, args, username in cached)
        secrets = payload.splitlines()
        cmd = build_command(steamcmd, staging, anonymous, username, missing)
        proc_env = os.environ.copy()
        proc_env.pop("STEAMCMD_PASSWORD", None)
        proc_env.pop("STEAMCMD_GUARD_CODE", None)
        if args.flatpak:
            sandbox = flatpak_home()
            proc_env["HOME"] = str(sandbox)
            proc_env["XDG_CACHE_HOME"] = str(sandbox / "cache")
            proc_env["XDG_DATA_HOME"] = str(sandbox / "data")
        returncode, logs = run_steamcmd(cmd, secrets, payload, proc_env)

        outcomes = {}
        for item_id in missing:
            stage_item = staging / "steamapps/workshop/content" / WE_APPID / item_id
            target = directory / item_id
            if returncode is None or returncode != 0 or not has_content(stage_item):
                if returncode is None:
                    reason = "steamcmd 无法启动"
                elif returncode != 0:
                    reason = f"steamcmd 退出码 {returncode}"
                else:
                    reason = f"steamcmd 未下载到 {stage_item}"
                outcomes[item_id] = ("failed", reason)
                continue
            try:
                if target.exists():
                    if target.is_dir():
                        shutil.rmtree(target)
                    else:
                        target.unlink()
                shutil.move(str(stage_item), str(target))
                outcomes[item_id] = ("downloaded", target)
            except OSError as exc:
                outcomes[item_id] = ("failed", str(exc))

    downloaded = skipped = failed = 0
    for index, item_id in enumerate(ids, 1):
        if item_id in present:
            print(f"[{index}/{len(ids)}] {item_id}: already present")
            skipped += 1
            continue
        status, detail = outcomes[item_id]
        if status == "downloaded":
            print(f"[{index}/{len(ids)}] {item_id}: downloaded -> {detail}")
            downloaded += 1
        else:
            print(f"[{index}/{len(ids)}] {item_id}: failed ({detail})", file=sys.stderr)
            failed += 1
    if failed:
        for hint in diagnostics(logs, returncode):
            print(f"hint: {hint}", file=sys.stderr)
    print(f"Done: {downloaded} downloaded, {skipped} skipped, {failed} failed")
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="owe-download.py",
        description="Download Wallpaper Engine Workshop items via steamcmd without the Steam client.",
    )
    parser.add_argument("ids", nargs="*", metavar="ID", help="Workshop ID or Steam Workshop URL")
    location = parser.add_mutually_exclusive_group()
    location.add_argument("--dir", help="Flat download directory (default: $OWE_DOWNLOAD_DIR or XDG data dir)")
    location.add_argument(
        "--flatpak",
        action="store_true",
        help=f"Write into the Flatpak data directory of {FLATPAK_APP_ID} "
        "(~/.var/app/org.waywallen.waywallen/data/owe-wallpapers)",
    )
    parser.add_argument("--sync", action="store_true", help="Also read subscribed IDs from appworkshop_431960.acf")
    parser.add_argument("--acf", help="Explicit path to appworkshop_431960.acf (used with --sync)")
    parser.add_argument(
        "--steam-root",
        action="append",
        help="Steam root to search for the ACF (repeatable; used with --sync)",
    )
    parser.add_argument("--steamcmd", help="steamcmd executable or its directory")
    parser.add_argument("--archive", help="steamcmd .tar.gz archive to extract into the cache")
    parser.add_argument("--user", help="Steam account name (default: $STEAMCMD_USER)")
    parser.add_argument("--anonymous", action="store_true", help="Log in anonymously")
    parser.add_argument("--force", action="store_true", help="Re-download items already present")
    parser.add_argument("--dry-run", action="store_true", help="Print the plan and steamcmd command without running it")
    parser.add_argument("--list", action="store_true", help="List downloaded item IDs and exit")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
