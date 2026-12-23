"""Load only the selected backend, including dependencies deferred until search."""

import json
from pathlib import Path
import re

VERSION = json.loads(
    Path(__file__).with_name("manifest.json").read_text(encoding="utf-8")
)["package"]["version"]


from . import evolve_algorithms as algorithms

UnsupportedAlgorithm = algorithms.UnsupportedAlgorithm


def load(algorithm):
    Engine = algorithms.load(algorithm)
    # These imports are normally deferred until generation of the first node.
    from .engine_lib.agentdescent.agents import Usage
    from .engine_lib.agentdescent.evolution import evolve
    from .engine_lib.agentdescent.async_evolve import async_evolve
    from .engine_lib.agentdescent.staleness import get_policy

    return Engine


def names():
    return algorithms.names()


def label(name):
    return algorithms.label(name)


def method(name):
    return algorithms.method(name)


def extended(name):
    return algorithms.tokens(name, extended=True)


def quiet(name):
    return algorithms.tokens(name, extended=False)


def diagnosis(exc):
    name = getattr(exc, "name", None)
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[a-zA-Z0-9._-]{1,140}", name)
        or re.search(r"sk-[\w-]{12,}", name)
    ):
        name = "未知模块"
    action = (
        "请重新安装完整插件并重启 WorkSwarm"
        if any(
            p in name.split(".")
            for p in (
                "agentdescent",
                "engine_lib",
                "research",
                "sciencediscovery_evolve",
            )
        )
        else "请检查 WorkSwarm 的 Python 运行环境并重启"
    )
    return f"SD {VERSION} · 缺少模块 {name}。{action}，然后发送「重试」。"
