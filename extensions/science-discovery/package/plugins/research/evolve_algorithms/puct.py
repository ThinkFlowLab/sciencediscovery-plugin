"""Built-in PUCT algorithm registration (kept lazy until load)."""

from . import Algorithm, register


def _engine():
    from ..sciencediscovery_evolve.puct_engine import PuctEngine

    return PuctEngine


register(Algorithm(
    name="puct",
    label="PUCT",
    method="puct",
    loader=_engine,
    aliases=("era",),
    quiet_tokens=16_000,
    extended_tokens=96_000,
    description="PUCT 树搜索（原版 era 别名兼容）",
))
