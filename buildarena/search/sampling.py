"""Finite parameter spaces and seeded, policy-directed candidate generation."""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
import math
from random import Random

Scalar = str | int | float | bool


@dataclass(frozen=True)
class Parameter:
    values: tuple[Scalar, ...]
    default: Scalar
    description: str
    ordered: bool = False

    def __post_init__(self):
        object.__setattr__(self, "values", tuple(self.values))
        if not self.values or not self.description.strip():
            raise ValueError("A parameter needs values and a description")
        for value in (*self.values, self.default):
            if type(value) not in (str, bool, int, float):
                raise ValueError("Parameter values must be JSON scalars")
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("Parameter values must be finite")
        if len(set(self.values)) != len(self.values):
            raise ValueError("Parameter values must be distinct")
        if not any(type(v) is type(self.default) and v == self.default for v in self.values):
            raise ValueError("Default must match a declared value and type")

    @classmethod
    def grid(cls, low, high, step, default, description):
        """Inclusive decimal grid. The endpoints must be a whole number of steps apart."""
        lo, hi, delta = (Decimal(str(v)) for v in (low, high, step))
        if not all(v.is_finite() for v in (lo, hi, delta)) or delta <= 0 or hi < lo:
            raise ValueError("Expected finite low <= high and positive step")
        count, remainder = divmod(hi - lo, delta)
        if remainder:
            raise ValueError("high must lie on the grid")
        cast = int if all(type(v) is int for v in (low, high, step)) else float
        values = tuple(cast(lo + delta * i) for i in range(int(count) + 1))
        if default not in values or type(default) not in (int, float):
            raise ValueError("Default must lie on the grid")
        return cls(values, cast(default), description, ordered=True)


def resolve_policy(raw, space, trials):
    if not isinstance(raw, Mapping):
        raise ValueError("Policy must be a JSON object")
    op = raw.get("operator")
    extra = {"sweep_neighbors": {"steps"}, "sample_neighborhood": {"radius"},
             "sample_global": set(), "repeat": set()}
    if not isinstance(op, str) or op not in extra:
        raise ValueError(f"Unknown operator: {op!r}")
    unknown = set(raw) - {"operator", "vary", "anchor", "reason"} - extra[op]
    if unknown:
        raise ValueError(f"Unknown policy fields: {sorted(unknown)}")
    names = raw.get("vary", list(space))
    if (not isinstance(names, list) or not names
            or any(not isinstance(n, str) or n not in space for n in names)
            or len(set(names)) != len(names)):
        raise ValueError(f"vary must list distinct declared names from {list(space)}")
    anchor = raw.get("anchor", "best_valid")
    if op == "repeat" and ("vary" in raw or type(anchor) is not int):
        raise ValueError("repeat requires a trial number and no vary field")
    if type(anchor) is int and 1 <= anchor <= len(trials):
        base = trials[anchor - 1]["params"].copy()
    elif anchor in ("best_valid", "default"):
        base = {k: p.default for k, p in space.items()}
        valid = [t for t in trials if t["status"] == "ok"]
        if anchor == "best_valid" and valid:
            base = max(valid, key=lambda t: t["score"])["params"].copy()
    else:
        raise ValueError("anchor must be default, best_valid or an existing trial number")
    rule = dict(operator=op, anchor=anchor, reason=raw.get("reason", ""))
    if op != "repeat":
        rule["vary"] = list(names)
    if not isinstance(rule["reason"], str):
        raise ValueError("reason must be a string")
    if op == "sweep_neighbors":
        if len(names) != 1:
            raise ValueError("sweep_neighbors takes one parameter")
        if space[names[0]].ordered:
            steps = raw.get("steps", [-1, 1])
            if not isinstance(steps, list) or not steps or any(type(s) is not int or s == 0 for s in steps):
                raise ValueError("steps must be a non-empty list of nonzero integer offsets")
            rule["steps"] = list(dict.fromkeys(steps))
        elif "steps" in raw:
            raise ValueError("steps only applies to ordered parameters")
    elif op == "sample_neighborhood":
        radius = raw.get("radius", 0.2)
        if type(radius) not in (int, float) or not 0 < radius <= 1:
            raise ValueError("radius must be in (0, 1]")
        rule["radius"] = radius
    return rule, base


def _random_points(domains: Sequence[Sequence], rng: Random) -> Iterator[list]:
    # Shuffle flat indices lazily. Even a large Cartesian product fits in memory.
    remaining = math.prod(len(d) for d in domains)
    swaps = {}
    while remaining:
        pick = rng.randrange(remaining)
        index = swaps.get(pick, pick)
        remaining -= 1
        last = swaps.pop(remaining, remaining)
        if pick != remaining:
            swaps[pick] = last
        point = []
        for domain in domains:
            index, offset = divmod(index, len(domain))
            point.append(domain[offset])
        yield point


def candidates(rule, space, base, rng):
    if rule["operator"] == "repeat":
        yield base.copy()
        return
    names = rule["vary"]
    if rule["operator"] == "sweep_neighbors":
        name = names[0]
        param = space[name]
        center = param.values.index(base[name])
        if param.ordered:
            indices = (center + step for step in rule["steps"])
        else:
            indices = (i for i in range(len(param.values)) if i != center)
        for i in indices:
            if 0 <= i < len(param.values):
                yield {**base, name: param.values[i]}
        return

    domains = []
    for name in names:
        param = space[name]
        domain = param.values
        if rule["operator"] == "sample_neighborhood" and param.ordered:
            center = domain.index(base[name])
            width = math.floor((len(domain) - 1) * rule["radius"] + 1e-12)
            domain = domain[max(0, center - width):center + width + 1]
        domains.append(domain)
    for point in _random_points(domains, rng):
        yield {**base, **dict(zip(names, point))}
