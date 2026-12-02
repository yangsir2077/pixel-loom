"""Read public release metadata without accessing artwork or client configuration."""
from __future__ import annotations

from dataclasses import dataclass
from functools import total_ordering
import json
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from . import __version__
from .model import atomic_json

REPOSITORY = "yangsir2077/pixel-loom"
RELEASES_URL = f"https://github.com/{REPOSITORY}/releases"
API_URL = f"https://api.github.com/repos/{REPOSITORY}/releases?per_page=100"
MAX_RESPONSE_BYTES = 2_000_000
CHECK_INTERVAL = 24 * 60 * 60


class UpdateError(ValueError):
    pass


@total_ordering
@dataclass(frozen=True)
class Version:
    core: tuple[int, int, int]
    prerelease: tuple[str, ...] = ()

    @classmethod
    def parse(cls, text):
        if not isinstance(text, str) or len(text) > 100:
            raise ValueError("Invalid release version")
        match = re.fullmatch(
            r"[vV]?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
            r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
            r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?",
            text,
        )
        if not match:
            raise ValueError("Invalid release version")
        identifiers = tuple(match[4].split(".")) if match[4] else ()
        if any(item.isdigit() and len(item) > 1 and item.startswith("0") for item in identifiers):
            raise ValueError("Invalid release version")
        return cls(tuple(int(match[i]) for i in (1, 2, 3)), identifiers)

    def __lt__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        if self.core != other.core:
            return self.core < other.core
        if not self.prerelease or not other.prerelease:
            return bool(self.prerelease) and not other.prerelease
        for left, right in zip(self.prerelease, other.prerelease):
            if left == right:
                continue
            if left.isdigit() and right.isdigit():
                return int(left) < int(right)
            if left.isdigit() != right.isdigit():
                return left.isdigit()
            return left < right
        return len(self.prerelease) < len(other.prerelease)


def release_page(tag=None):
    if tag is None:
        return RELEASES_URL
    Version.parse(tag)
    return f"{RELEASES_URL}/tag/{quote(tag, safe='')}"


def expected_download_url(tag):
    Version.parse(tag)
    number = tag[1:] if tag[:1].lower() == "v" else tag
    filename = f"pixel-loom-{number}-windows-x64.zip"
    return f"{RELEASES_URL}/download/{quote(tag, safe='')}/{quote(filename, safe='')}"


def valid_download_url(url, tag):
    try:
        return isinstance(url, str) and url == expected_download_url(tag)
    except ValueError:
        return False


@dataclass(frozen=True)
class Release:
    tag: str
    version: Version
    name: str
    notes: str
    prerelease: bool
    download_url: str | None = None
    download_bytes: int | None = None

    @property
    def number(self):
        return self.tag[1:] if self.tag[:1].lower() == "v" else self.tag

    @property
    def page_url(self):
        return release_page(self.tag)

    def to_dict(self):
        return {
            "tag": self.tag,
            "number": self.number,
            "name": self.name,
            "notes": self.notes,
            "prerelease": self.prerelease,
            "page_url": self.page_url,
            "download_url": self.download_url,
            "download_bytes": self.download_bytes,
        }


def select_release(data, include_prereleases=True):
    if not isinstance(data, list):
        raise UpdateError("版本服务返回了无法识别的数据，请打开发版页面查看。")
    releases = []
    for item in data:
        if not isinstance(item, dict) or item.get("draft"):
            continue
        try:
            tag = item["tag_name"]
            version = Version.parse(tag)
        except (KeyError, ValueError):
            continue
        preview = bool(item.get("prerelease")) or bool(version.prerelease)
        if preview and not include_prereleases:
            continue
        download, size = None, None
        assets = item.get("assets", [])
        for asset in assets if isinstance(assets, list) else ():
            if not isinstance(asset, dict) or asset.get("state") != "uploaded":
                continue
            if valid_download_url(asset.get("browser_download_url"), tag):
                download = expected_download_url(tag)
                value = asset.get("size")
                size = value if type(value) is int and value > 0 else None
                break
        name, notes = item.get("name"), item.get("body")
        releases.append(
            Release(
                tag,
                version,
                name[:200] if isinstance(name, str) else tag,
                notes[:20_000] if isinstance(notes, str) else "",
                preview,
                download,
                size,
            )
        )
    return max(releases, key=lambda item: item.version, default=None)


