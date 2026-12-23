# SPDX-License-Identifier: GPL-3.0-or-later
"""Stage registry: named build stages with declared slots, cached by a hash of their inputs.

A pipeline is an ordered list of stages. Each stage reads and writes named slots of one build state (a dict) and
declares them; `ALL` stands for every public slot (a legacy function that takes the whole scene). The cache key of
a stage is the hash of its name, version, code (its source and every harness module it imports, transitively),
the hashes of the slots it reads, and the dependencies it was seen to use while it ran: the configuration keys and
build arguments it read, and the files it opened. Project and profile files count by content digest, source cache
files by size and modification time: they are immutable, large and checked by their receipts. A file outside the
project, the cache and the profile's folder counts only when it lies in a folder the profile refers to.
A later run is a hit when the key matches and every recorded dependency is unchanged. The hit restores the
slots the stage wrote, the source receipts it recorded and the context fields it set.

After every stage the runner hashes every slot and fails when a slot changed that the stage did not declare
(`StageError`), so a missing declaration cannot make a cached rebuild differ from a cold one.
"""

import ast
import builtins
import gzip
import hashlib
import inspect
import io
import json
import os
import sys
import textwrap
import time
from dataclasses import dataclass
from pathlib import Path

from .context import ROOT, engine_edited, write_bytes, write_json

# sys.monitoring (code recording, CodeRecorder) arrived in Python 3.12.
MIN_PYTHON = (3, 12)
if sys.version_info < MIN_PYTHON:
    raise RuntimeError(
        f"The stage registry needs Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer "
        f"(sys.monitoring); this is {sys.version.split()[0]}."
    )

REGISTRY_VERSION = 1
ALL = "*"
MANIFEST_VERSION = 1
RECEIPTS = ".build"  # model, tile and fact receipts beside the stages (build_cache.py), with a cap of their own
DEFAULT_CAP_BYTES = 2 * 1024**3
KEEP_RUNS = 2
HARNESS = Path(__file__).absolute().parent


class StageError(ValueError):
    pass


# ---------------------------------------------------------------- hashing


def _default(value):
    if isinstance(value, (set, frozenset)):
        return {"__set__": sorted(_canonical(v).decode() for v in value)}
    if isinstance(value, Path):
        return {"__path__": str(value)}
    if isinstance(value, bytes):
        return {"__bytes__": hashlib.sha256(value).hexdigest()}
    if hasattr(value, "wkb_hex"):  # shapely geometry
        return {"__wkb__": hashlib.sha256(value.wkb).hexdigest()}
    if hasattr(value, "tobytes") and hasattr(value, "dtype"):  # numpy
        return {
            "__array__": [str(value.dtype), list(value.shape), hashlib.sha256(value.tobytes()).hexdigest()]
        }
    if hasattr(value, "item") and hasattr(value, "dtype"):  # numpy scalar
        return value.item()
    if hasattr(value, "__dict__"):
        return {"__object__": type(value).__name__, **vars(value)}
    raise TypeError(f"Cannot hash {type(value).__name__}")


def _canonical(value):
    return json.dumps(
        value, ensure_ascii=False, allow_nan=True, sort_keys=True, separators=(",", ":"), default=_default
    ).encode()


