"""A small dispatch model: can this fleet meet this demand in this weather?

It steps through time once, with no knowledge of what comes next:

1. Take wind, solar and must-run plant. Anything over demand charges storage, then is thrown away.
2. If that isn't enough, run plant, then imports, then storage, each within its limits.
3. Whatever is still missing is recorded as demand unmet.

Before that, flexible demand moves load from peaks to troughs inside fixed blocks of time (48 hours in
Grid Sim's settings). Those are Grid Sim's rules, so its settings give its published result exactly:
see check_grid_sim() in the notebook. No code is copied from it.

Storage rules
* "surplus": storage charges only from surplus wind, solar and must-run plant
* "top_up":  it also charges from plant with capacity to spare

The model leaves out the grid's wires, plant breakdowns (availability is an average), start-up times and
costs. All power is in GW and all stored energy in GWh.
"""
from dataclasses import dataclass, field, replace
from math import sqrt
from typing import List

import numpy as np


@dataclass(frozen=True)
class Store:
    name: str
    power: float
    energy: float
    efficiency: float       # round trip, split evenly between charging and discharging


@dataclass(frozen=True)
class Settings:
    must_run: float = 0.0           # always on
    plant: float = 0.0              # runs when needed, on top of must_run; already multiplied by availability
    imports: float = 0.0            # the most the cables deliver in a shortage
    stores: List[Store] = field(default_factory=list)
    flexible: float = 0.0           # the most demand that can be moved out of any one step
    flexible_hours: int = 48        # demand moves only inside blocks this long
    storage_rule: str = "surplus"

    def but(self, **changes):
        return replace(self, **changes)


def shift(demand, limit, block):
    """Move demand from peaks to troughs inside each block: cut peaks by up to `limit`, fill up to a level."""
    d = np.asarray(demand, dtype="float64")
    if limit <= 0:
        return d.copy()
    out = np.empty_like(d)
    for a in range(0, len(d), block):
        x = d[a:a + block]
        low, high = x.min(), x.max()
        for _ in range(60):         # halve the range until the energy moved out equals the energy moved in
            level = (low + high) / 2
            gap = x - level
            if np.where(gap > 0, np.minimum(limit, gap), gap).sum() > 0:
                low = level
            else:
                high = level
        level = (low + high) / 2
        gap = x - level
        out[a:a + block] = np.where(gap > 0, x - np.minimum(limit, gap), level)
    return out


def run(demand, renewables, s, step=0.5, detail=False):
    """Demand and renewables in GW, `step` hours apart. Returns demand unmet in each step.

    With detail=True, returns a dict of arrays that add up in every step:
    renewables + must_run + plant + imports + discharge + unmet = demand + charge + thrown_away
    """
    if s.storage_rule not in ("surplus", "top_up"):
        raise ValueError(f"unknown storage rule: {s.storage_rule}")
    moved = shift(demand, s.flexible, int(round(s.flexible_hours / step)))
    need = (moved - np.asarray(renewables, dtype="float64") - s.must_run).tolist()
    top_up, plant, imports = s.storage_rule == "top_up", s.plant, s.imports
    names = [x.name for x in s.stores]
    power = [x.power for x in s.stores]
    size = [x.energy for x in s.stores]
    root = [sqrt(x.efficiency) for x in s.stores]
    held = list(size)               # full at the start, as in Grid Sim
    each = range(len(names))
    unmet = np.zeros(len(need))
    log = {k: np.zeros(len(need)) for k in ("plant", "imports", "discharge", "charge", "stored")} if detail else None

    for i, x in enumerate(need):
        used = bought = out = into = 0.0
        if x <= 0:
            spare = -x + (plant if top_up else 0.0)
            free = -x
        else:
            used = x if x < plant else plant
            x -= used
            spare, free = (plant - used if top_up else 0.0), 0.0
            if x > 0:
                bought = x if x < imports else imports
                x -= bought
                for k in each:
                    if x <= 0:
                        break
                    g = min(x, power[k], held[k] * root[k] / step)
                    held[k] -= g / root[k] * step
                    x -= g
                    out += g
                if x > 0:
                    unmet[i] = x
        if spare > 0:
            for k in each:
                c = min(spare, power[k], (size[k] - held[k]) / root[k] / step)
                if c > 0:
                    held[k] += c * root[k] * step
                    spare -= c
                    into += c
            if into > free:
                used += into - free         # the part of charging that plant supplied
        if detail:
            log["plant"][i], log["imports"][i], log["discharge"][i] = used, bought, out
            log["charge"][i], log["stored"][i] = into, sum(held)
    if not detail:
        return unmet
    log.update(demand=moved, renewables=np.asarray(renewables, dtype="float64"), unmet=unmet)
    log["must_run"] = np.full(len(need), s.must_run)
    log["thrown_away"] = (log["renewables"] + log["must_run"] + log["plant"] + log["imports"] + log["discharge"]
                          + unmet - moved - log["charge"])
    return log


def hours_short(unmet, step=0.5, threshold=1e-6):
    return float((np.asarray(unmet) > threshold).sum() * step)


def balance_error(log):
    """The most that power is conjured up in any step. Supply can't be thrown away in a step that is short."""
    waste = log["thrown_away"]
    return float(max(-waste.min(), waste[log["unmet"] > 1e-6].max(initial=0.0)))
