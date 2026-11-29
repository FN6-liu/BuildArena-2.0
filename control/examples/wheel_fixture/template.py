"""Offline fixture acceptance: wheel spacing and duration of a drive command."""

import json
from math import dist
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5
import xml.etree.ElementTree as ET

from buildarena.build import Machine
from buildarena.search import BuildRejected, Evaluation, Parameter, Template


def build(design, folder: Path):
    machine = Machine(name="wheel_fixture", save_dir=str(folder), write_full_history=False)
    offset = design["hub_offset"]
    ops = [{"op": "start", "params": {}}]
    for block_id, face, sign in [(2, "f0", 1), (3, "f1", -1)]:
        ops.append({"op": "attach_block_to", "params": {
            "base_block": 1, "face": face, "new_block": "Wheel"}})
        ops.append({"op": "shift_block", "params": {
            "block_id": block_id, "shift_real": [sign * offset, 0, 0]}})
    (folder / "machine.json").write_text(json.dumps(ops, indent=2), encoding="utf-8")
    machine.rebuild_from_history(ops)
    if len(machine.operation_history) != len(ops) or machine.num_blocks != 3:
        raise BuildRejected("Wheel fixture assembly rejected an operation")
    for build_id, block in machine.blocks.items():
        block.guid = str(uuid5(NAMESPACE_URL, f"wheel_fixture/v1/{build_id}"))
    bsg = folder / "machine.bsg"
    bsg.write_text(machine.to_xml(), encoding="utf-8")
    return bsg


def control(params, machine, folder):
    wheels = ET.parse(machine).findall(".//Blocks/Block[@id='2']")
    events = [{"time": t, "block_guid": w.attrib["guid"], "channel": "ForwardKey", "value": v}
              for t, v in [(0.0, 1.0), (params["pulse_s"], 0.0)] for w in wheels]
    path = folder / "timeline.json"
    path.write_text(json.dumps({"schema": "buildarena.control_timeline.v2", "events": events},
                               indent=2), encoding="utf-8")
    return path


def evaluate(machine, controller, folder):
    wheels = ET.parse(machine).findall(".//Blocks/Block[@id='2']")
    positions = [w.find("Transform/Position").attrib for w in wheels]
    a, b = [[float(pos[axis]) for axis in "xyz"] for pos in positions]
    width = dist(a, b)
    events = json.loads(controller.read_text(encoding="utf-8"))["events"]
    duration = events[-1]["time"] - events[0]["time"]
    # Fixed acceptance targets expressed in game length units and seconds.
    return Evaluation(-abs(width - 1.4) - abs(duration - 0.75),
                      {"hub_spacing": width, "pulse_s": duration})


TEMPLATE = Template(
    key="wheel_fixture/v1",
    space={
        "design.hub_offset": Parameter.grid(0.0, 0.2, 0.05, 0.0, "两个轮毂各向外偏移的距离"),
        "control.pulse_s": Parameter.grid(0.25, 1.0, 0.25, 0.5, "驱动指令持续时间，秒"),
    },
    build=build, control=control, evaluate=evaluate,
)