def fetch_latest(include_prereleases=True, opener=None):
    request = Request(
        API_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"PixelLoom/{__version__}",
        },
    )
    try:
        with (opener or urlopen)(request, timeout=8) as response:
            payload = response.read(MAX_RESPONSE_BYTES + 1)
        if len(payload) > MAX_RESPONSE_BYTES:
            raise UpdateError("版本信息过大，请打开发版页面查看。")
        return select_release(json.loads(payload), include_prereleases)
    except HTTPError as exc:
        if exc.code in (403, 429):
            raise UpdateError("版本服务暂时限制了查询，请稍后重试，或直接打开发版页面。") from exc
        raise UpdateError("暂时无法访问发布信息，请稍后重试，或直接打开发版页面。") from exc
    except (URLError, OSError) as exc:
        raise UpdateError("无法连接更新服务，请检查网络，或直接打开发版页面。") from exc
    except (ValueError, UnicodeError) as exc:
        if isinstance(exc, UpdateError):
            raise
        raise UpdateError("版本信息暂时不可用，请稍后重试，或直接打开发版页面。") from exc


def load_update_prefs(runtime_dir: Path | str) -> dict:
    default = {
        "auto_check": True,
        "skipped_version": None,
        "last_checked": 0.0,
        "cached_latest": None,
    }
    path = Path(runtime_dir) / "update-preferences.json"
    if not path.is_file():
        return default
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return default
        default["auto_check"] = bool(raw.get("auto_check", True))
        sv = raw.get("skipped_version")
        default["skipped_version"] = str(sv)[:64] if isinstance(sv, str) and sv else None
        try:
            default["last_checked"] = float(raw.get("last_checked", 0) or 0)
        except (TypeError, ValueError):
            default["last_checked"] = 0.0
        cached = raw.get("cached_latest")
        if isinstance(cached, dict) and isinstance(cached.get("tag"), str):
            try:
                Version.parse(cached["tag"])
                default["cached_latest"] = cached
            except ValueError:
                pass
        return default
    except (OSError, ValueError):
        return default


def save_update_prefs(runtime_dir: Path | str, prefs: dict) -> None:
    path = Path(runtime_dir) / "update-preferences.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(path, prefs)


def check_update_status(
    runtime_dir: Path | str,
    *,
    force: bool = False,
    include_prereleases: bool = True,
    opener=None,
    now: float | None = None,
) -> dict:
    prefs = load_update_prefs(runtime_dir)
    current_time = time.time() if now is None else float(now)
    latest_dict = prefs.get("cached_latest")
    error_msg = None

    should_fetch = force or (prefs["auto_check"] and (current_time - prefs.get("last_checked", 0.0) >= CHECK_INTERVAL))
    if should_fetch:
        try:
            release = fetch_latest(include_prereleases=include_prereleases, opener=opener)
            latest_dict = release.to_dict() if release is not None else None
            prefs["cached_latest"] = latest_dict
            prefs["last_checked"] = current_time
            save_update_prefs(runtime_dir, prefs)
        except UpdateError as exc:
            error_msg = str(exc)

    is_newer = False
    if isinstance(latest_dict, dict) and isinstance(latest_dict.get("tag"), str):
        try:
            is_newer = Version.parse(latest_dict["tag"]) > Version.parse(__version__)
        except ValueError:
            latest_dict = None
            is_newer = False

    has_update = bool(is_newer and latest_dict and latest_dict.get("number") != prefs.get("skipped_version"))
    return {
        "ok": True,
        "current_version": __version__,
        "auto_check": prefs["auto_check"],
        "skipped_version": prefs.get("skipped_version"),
        "has_update": has_update,
        "is_newer": is_newer,
        "latest": latest_dict,
        "releases_url": RELEASES_URL,
        "checked_at": prefs.get("last_checked", 0.0),
        "error": error_msg,
    }
