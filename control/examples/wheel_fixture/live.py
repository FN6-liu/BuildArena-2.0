"""Measure the two hubs in game one second after starting the wheel fixture."""

import csv
from dataclasses import replace
from math import dist
import xml.etree.ElementTree as ET

from buildarena.search import Evaluation, RunFailed
from buildarena.search.runner import simulate
from .template import TEMPLATE as OFFLINE_TEMPLATE


def evaluate(machine, controller, folder):
    directory = simulate(machine, controller, folder, sandbox="BARREN EXPANSE",
                         options=["--reload-sandbox", "--pre-controller-hold", "0",
                                  "--post-completion-hold", "2"])
    trajectory = directory / "telemetry.csv"
    if not trajectory.is_file():
        raise RunFailed(f"Missing trajectory: {trajectory}")
    wheels = {b.attrib["guid"].lower() for b in ET.parse(machine).findall(".//Blocks/Block[@id='2']")}
    tick = None
    positions = {}
    with trajectory.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            current = float(row["simulation_time"])
            guid = row["block_guid"].lower()
            if current < 1 or guid not in wheels:
                continue
            if tick != current:
                tick = current
                positions.clear()
            positions[guid] = tuple(float(row[axis]) for axis in ("x", "y", "z"))
            if len(positions) == 2:
                width = dist(*positions.values())
                return Evaluation(-abs(width - 1.4), {"hub_spacing": width, "time_s": current})
    raise RunFailed("No common physics sample for both wheels after one second")


TEMPLATE = replace(OFFLINE_TEMPLATE, key="wheel_fixture/live-v1", evaluate=evaluate)