def value_hash(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def _file_digest(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


# ---------------------------------------------------------------- code digest

_module_sources = {}


def _module_source(name):
    if name not in _module_sources:
        path = HARNESS / f"{name}.py"
        _module_sources[name] = path.read_text(encoding="utf-8") if path.is_file() else None
    return _module_sources[name]


def _harness_imports(tree, module_level=False):
    names = set()
    nodes = tree.body if module_level else ast.walk(tree)
    for node in nodes:
        if isinstance(node, ast.ImportFrom):
            if node.level == 1 and node.module:
                names.add(node.module.split(".")[0])
            elif node.level == 1:
                names.update(alias.name for alias in node.names)
            elif node.level == 0 and node.module and node.module.split(".")[0] == "harness":
                parts = node.module.split(".")
                names.add(parts[1]) if len(parts) > 1 else names.update(a.name for a in node.names)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == "harness" and len(parts) > 1:
                    names.add(parts[1])
    return names


_closures = {}


def _closure(names):
    seen, queue = set(), list(names)
    while queue:
        name = queue.pop()
        if name in seen or _module_source(name) is None:
            continue
        seen.add(name)
        if name not in _closures:
            try:
                tree = ast.parse(_module_source(name))
            except (SyntaxError, ValueError):
                if not engine_edited():
                    raise
                continue  # half written during this build, which stores and looks up nothing any more
            _closures[name] = _harness_imports(tree, module_level=True)
        queue.extend(_closures[name] - seen)
    return seen


def code_digest(fn, extra_modules=()):
    """The static part of a stage's code: its own source and the modules it names (the rest is recorded)."""
    source = textwrap.dedent(inspect.getsource(fn))
    modules = sorted(_closure(set(extra_modules) | {"stages"}))
    parts = [source] + [f"{m}:{_module_digest(m)}" for m in modules]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest(), modules


def _module_digest(name):
    source = _module_source(name)
    return hashlib.sha256(source.encode()).hexdigest() if source is not None else None


def code_dependencies(executed):
    """Harness modules whose code ran in the stage, and the modules they import at module level (constants)."""
    return {m: _module_digest(m) for m in sorted(_closure(executed))}


MONITOR_TOOL = 4


class CodeRecorder:
    """Records the harness modules whose functions start while a stage runs (sys.monitoring, near-zero cost:
    each code object reports once, then its event is disabled until the next stage)."""

    def __init__(self):
        self.modules = set()

    def __enter__(self):
        import sys

        monitoring = sys.monitoring
        if monitoring.get_tool(MONITOR_TOOL) is not None:
            raise StageError("Monitoring slot 4 is busy. Disable the competing profiler.")
        monitoring.use_tool_id(MONITOR_TOOL, "city-stages")
        prefix = str(HARNESS) + os.sep
        modules = self.modules

        def started(code, offset):
            name = code.co_filename
            if name.startswith(prefix) and name.endswith(".py"):
                modules.add(name[len(prefix) : -3])
            return monitoring.DISABLE

        monitoring.register_callback(MONITOR_TOOL, monitoring.events.PY_START, started)
        monitoring.set_events(MONITOR_TOOL, monitoring.events.PY_START)
        monitoring.restart_events()
        return self

    def __exit__(self, *exc):
        import sys

        sys.monitoring.set_events(MONITOR_TOOL, 0)
        sys.monitoring.register_callback(MONITOR_TOOL, sys.monitoring.events.PY_START, None)
        sys.monitoring.free_tool_id(MONITOR_TOOL)
        return False


# ---------------------------------------------------------------- recording what a stage uses


class RecordingDict(dict):
    """A configuration dict that records which keys were read (ALL for a whole-dict read)."""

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

    def setdefault(self, key, default=None):
        self._log.add(key)
        if not super().__contains__(key):
            raise StageError("A stage must not change the area configuration.")
        return super().__getitem__(key)

    def pop(self, key, *default):
        raise StageError("A stage must not change the area configuration.")

    def __iter__(self):
        self._log.add(ALL)
        return super().__iter__()

    def keys(self):
        self._log.add(ALL)
        return super().keys()

    def items(self):
        self._log.add(ALL)
        return super().items()

    def values(self):
        self._log.add(ALL)
        return super().values()

    def copy(self):
        self._log.add(ALL)
        return dict(super().items())

    def __reduce__(self):
        return dict, (dict(super().items()),)

    def _refuse(self, *args, **kwargs):
        raise StageError("A stage must not change the area configuration.")

    __setitem__ = __delitem__ = update = clear = popitem = _refuse


class RecordingArgs:
    """Build arguments that record which names were read; a missing name raises AttributeError (getattr default)."""

    def __init__(self, args, log):
        object.__setattr__(self, "_values", dict(vars(args)) if args is not None else {})
        object.__setattr__(self, "_log", log)

    def __getattr__(self, name):
        self._log.add(name)
        try:
            return self._values[name]
        except KeyError:
            raise AttributeError(name) from None


class Recorder:
    """While a stage runs: configuration keys and arguments read, files opened, receipts fetched."""

    def __init__(self, context):
        self.context = context
        self.config_keys = set()
        self.arg_names = set()
        self.files = set()
        self.catalogues = set()  # folders of the files the profile refers to
        self.fetched = set()
        self.code = CodeRecorder()

    def __enter__(self):
        context = self.context
        self.config = context.config
        context.config = RecordingDict(self.config, self.config_keys)
        self.records = {k: value_hash(v) for k, v in context.records.items()}
        self.open = builtins.open
        files = self.files
        original_open = self.open

        def tracked_open(file, mode="r", *args, **kwargs):
            if isinstance(file, (str, os.PathLike)) and not any(c in mode for c in "wax+"):
                files.add(os.path.abspath(os.fspath(file)))
            return original_open(file, mode, *args, **kwargs)

        builtins.open = io.open = tracked_open
        fetch = context.fetch
        fetched = self.fetched

        def tracked_fetch(key, *args, **kwargs):
            fetched.add(key)
            return fetch(key, *args, **kwargs)

        context.fetch = tracked_fetch
        # A referenced file is recorded when it is opened; resolving its path is not a read of the directory.
        directory = Path(self.config["_directory"]) if "_directory" in self.config else None

        def tracked_reference(name):
            path = directory / name
            self.catalogues.add(Path(os.path.abspath(path)).parent)
            return path

        context.reference = tracked_reference
        self.code.__enter__()
        return self

    def __exit__(self, *exc):
        self.code.__exit__()
        builtins.open = io.open = self.open
        self.context.config = self.config
        self.context.__dict__.pop("fetch", None)
        self.context.__dict__.pop("reference", None)
        return False

    def receipts(self):
        """Source receipts the stage added or changed."""
        records = self.context.records
        return {k: v for k, v in records.items() if k in self.fetched or self.records.get(k) != value_hash(v)}


# ---------------------------------------------------------------- dependencies


def _config_value(config, key):
    if key == "_directory":
        directory = Path(config["_directory"])
        return {"listing": sorted(p.name for p in directory.iterdir())}
    if key == ALL:
        return value_hash({k: v for k, v in config.items() if k != "_directory"})
    return value_hash(config[key]) if key in config else None


def _file_state(path, cache_root=None):
    path = Path(path)
    if not path.exists():
        return None
    if cache_root and path.is_relative_to(cache_root):
        stat = path.stat()  # immutable and checked by its receipt; a city reads gigabytes of these
        return f"size:{stat.st_size}:mtime:{stat.st_mtime_ns}"
    return _file_digest(path) if path.is_file() else "directory"


def _file_label(path, cache_root, config_root=None, catalogues=()):
    path = Path(path)
    if path.is_relative_to(ROOT):
        return "root:" + str(path.relative_to(ROOT))
    if cache_root and path.is_relative_to(cache_root):
        return "cache:" + str(path.relative_to(cache_root))
    # A profile may refer to a catalogue in a sibling directory. Libraries and temporary files are not inputs.
    if config_root and (path.is_relative_to(config_root) or path.parent in catalogues):
        return "config:" + os.path.relpath(path, config_root)
    return None


def _resolve_label(label, cache_root, config_root=None):
    kind, _, rest = label.partition(":")
    return {"root": ROOT, "cache": Path(cache_root or "."), "config": Path(config_root or ".")}[kind] / rest


def _arg_value(args, name):
    values = vars(args) if args is not None else {}
    if name not in values:
        return None
    value = values[name]
    if isinstance(value, (str, os.PathLike)) and Path(value).is_file():
        return {"file": _file_digest(value)}
    return value_hash(value)


def collect_dependencies(recorder, args):
    context = recorder.context
    cache_root = getattr(context, "cache", None)
    config = recorder.config
    config_root = config.get("_directory")
    files = {}
    derived = getattr(context, "build_cache", None)
    for path in sorted(recorder.files):
        if derived and Path(path).is_relative_to(derived.parent):
            continue  # Model receipts are results, not inputs.
        if (label := _file_label(path, cache_root, config_root, recorder.catalogues)) is not None:
            files[label] = _file_state(path, cache_root)
    receipts = {k: context.records[k].get("sha256") for k in sorted(recorder.fetched) if k in context.records}
    return dict(
        config={k: _config_value(config, k) for k in sorted(recorder.config_keys)},
        args={k: _arg_value(args, k) for k in sorted(recorder.arg_names)},
        files=files,
        receipts=receipts,
        code=code_dependencies(recorder.code.modules),
    )


def dependencies_hold(dependencies, context, args):
    cache_root = getattr(context, "cache", None)
    for key, value in dependencies["config"].items():
        if _config_value(context.config, key) != value:
            return False
    for name, value in dependencies["args"].items():
        if _arg_value(args, name) != value:
            return False
    config_root = context.config.get("_directory")
    for label, state in dependencies["files"].items():
        if _file_state(_resolve_label(label, cache_root, config_root), cache_root) != state:
            return False
    for module, sha in dependencies.get("code", {}).items():
        if _module_digest(module) != sha:
            return False
    for key, sha in dependencies.get("receipts", {}).items():
        receipt = Path(cache_root) / ".receipts" / f"{key}.json" if cache_root else None
        if receipt is None or not receipt.is_file() or json.loads(receipt.read_text()).get("sha256") != sha:
            return False
    return True


# ---------------------------------------------------------------- slots


class Slots:
    """The view a stage gets of the build state: only its declared slots."""

    def __init__(self, state, reads, writes):
        self._state = state
        self._reads = reads
        self._writes = writes

    def _readable(self, key):
        return ALL in self._reads or ALL in self._writes or key in self._reads or key in self._writes

    def _writable(self, key):
        return ALL in self._writes or key in self._writes

    def __getitem__(self, key):
        if not self._readable(key):
            raise StageError(f"Undeclared read of slot {key!r}")
        return self._state[key]

    def get(self, key, default=None):
        if not self._readable(key):
            raise StageError(f"Undeclared read of slot {key!r}")
        return self._state.get(key, default)

    def __contains__(self, key):
        if not self._readable(key):
            raise StageError(f"Undeclared read of slot {key!r}")
        return key in self._state

    def __setitem__(self, key, value):
        if not self._writable(key):
            raise StageError(f"Undeclared write of slot {key!r}")
        self._state[key] = value

    def pop(self, key, *default):
        if not self._writable(key):
            raise StageError(f"Undeclared write of slot {key!r}")
        return self._state.pop(key, *default)

    def scene(self):
        """The public slots as one dict, for a legacy function that takes the whole scene (reads ALL)."""
        if ALL not in self._reads:
            raise StageError("scene() needs reads=ALL")
        return {k: v for k, v in self._state.items() if not k.startswith("_")}

    def absorb(self, scene):
        """Take back a scene dict a legacy function changed: new, replaced and removed public slots."""
        for key in [k for k in self._state if not k.startswith("_") and k not in scene]:
            self.pop(key)
        for key, value in scene.items():
            if self._state.get(key, _MISSING) is not value:
                self[key] = value


_MISSING = object()


# ---------------------------------------------------------------- registry


@dataclass
class Stage:
    name: str
    fn: object
    version: int
    reads: tuple
    writes: tuple
    attributes: dict
    context_fields: tuple
    cache: bool
    code_modules: tuple

    def code(self):
        if not hasattr(self, "_code"):
            self._code = code_digest(self.fn, self.code_modules)
        return self._code


class Pipeline:
    def __init__(self, name, scope="area"):
        self.name = name
        self.scope = scope
        self.stages = []

    def stage(
        self,
        name,
        *,
        version,
        reads=(),
        writes=(),
        attributes=None,
        context_fields=(),
        cache=True,
        code_modules=(),
    ):
        def register(fn):
            if any(s.name == name for s in self.stages):
                raise ValueError(f"Duplicate stage {name} in {self.name}")
            self.stages.append(
                Stage(
                    name,
                    fn,
                    version,
                    tuple(reads),
                    tuple(writes),
                    dict(attributes or {}),
                    tuple(context_fields),
                    cache,
                    tuple(code_modules),
                )
            )
            return fn

        return register

    def run(self, context, state, args=None, *, store=None, area=None, only=None):
        """Run every stage in order on `state` (a dict). Returns the manifest rows."""
        area = area or context.config["id"]
        hashes = {k: value_hash(v) for k, v in state.items()}
        rows = []
        for stage in self.stages:
            if only and stage.name not in only:
                continue
            rows.append(self._run_stage(stage, context, state, args, hashes, store, area))
        return rows

    def _run_stage(self, stage, context, state, args, hashes, store, area):
        code, _ = stage.code()
        read_names = sorted(hashes) if ALL in stage.reads else sorted(k for k in stage.reads if k in hashes)
        inputs = {k: hashes[k] for k in read_names}
        # A cached recipe can hide a lazy import from the stage's code recorder.
        scope = getattr(context, "build_cache", None)
        static = value_hash([REGISTRY_VERSION, self.name, stage.name, stage.version, code, inputs, scope])
        started = time.perf_counter()
        row = dict(
            name=stage.name,
            version=stage.version,
            code=code[:16],
            reads={k: v[:16] for k, v in inputs.items()},
            load_average=[round(v, 2) for v in os.getloadavg()],
            attributes=stage.attributes,
        )
        hit = store.lookup(area, stage.name, static, context, args) if store and stage.cache else None
        if hit is not None and engine_edited():  # the files that named this entry no longer hold the code that runs
            hit = None
        if hit is not None:
            entry, deps, entry_id = hit
            for key in entry["removed"]:
                state.pop(key, None)
                hashes.pop(key, None)
            for key, value in entry["slots"].items():
                state[key] = value
                hashes[key] = entry["hashes"][key]
            context.records.update(entry["receipts"])
            for name, value in entry["context"].items():
                setattr(context, name, value)
            row.update(
                hit=True,
                entry=entry_id,
                writes={k: v[:16] for k, v in entry["hashes"].items()},
                removed=entry["removed"],
                dependencies=deps,
                receipts=sorted(entry["receipts"]),
            )
        else:
            context_before = {k: _safe_hash(v) for k, v in vars(context).items() if k not in _CONTEXT_OWN}
            view = Slots(state, stage.reads, stage.writes)
            with Recorder(context) as recorder:
                stage.fn(context, view, RecordingArgs(args, recorder.arg_names))
            after = {k: value_hash(v) for k, v in state.items()}
            changed = sorted(k for k in after if hashes.get(k) != after[k])
            removed = sorted(k for k in hashes if k not in after)
            undeclared = [k for k in changed + removed if ALL not in stage.writes and k not in stage.writes]
            if undeclared:
                raise StageError(f"Stage {stage.name} changed undeclared slots: {undeclared}")
            context_after = {k: _safe_hash(v) for k, v in vars(context).items() if k not in _CONTEXT_OWN}
            context_changed = sorted(k for k in context_after if context_before.get(k) != context_after[k])
            stray = [k for k in context_changed if k not in stage.context_fields]
            if stray:
                raise StageError(f"Stage {stage.name} changed undeclared context fields: {stray}")
            deps = collect_dependencies(recorder, args)
            receipts = recorder.receipts()
            hashes.clear()
            hashes.update(after)
            if store and stage.cache and not engine_edited():
                entry = dict(
                    slots={k: state[k] for k in changed},
                    hashes={k: after[k] for k in changed},
                    removed=removed,
                    receipts=receipts,
                    context={k: getattr(context, k) for k in context_changed},
                )
                entry_id = store.save(area, stage.name, static, deps, entry)
            else:
                entry_id = None
            row.update(
                hit=False,
                entry=entry_id,
                writes={k: after[k][:16] for k in changed},
                removed=removed,
                dependencies=deps,
                receipts=sorted(receipts),
            )
        row["seconds"] = round(time.perf_counter() - started, 3)
        return row


_CONTEXT_OWN = {"config", "records", "fetch", "reference", "cache", "bbox", "offline"}


def _safe_hash(value):
    try:
        return value_hash(value)
    except (TypeError, ValueError):
        return f"id:{id(value)}"


# ---------------------------------------------------------------- store


class StageStore:
    """Content-addressed stage intermediates: <root>/<area>/<stage>/<static>/<entry>.{deps.json,json.gz}.

    Scene slots must be JSON values. Keep this data separate from source downloads.
    """

    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()
        if self.root.is_relative_to(ROOT):
            raise ValueError("Choose a stage cache outside the project.")
        self.used = []

    def _directory(self, area, stage, static):
        return self.root / area / stage / static

    def lookup(self, area, stage, static, context, args):
        directory = self._directory(area, stage, static)
        if not directory.is_dir():
            return None
        for deps_path in sorted(directory.glob("*.deps.json"), key=lambda p: -p.stat().st_mtime):
            entry_id = deps_path.name.removesuffix(".deps.json")
            data = directory / f"{entry_id}.json.gz"
            # The small receipt decides first; the payload is read and verified only for the entry whose dependencies hold.
            try:
                receipt = deps_path.read_bytes()
                deps = json.loads(receipt)
                if not dependencies_hold(deps, context, args):
                    continue
            except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError):  # gone or damaged: a miss
                continue
            try:
                packed = data.read_bytes()
            except FileNotFoundError:
                continue
            if value_hash([static, receipt, packed])[:32] != entry_id:
                continue
            entry = json.loads(gzip.decompress(packed))
            if geometries := entry.get("relation_wkb"):
                from shapely import from_wkb

                entry["context"]["cover_fallback_relations"] = {
                    k: from_wkb(bytes.fromhex(value)) for k, value in geometries.items()
                }
            for key in entry.get("path_slots", []):
                entry["slots"][key] = Path(entry["slots"][key])
            for key in entry.get("context_sets", []):
                entry["context"][key] = set(entry["context"][key])
            os.utime(data)
            self.used.append(data)
            return entry, deps, entry_id
        return None

    def save(self, area, stage, static, deps, entry):
        directory = self._directory(area, stage, static)
        # Context fields may contain a set of IDs. Record its type outside the user data.
        sets = [key for key, value in entry["context"].items() if isinstance(value, set)]
        if sets:
            fields = dict(entry["context"])
            for key in sets:
                fields[key] = sorted(fields[key])
            entry = dict(entry, context=fields, context_sets=sets)
        # A land-cover preflight may resolve OSM relations into polygons.
        # Keep their geometry outside the JSON context, just like set-valued fields.
        if relations := entry["context"].get("cover_fallback_relations"):
            fields = dict(entry["context"])
            fields.pop("cover_fallback_relations")
            entry = dict(entry, context=fields, relation_wkb={k: g.wkb_hex for k, g in relations.items()})
        paths = [key for key, value in entry.get("slots", {}).items() if isinstance(value, Path)]
        if paths:
            values = dict(entry["slots"])
            for key in paths:
                values[key] = str(values[key])
            entry = dict(entry, slots=values, path_slots=paths)
        payload = json.dumps(entry, ensure_ascii=False, allow_nan=False).encode()
        packed = gzip.compress(payload, compresslevel=3, mtime=0)
        receipt = _canonical(deps) + b"\n"
        entry_id = value_hash([static, receipt, packed])[:32]
        data = directory / f"{entry_id}.json.gz"
        write_bytes(data, packed)
        write_bytes(directory / f"{entry_id}.deps.json", receipt)
        self.used.append(data)
        return entry_id

    def record_run(self, area):
        """Remember the entries this run used; prune keeps the last KEEP_RUNS runs of every area."""
        runs_path = self.root / "runs" / f"{area}.json"
        try:
            runs = json.loads(runs_path.read_bytes())
        except (FileNotFoundError, ValueError):
            runs = []
        if not isinstance(runs, list):
            runs = []
        runs.append([str(p.relative_to(self.root)) for p in self.used])
        write_json(runs_path, runs[-KEEP_RUNS:])

    def size(self):
        folders = [p for p in self.root.iterdir() if p.name != RECEIPTS]
        return sum(p.stat().st_size for folder in folders for p in folder.rglob("*") if p.is_file())

    # Published outputs: a city stage's result that area builds find by a content key (for example the matched
    # transit shapes by feed and extract), as JSON, never pickled, so reading one runs no code. Not pruned.
    def published_path(self, kind, key):
        return self.root / "published" / kind / f"{key}.json.gz"

    def publish(self, kind, key, value):
        path = self.published_path(kind, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        with gzip.open(temp, "wt", encoding="utf-8", compresslevel=6) as stream:
            json.dump(value, stream, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        temp.replace(path)
        return path

    def find_published(self, kind, key):
        path = self.published_path(kind, key)
        if not path.is_file():
            return None
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            return json.load(stream)

    def prune(self, cap=DEFAULT_CAP_BYTES, dry_run=False):
        """Drop entries not used by the last runs of any area, oldest first, while the cache exceeds the cap."""
        if not self.root.is_dir():
            return dict(kept=0, removed=0, bytes=0, total=0)
        protected = set()
        for runs_path in (self.root / "runs").glob("*.json"):
            for run in json.loads(runs_path.read_text()):
                protected.update(run)
        entries = sorted(self.root.glob("*/*/*/*.json.gz"), key=lambda p: p.stat().st_mtime)
        total = self.size()
        removed = freed = 0
        for data in entries:
            if total <= cap:
                break
            if str(data.relative_to(self.root)) in protected:
                continue
            size = data.stat().st_size
            if not dry_run:
                data.unlink()
                data.with_name(data.name.removesuffix(".json.gz") + ".deps.json").unlink(missing_ok=True)
            total -= size
            freed += size
            removed += 1
        return dict(kept=len(entries) - removed, removed=removed, bytes=freed, total=total)


def default_root(source_cache):
    from .city_defaults import STAGE_DIRECTORY
    cache = Path(source_cache).expanduser().resolve()
    return cache.parent / STAGE_DIRECTORY if STAGE_DIRECTORY else cache / ".stages"


def write_manifest(path, pipeline, area, rows, store):
    hits = sum(1 for r in rows if r["hit"])
    write_json(
        path,
        dict(
            version=MANIFEST_VERSION,
            registry=REGISTRY_VERSION,
            pipeline=pipeline.name,
            area=area,
            cache=str(store.root) if store else None,
            hits=hits,
            runs=len(rows) - hits,
            seconds=round(sum(r["seconds"] for r in rows), 3),
            stages=rows,
        ),
    )
    return hits


def stages_command(args):
    """`./city municipal stages list|prune`."""
    if args.action == "list":
        from .area_pipeline import AREA

        for stage in AREA.stages:
            code, modules = stage.code()
            print(
                f"{stage.name:20} v{stage.version} code {code[:12]} reads {','.join(stage.reads) or '-'} "
                f"writes {','.join(stage.writes) or '-'}{'' if stage.cache else ' (not cached)'}"
            )
        return
    store = StageStore(args.stage_cache or default_root(args.cache))
    from . import build_cache

    cap = args.cap or DEFAULT_CAP_BYTES
    result = store.prune(cap, dry_run=args.dry_run)
    result["receipts"] = build_cache.prune(store.root / RECEIPTS, cap, dry_run=args.dry_run)
    print(json.dumps(dict(root=str(store.root), **result), indent=2))
