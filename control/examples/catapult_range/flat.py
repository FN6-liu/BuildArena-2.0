"""Run the catapult search on the independent native Superflat level."""

from dataclasses import replace
from functools import partial
from pathlib import Path

from .template import TEMPLATE as ORIGINAL, evaluate


LEVEL = Path(__file__).resolve().parents[2] / "flat_level" / "BuildArenaSuperflat.blv"
TEMPLATE = replace(ORIGINAL, key="catapult_range/native-superflat-v1",
                   evaluate=partial(evaluate, native_level=LEVEL))
