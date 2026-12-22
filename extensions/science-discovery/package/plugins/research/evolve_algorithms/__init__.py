"""Evolve algorithm plugin registry.

A search algorithm is one descriptor: its canonical name, label, legacy job
``method`` token, lazy engine loader and per-call token ceilings. Built-in
PUCT and OpenEvolve register themselves from ``puct.py`` / ``openevolve.py``;
an additional module dropped into this package that calls ``register()`` at
import time is discovered without editing any core module.
"""

from __future__ import annotations

from dataclasses import dataclass
import importlib.util
import logging
import re
import sys
from pathlib import Path
from typing import Callable

NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}")
_BUILTIN_MODULES = ("puct", "openevolve")
_log = logging.getLogger(__name__)


class AlgorithmError(ValueError):
    """An algorithm descriptor or lookup is invalid."""


class UnsupportedAlgorithm(AlgorithmError):
    """The requested algorithm is not registered."""


@dataclass(frozen=True)
class Algorithm:
    """Unified interface for one Evolve search algorithm.

    ``loader`` returns the engine class implementing ``run(spec, emit,
    should_stop)`` as constructed by the plugin adapters. ``method`` is the
    historical job field value kept for replay compatibility.
    """

    name: str
    label: str
    method: str
    loader: Callable[[], type]
    aliases: tuple[str, ...] = ()
    quiet_tokens: int = 16_000
    extended_tokens: int = 96_000
    supports_workers: bool = True
    description: str = ""


_registry: dict[str, Algorithm] = {}
_aliases: dict[str, str] = {}
_loaded = False
_discovered: set[str] = set()


def _validate(spec: Algorithm) -> None:
    if not isinstance(spec, Algorithm):
        raise AlgorithmError("algorithm descriptor must be Algorithm")
    if not isinstance(spec.name, str) or not NAME.fullmatch(spec.name):
        raise AlgorithmError("算法名须为小写字母开头的 1–32 位标识符")
    if not isinstance(spec.label, str) or not spec.label.strip() or len(spec.label) > 80:
        raise AlgorithmError("算法展示名无效")
    if not isinstance(spec.method, str) or not spec.method.strip() or len(spec.method) > 40:
        raise AlgorithmError("算法 method 无效")
    if not callable(spec.loader):
        raise AlgorithmError("算法 loader 必须可调用")
    for key in ("quiet_tokens", "extended_tokens"):
        value = getattr(spec, key)
        if type(value) is not int or value <= 0:
            raise AlgorithmError(f"{key} 必须为正整数")
    for alias in spec.aliases:
        if not isinstance(alias, str) or not NAME.fullmatch(alias) or alias == spec.name:
            raise AlgorithmError("算法别名无效")
    if spec.name in _registry or spec.name in _aliases:
        raise AlgorithmError(f"算法已注册：{spec.name}")
    for alias in spec.aliases:
        if alias in _registry or alias in _aliases:
            raise AlgorithmError(f"算法别名冲突：{alias}")


def register(spec: Algorithm) -> Algorithm:
    """Register one algorithm; duplicates and invalid descriptors raise."""
    _validate(spec)
    _registry[spec.name] = spec
    for alias in spec.aliases:
        _aliases[alias] = spec.name
    return spec


def unregister(name: str) -> None:
    """Remove an algorithm and its aliases (primarily for tests/reloads)."""
    canonical = canonical_name(name)
    if canonical is None:
        return
    spec = _registry.pop(canonical)
    for alias in spec.aliases:
        _aliases.pop(alias, None)
    _discovered.discard(canonical)


def canonical_name(name: str) -> str | None:
    if not isinstance(name, str):
        return None
    key = name.strip().lower()
    if key in _registry:
        return key
    return _aliases.get(key)


def ensure_loaded() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    for module in _BUILTIN_MODULES:
        try:
            importlib.import_module(f"{__name__}.{module}")
        except Exception:  # pragma: no cover - a broken builtin is reported on load
            _log.exception("builtin algorithm %s failed to register", module)
    discover()


def discover(directory: str | Path | None = None) -> list[str]:
    """Import algorithm modules in ``directory`` (default: this package).

    Modules call ``register(Algorithm(...))`` at import. Returns newly
    registered canonical names. Import failures are logged, not raised, so one
    optional algorithm module cannot break the others.
    """
    root = Path(directory) if directory is not None else Path(__file__).resolve().parent
    added: list[str] = []
    for path in sorted(root.glob("*.py")):
        if path.name.startswith("_") or (directory is None and path.stem in _BUILTIN_MODULES):
            continue
        resolved = str(path.resolve())
        if resolved in _discovered and directory is not None:
            continue
        before = set(_registry)
        module_name = f"_sd_evolve_algorithm_{path.stem}_{abs(hash(resolved))}"
        try:
            spec = importlib.util.spec_from_file_location(module_name, path)
            if spec is None or spec.loader is None:
                continue
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
        except Exception:
            _log.warning("could not load algorithm module %s", path.name, exc_info=True)
            continue
        finally:
            _discovered.add(resolved)
        added.extend(sorted(set(_registry) - before))
    return added


def names() -> list[str]:
    ensure_loaded()
    return list(_registry)


def aliases() -> dict[str, str]:
    ensure_loaded()
    return dict(_aliases)


def choices() -> list[tuple[str, str]]:
    return [(spec.name, spec.label) for spec in _registry.values()]


def infos() -> list[dict]:
    """Describe registered algorithms for the Evolve panel."""
    ensure_loaded()
    return [
        {
            "name": spec.name,
            "label": spec.label,
            "description": spec.description,
            "quietTokens": spec.quiet_tokens,
            "extendedTokens": spec.extended_tokens,
            "aliases": list(spec.aliases),
        }
        for spec in _registry.values()
    ]


def get(name: str) -> Algorithm:
    ensure_loaded()
    canonical = canonical_name(name)
    if canonical is None:
        available = "、".join(names())
        raise UnsupportedAlgorithm(
            f"未知算法 {name}。可用算法：{available}。未创建或启动实验。"
        )
    return _registry[canonical]


def is_registered(name: str) -> bool:
    ensure_loaded()
    return canonical_name(name) is not None


def canonical(name: str) -> str | None:
    ensure_loaded()
    return canonical_name(name)


def load(name: str) -> type:
    spec = get(name)
    engine = spec.loader()
    if not isinstance(engine, type):
        raise AlgorithmError(f"算法 {spec.name} 的引擎加载器未返回类型")
    return engine


def label(name: str) -> str:
    return get(name).label


def display(name: str) -> str:
    """Label for a known algorithm, raw name for an unknown stored value."""
    ensure_loaded()
    canonical = canonical_name(name)
    if canonical is None:
        return str(name or "PUCT")
    return _registry[canonical].label


def labels() -> list[str]:
    return [spec.label for spec in _registry.values()]


def method(name: str) -> str:
    return get(name).method


def tokens(name: str, *, extended: bool = False) -> int:
    spec = get(name)
    return spec.extended_tokens if extended else spec.quiet_tokens


def from_method(value: str) -> str | None:
    """Canonical algorithm name for a legacy job ``method`` value."""
    ensure_loaded()
    key = str(value or "").strip().lower()
    for spec in _registry.values():
        if key in (spec.method, spec.name) or key in spec.aliases:
            return spec.name
    return None


def label_for_method(value: str, default: str | None = None) -> str:
    name = from_method(value)
    if name is not None:
        return _registry[name].label
    if default is not None:
        return default
    return str(value or "").upper()
