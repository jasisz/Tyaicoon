# SPDX-License-Identifier: GPL-3.0-or-later
"""Area configuration and an external, content-checked acquisition cache."""

from . import city_defaults as defaults
import contextlib
import difflib
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).absolute().parents[1]
if defaults.CACHE is not None:
    DEFAULT_CACHE = defaults.CACHE
elif sys.platform == "darwin":
    DEFAULT_CACHE = Path.home() / "Library/Application Support/Tyaicoon/sources"
else:
    DEFAULT_CACHE = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "tyaicoon/sources"


def source_roots():
    """Read-only source roots from CITY_SOURCE_ROOTS (os.pathsep-separated)."""
    return [
        Path(p).expanduser().resolve() for p in os.environ.get("CITY_SOURCE_ROOTS", "").split(os.pathsep) if p
    ]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_bytes(path, data):
    """Publish a complete file in one rename, even with concurrent writers."""
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(data)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def write_json(path, value, *, pretty=False):
    formatting = {"indent": 2} if pretty else {"sort_keys": True, "separators": (",", ":")}
    text = json.dumps(value, ensure_ascii=False, allow_nan=False, **formatting)
    write_bytes(path, text.encode() + b"\n")


# Stands for "every key was read", as the stage cache records a whole-configuration read (stages.ALL).
WHOLE_PROFILE = "*"


