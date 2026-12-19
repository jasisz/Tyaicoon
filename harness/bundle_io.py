# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared topology and content-addressed file helpers."""

import hashlib
import json

from .context import digest, write_bytes


def store(directory, prefix, value):
    data = (
        json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
        + b"\n"
    )
    checksum = hashlib.sha256(data).hexdigest()
    filename = f"{prefix}-{checksum[:16]}.json"
    path = directory / filename
    if not path.exists() or digest(path) != checksum:
        write_bytes(path, data)
    return dict(file=filename, sha256=checksum)


def lines(geometry):
    if geometry.geom_type == "LineString" and geometry.length:
        yield list(geometry.coords)
    elif hasattr(geometry, "geoms"):
        for part in geometry.geoms:
            yield from lines(part)
