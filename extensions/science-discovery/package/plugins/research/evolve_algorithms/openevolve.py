"""Built-in OpenEvolve algorithm registration (kept lazy until load)."""

from . import Algorithm, register


def _engine():
    from ..sciencediscovery_evolve.openevolve_engine import OpenEvolveEngine

    return OpenEvolveEngine


register(Algorithm(
    name="openevolve",
    label="OpenEvolve",
    method="open",
    loader=_engine,
    quiet_tokens=16_000,
    extended_tokens=128_000,
    description="OpenEvolve 岛屿归档搜索",
))