class ProfileReads(dict):
    """An area profile that records which top-level keys the build looked up, present or not.

    items(), keys() and values() count as reading every key (WHOLE_PROFILE). A plain copy (dict(profile),
    {**profile}, pickling) is not a read, so the stage machinery can copy the profile without masking anything.
    """

    def __init__(self, data, log):
        super().__init__(data)
        self._log = log

    def __getitem__(self, key):
        self._log.add(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self._log.add(key)
        return super().get(key, default)

    def __contains__(self, key):
        self._log.add(key)
        return super().__contains__(key)

    def items(self):
        self._log.add(WHOLE_PROFILE)
        return super().items()

    def keys(self):
        self._log.add(WHOLE_PROFILE)
        return super().keys()

    def values(self):
        self._log.add(WHOLE_PROFILE)
        return super().values()

    def __reduce__(self):
        return dict, (dict(super().items()),)


_profile_reads = None


@contextlib.contextmanager
def recording_profile_reads():
    """While active, every profile that area() loads records its key lookups into the yielded set."""
    global _profile_reads
    previous, _profile_reads = _profile_reads, set()
    try:
        yield _profile_reads
    finally:
        _profile_reads = previous


def unread_profile_keys(profile, reads):
    """Top-level profile keys that nothing looked up, each with the closest key the code did look up, if any.

    `reads` holds every key looked up while building (an absent key counts too, so a misspelt key finds the name
    the code asked for). Keys area() derives itself (monuments, road_views) and private keys (_directory) are skipped.
    If something read the whole profile (WHOLE_PROFILE), no key can be called unread and nothing is reported.
    """
    if WHOLE_PROFILE in reads:
        return []
    derived = {"monuments", "road_views"}
    unread = []
    for key in profile:
        if key.startswith("_") or key in derived or key in reads:
            continue
        close = difflib.get_close_matches(key, [k for k in reads if k not in profile and k != WHOLE_PROFILE], n=1, cutoff=0.75)
        unread.append((key, close[0] if close else None))
    return unread


def area(value):
    path = Path(value)
    if not path.is_file():
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", value):
            raise ValueError(f"Unknown configuration: {value}")
        path = ROOT / "examples" / value / "area.json"
        if not path.is_file():
            path = ROOT / "configs" / f"{value}.json"
    config = json.loads(path.read_text())
    if not isinstance(config, dict) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", config.get("id", "")):
        raise ValueError("Area ID must be a lowercase slug.")
    config["_directory"] = str(path.resolve().parent)
    w, s, e, n = config["bbox"]
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
        raise ValueError("Invalid WGS84 bounds (west, south, east, north).")
    if not config["title"].strip():
        raise ValueError("The area needs a display title.")
    if "monuments_file" in config:
        config["monuments"] = json.loads((path.parent / config["monuments_file"]).read_text())
    if "road_views_file" in config:
        config["road_views"] = json.loads((path.parent / config["road_views_file"]).read_text())
    for point in [
        *config.get("landmarks", []),
        *config.get("water_views", []),
        *config.get("street_views", []),
        *config.get("road_views", []),
    ]:
        if not (w <= point["lon"] <= e and s <= point["lat"] <= n):
            raise ValueError(f"View outside the configured bounds: {point['id']}")
    if _profile_reads is not None:
        # The keys read above, then a profile that records the build's own lookups.
        _profile_reads.update(
            {"id", "bbox", "title", "monuments_file", "road_views_file", "landmarks", "water_views", "street_views"}
            & set(config)
        )
        return ProfileReads(config, _profile_reads)
    return config


class BuildContext:
    def __init__(self, config, cache, offline=False, roots=None):
        self.config = config
        self.offline = offline
        self.cache = Path(cache).expanduser().resolve()
        if self.cache.is_relative_to(ROOT):
            raise ValueError("Choose a raw source cache outside the project.")
        self.cache.mkdir(parents=True, exist_ok=True)
        # Another builder's cache, read but never written: a source missing here is taken from a root when the root
        # holds it with its receipt, checked exactly as a cached file (shared caches).
        self.roots = [
            r
            for r in (source_roots() if roots is None else [Path(r).expanduser().resolve() for r in roots])
            if r != self.cache
        ]
        self.records = {}

    @property
    def bbox(self):
        # Stages track config reads at execution time. An eager copy hides
        # bounds changes from cached stages that only read context.bbox.
        return tuple(self.config["bbox"])

    def reference(self, name):
        return Path(self.config["_directory"]) / name

    def fetch(self, key, url, *, data=None, headers=None):
        path = (self.cache / key).resolve()
        request = {
            "url": url,
            "request_body_sha256": hashlib.sha256(data).hexdigest() if data is not None else None,
        }
        plain = not Path(key).is_absolute() and ".." not in Path(key).parts
        if not plain or not key or key.startswith("."):
            raise ValueError("The cache key must identify a file inside the source cache")
        if not path.is_relative_to(self.cache) or path == self.cache:
            # A link out of the cache is followed only into a declared read-only root, and only to be read.
            root = next((r for r in self.roots if path.is_relative_to(r) and path != r), None)
            if root is None or not plain or urlsplit(url).scheme not in {"https", "http"}:
                raise ValueError(
                    "The cache key must identify a file inside the source cache"
                    " (a link must lead into a declared source root (--source-root))."
                )
            return self._read_only(key, root, path.relative_to(root).as_posix(), request)
        if urlsplit(url).scheme not in {"https", "http"}:
            raise ValueError("Expected a web source URL.")
        if plain and not path.is_file():
            for root in self.roots:
                candidate = (root / key).resolve()
                if (
                    candidate.is_relative_to(root)
                    and candidate.is_file()
                    and (root / ".receipts" / (key + ".json")).is_file()
                ):
                    return self._read_only(key, root, key, request)
        control = self.cache / ".receipts" / key
        control.parent.mkdir(parents=True, exist_ok=True)
        receipt = control.with_name(control.name + ".json")
        lock = control.with_name(control.name + ".lock")
        if self.offline and path.is_file() and receipt.is_file():
            saved = json.loads(receipt.read_text())
            self._verify(key, path, request, saved)
            self.records[key] = saved
            return path
        with lock.open("a+b") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            old = json.loads(receipt.read_text()) if receipt.exists() else None
            if old and any(old[k] != v for k, v in request.items()):
                raise ValueError(f"Cache key reused for a different request: {key}")
            if not path.is_file():
                if self.offline:
                    raise FileNotFoundError(f"Missing offline source: {key}")
                path.parent.mkdir(parents=True, exist_ok=True)
                self._download(path, url, data, headers or {})
            if old:
                self._verify(key, path, request, old)
            else:
                old = dict(
                    request,
                    key=key,
                    bytes=path.stat().st_size,
                    sha256=digest(path),
                    cached_at_utc=datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
                )
                write_json(receipt, old)
            self.records[key] = old
        return path

    def holds(self, key):
        """Whether the cache or a read-only root has this source with its receipt (what an offline fetch needs)."""
        return any(
            (base / key).is_file() and (base / ".receipts" / (key + ".json")).is_file()
            for base in [self.cache, *self.roots]
        )

    def _read_only(self, key, root, root_key, request):
        """A source from a read-only root: its own receipt, the same request and checksum checks, no write."""
        path = (root / root_key).resolve()
        receipt = root / ".receipts" / (root_key + ".json")
        if not path.is_file() or not receipt.is_file():
            raise FileNotFoundError(f"Missing read-only source or its receipt: {root_key} in {root}")
        saved = json.loads(receipt.read_text())
        self._verify(key, path, request, saved)
        self.records[key] = saved
        return path

    @staticmethod
    def _verify(key, path, request, receipt):
        if any(receipt[k] != v for k, v in request.items()):
            raise ValueError(f"Cache key reused for a different request: {key}")
        if receipt["sha256"] != digest(path):
            raise ValueError(
                f"Checksum differs from the original receipt: {key}. Use a fresh cache to acquire another snapshot."
            )

    @staticmethod
    def _download(path, url, data, headers):
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
        try:
            args = [
                "curl",
                "--disable",
                "--proto",
                "=https,http",
                "--proto-redir",
                "=https,http",
                "--fail",
                "--location",
                "--silent",
                "--show-error",
                "--retry",
                "2",
                "--connect-timeout",
                "18",
                "--max-time",
                "300",
                "--output",
                str(temp),
            ]
            for name, value in headers.items():
                args.extend(["--header", f"{name}: {value}"])
            if data is not None:
                args.extend(["--data-binary", "@-"])
            subprocess.run([*args, "--", url], input=data, check=True)
            if temp.stat().st_size == 0:
                raise ValueError(f"Empty download from {url}")
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
