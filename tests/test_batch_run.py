"""Regression coverage for routing, merging, and independent result projection."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "control"))
sys.path.insert(0, str(REPO_ROOT))

from besiege_cli.batch_machine import assemble_batch
from besiege_cli.batch_queue import BatchRequest, coordinate_run
from besiege_cli.batch_run import PHYSICS_STEP_SECONDS, _batch_timeline, _split_telemetry


SOURCE = """<Machine name="Sample" bsgVersion="1">
  <Global><Position x="0" y="1" z="0"/><Rotation x="0" y="0" z="0" w="1"/></Global>
  <Data/><Blocks>
    <Block id="0" guid="830aed67-8cb8-4156-8d30-f19729f1cbf3">
      <Transform><Position x="0" y="0" z="0"/><Rotation x="0" y="0" z="0" w="1"/>
      <Scale x="1" y="1" z="1"/></Transform><Data/>
    </Block>
  </Blocks>
</Machine>"""
ORIGINAL = "830aed67-8cb8-4156-8d30-f19729f1cbf3"


class BatchRunTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=REPO_ROOT)
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.bsg = self.path / "sample.bsg"
        self.bsg.write_text(SOURCE, encoding="utf-8")

    def test_spatial_remapping_and_separate_telemetry(self):
        combined = self.path / "combined.bsg"
        placements = assemble_batch([self.bsg, self.bsg], combined, spacing=10)
        blocks = ET.parse(combined).findall("./Blocks/Block")
        self.assertEqual(len({b.attrib["guid"] for b in blocks}), 2)
        self.assertEqual(placements[1].block_index_map, {0: 1})
        self.assertEqual(self.bsg.read_text(encoding="utf-8"), SOURCE)
        members = []
        trajectory = self.path / "combined.csv"
        with trajectory.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["simulation_time", "block_guid", "x", "y", "z", "machine_integrity", "alive_block_count"])
            for index, placement in enumerate(placements):
                output = self.path / str(index)
                output.mkdir()
                args = argparse.Namespace(run_dir=str(output), no_recorder=False)
                members.append(BatchRequest(str(index), args, 0, self.path))
                x, y, z = placement.offset
                writer.writerow([1, placement.guid_map[ORIGINAL], x + index, y, z, 0.5, 2])
                writer.writerow([2, placement.guid_map[ORIGINAL], x + index, y, z, 0.5, 2])
        _split_telemetry(trajectory, members, placements, {"0": 1.5})
        for index, member in enumerate(members):
            with (Path(member.args.run_dir) / "telemetry.csv").open(newline="", encoding="utf-8") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), index + 1)
            self.assertEqual(rows[0]["block_guid"], ORIGINAL)
            self.assertEqual(float(rows[0]["x"]), index)
            self.assertEqual(rows[0]["machine_integrity"], "")

    def test_short_timeline_releases_on_later_physics_step(self):
        placements = assemble_batch([self.bsg, self.bsg], self.path / "combined.bsg", spacing=10)
        event = {"block_guid": ORIGINAL, "channel": "ForwardKey", "time": 0.031, "value": 1.0}
        prepared = [(self.bsg, [event]), (self.bsg, [{**event, "time": 1.0, "value": 0.0}])]
        combined = _batch_timeline(self.path, prepared, placements, pre_hold=0.3, post_hold=0.1)
        events = json.loads(combined.read_text(encoding="utf-8"))["events"]
        first = [item for item in events if item["block_guid"] == placements[0].guid_map[ORIGINAL]]
        self.assertEqual([item["value"] for item in first], [1.0, 0.0])
        self.assertAlmostEqual(first[1]["time"] - first[0]["time"], PHYSICS_STEP_SECONDS)
        self.assertAlmostEqual(events[-1]["time"], 1.4)

    def test_full_queue_returns_each_members_exit_code(self):
        def execute(members, batch_dir):
            self.assertEqual(len(members), 2)
            return {member.request_id: member.args.code for member in members}

        def submit(code):
            return coordinate_run(
                argparse.Namespace(run_dir=str(self.path / f"run-{code}"), code=code), execute,
                queue_dir=self.path / "queue", batch_size=2, max_wait=3,
            )

        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertEqual(list(executor.map(submit, [0, 7])), [0, 7])
        receipts = [
            json.loads((self.path / f"run-{code}" / "batch_result.json").read_text(encoding="utf-8"))
            for code in (0, 7)
        ]
        self.assertEqual(receipts[0]["batch_id"], receipts[1]["batch_id"])
        self.assertNotEqual(receipts[0]["request_id"], receipts[1]["request_id"])
