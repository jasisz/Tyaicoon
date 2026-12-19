# SPDX-License-Identifier: GPL-3.0-or-later
"""Local district build receipts. Published JSON files are their own content store."""

import hashlib
import json
import os
import sys
import zlib
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor

import shapely

from .context import ROOT, digest, write_bytes


def write_scene(path, scene):
    """Encode once, hashing the shared tile inputs as we write the canonical v1 scene."""
    encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))
    raw = bytearray(b"{")
    shared = {}
    for index, name in enumerate(sorted(scene)):
        if index:
            raw.extend(b",")
        raw.extend(encoder.encode(name).encode() + b":")
        data = encoder.encode(scene[name]).encode()
        raw.extend(data)
        # Models and terrain samples are keyed separately for each leaf.
        if name not in ("architecture", "terrain"):
            shared[name] = hashlib.sha256(data).hexdigest()
    raw.extend(b"}\n")
    write_bytes(path, raw)
    return hashlib.sha256(raw).hexdigest(), shared


def fingerprint(value):
    # Preserve insertion order: a recipe can iterate over a parameter mapping.
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def source_key(folder=ROOT / "harness"):
    """Include lazy imports, data tables, and the runtime that writes geometry and gzip sizes."""
    # Only the top level: every module and table lives there today. Walk subfolders here if data moves into them.
    files = [(p.name, digest(p)) for p in sorted(folder.iterdir()) if p.suffix in {".py", ".json"}]
    return fingerprint(
        [files, sys.version, shapely.__version__, shapely.geos_version, zlib.ZLIB_RUNTIME_VERSION]
    )


def save(path, key, value):
    data = json.dumps([key, value], ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    write_bytes(path, hashlib.sha256(data).digest() + data)


def load(path, key):
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    data = raw[32:]
    if hashlib.sha256(data).digest() != raw[:32]:
        return None
    recorded, value = json.loads(data)
    return value if recorded == key else None


def matches(path, checksum):
    return not path.is_symlink() and path.is_file() and digest(path) == checksum


def recipe(root, spec, feature, frame, compile_model):
    """Cache only the pure recipe. Path/deck edits run in catalogue order even on hits."""
    path = root / "models" / fingerprint(spec["target"])
    key = fingerprint([spec, feature, frame])
    if (result := load(path, key)) is None:
        result = compile_model()
        save(path, key, result)
    return result


class TileWriter:
    """Single-scene tile receipts and bounded, ordered publication of independent misses."""

    def __init__(self, directory, root, shared):
        self.directory = directory
        self.root = root
        self.previous = {}
        self.checked = set()
        self.covered = defaultdict(set)
        self.keys = {}
        self.current = {}
        self.hits = self.misses = 0
        self.workers = min(8, os.cpu_count() or 1)
        self.pending = deque()
        self.pool = None
        self.shared = shared

    def start(self, origin, size):
        if self.root:
            self.key = fingerprint([origin, size, self.shared])
            self.previous = load(self.root / "tiles", self.key) or {}

    def reuse(self, cell, tile, terrain):
        if not self.root:
            return None
        # For a single scene the models only affect their owner cell. Include
        # the sampled window (with datum) after expanding it to the model bounds.
        key = fingerprint(
            [cell, tile["architecture"], tile["props"]["architecture"], tile["bounds"], terrain]
        )
        self.keys[cell] = key
        if record := self.previous.get(key):
            row, render_hash, props_hash = record
            for field, checksum in (("file", render_hash), ("props", props_hash)):
                path = self.directory / row[field]
                if not matches(path, checksum):
                    return None
            # A receipt is published only after a successful round trip. Both files
            # still match it, so their records need no second decode or merge.
            self.checked.add((row["file"], row["props"]))
            for section, features in tile["render"].items():
                self.covered[section].update(f["id"] for f in features)
            for section, features in tile["unrendered"].items():
                self.covered[section].update(features)
            self.covered["architecture"].update(m["target"] for m in tile["architecture"])
            self.hits += 1
            self.current[key] = record
            return row
        return None

    def write(self, cell, row, render, props):
        from .scene_tiles import store_pair

        # Overlap compression and file I/O without copying large tiles to child processes.
        if self.pool is None and self.workers > 1 and self.misses >= 32:
            self.pool = ThreadPoolExecutor(max_workers=self.workers)
        self.misses += 1
        args = self.directory, cell, row, render, props
        if self.pool is None:
            self._record(cell, store_pair(*args))
        else:
            self.pending.append((cell, self.pool.submit(store_pair, *args)))
            if len(self.pending) >= 3 * self.workers:
                self._drain()

    def _drain(self):
        cell, job = self.pending.popleft()
        self._record(cell, job.result())

    def _record(self, cell, record):
        if self.root:
            self.current[self.keys[cell]] = record

    def finish(self):
        while self.pending:
            self._drain()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.pool:
            self.pool.shutdown(cancel_futures=True)
        if self.root and exc_type is None:
            save(self.root / "tiles", self.key, self.current)
            print(f"{self.hits}/{len(self.current)} tile pairs reused")
