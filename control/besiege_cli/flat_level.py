"""Load the static ground of a flat-only BLV into a regular sandbox run."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import math
from pathlib import Path
import time
import xml.etree.ElementTree as ET

from controller_sdk.protocol import (
    FLAT_LEVEL_RECEIPT_FILE, FLAT_LEVEL_SCHEMA, atomic_write_json,
)

MOD_NAME = "BuildArenaFlatLevel"
MOD_DATA = f"{MOD_NAME}_1f613b63-3feb-4fad-9627-7805f028f3d0"


@dataclass(frozen=True)
class FlatLevel:
    x: float
    z: float
    ground_y: float
    width: float
    depth: float
    thickness: float
    source: str
    source_sha256: str

    def check_spawn(self, bsg: Path) -> None:
        from .batch_machine import _source

        for x, _, z in _source(bsg).world_centers:
            if abs(x - self.x) >= self.width / 2 or abs(z - self.z) >= self.depth / 2:
                raise ValueError(f"A block in {bsg.name} starts outside the flat level.")


def load_flat_level(path: str | Path, *, native: bool = False) -> FlatLevel:
    source = Path(path).resolve(strict=True)
    raw = source.read_bytes()
    try:
        root = ET.fromstring(raw)
        if source.suffix.lower() != ".blv" or root.tag != "Level":
            raise ValueError("expected a .blv Level")
        if sorted(e.tag for e in root) != ["LevelSettings", "Objects"]:
            raise ValueError("expected LevelSettings and Objects")
        settings = root.find("LevelSettings")
        if native:
            if (settings.get("Environment") != "None" or settings.get("UseVoting") != "False"
                    or any(e.tag != "DisableBounds" for e in settings)):
                raise ValueError("expected a blank environment without voting or other level rules")
        elif (settings.get("Environment") != "Barren" or len(settings)
              or set(settings.attrib) - {"EditorVersion", "Environment"}):
            raise ValueError("expected the Barren environment with default settings")
        objects = list(root.find("Objects"))
        if len(objects) != 1 or objects[0].tag != "Object" or objects[0].get("Prefab") != "7000":
            raise ValueError("expected one flat terrain object (Prefab 7000)")
        obj = objects[0]
        if sorted(e.tag for e in obj) not in (["Data", "Position", "Scale"],
                                               ["Data", "Position", "Rotation", "Scale"]):
            raise ValueError("expected Position, Scale, Data and optional identity Rotation")
        pos = obj.find("Position")
        scale = obj.find("Scale")
        x, y, z = (float(pos.attrib[axis]) for axis in "xyz")
        width, thickness, depth = (float(scale.attrib[axis]) for axis in "xyz")
        values = (x, y, z, width, thickness, depth, y + thickness)
        if not all(math.isfinite(n) for n in values) or min(width, thickness, depth) <= 0:
            raise ValueError("positions must be finite and dimensions must be positive and finite")
        rotation = obj.find("Rotation")
        if rotation is not None and tuple(float(rotation.attrib[axis]) for axis in "xyzw") not in (
            (0, 0, 0, 1), (0, 0, 0, -1),
        ):
            raise ValueError("the platform must be horizontal and axis-aligned")
        fields = [(e.tag, e.get("key"), e.text or "") for e in obj.find("Data")]
        physics_off = ("Boolean", "bmt-lel-enable-physics", "False")
        if fields.count(physics_off) != 1 or any(
            entry != physics_off and entry[:2] != ("String", "bmt-lel-name") for entry in fields
        ):
            raise ValueError("the platform must have physics disabled and no other behavior")
    except (ET.ParseError, KeyError, ValueError) as exc:
        raise ValueError(f"Unsupported flat level {source}: {exc}") from exc
    return FlatLevel(x, z, y + thickness, width, depth, thickness, str(source), sha256(raw).hexdigest())


class FlatLevelSession:
    def __init__(self, besiege_data: Path):
        self.mods = besiege_data / "Mods"
        self.request = self.mods / "Data" / MOD_DATA / "flat_level_request.json"
        self.status = self.request.with_name("flat_level_status.json")
        self.run_id = None

    def clear_request(self) -> bool:
        try:
            self.request.unlink()
        except FileNotFoundError:
            return False
        return True

    def activate(self, level: FlatLevel, run_id: str, run_dir: Path, *, timeout: float) -> None:
        if not (self.mods / MOD_NAME / f"{MOD_NAME}.dll").is_file():
            raise ValueError(f"Install the {MOD_NAME} bridge in {self.mods / MOD_NAME} first.")
        message = {"schema": FLAT_LEVEL_SCHEMA, "run_id": run_id, **asdict(level)}
        atomic_write_json(self.request, message)
        self.run_id = run_id
        state = self.wait_state(run_id, {"ready", "error"}, timeout)
        if state is None:
            raise TimeoutError(f"{MOD_NAME} did not acknowledge run {run_id}. Check that it is enabled.")
        if state["state"] == "error":
            raise RuntimeError(f"{MOD_NAME}: {state.get('error', 'could not activate platform')}")
        atomic_write_json(run_dir / FLAT_LEVEL_RECEIPT_FILE, message)

    def close(self) -> None:
        if self.run_id is not None:
            self.clear_request()
            self.wait_state(self.run_id, {"cleared"}, 2)

    def wait_state(self, run_id: str, states: set[str], timeout: float) -> dict | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                state = json.loads(self.status.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
            else:
                if (isinstance(state, dict) and state.get("schema") == FLAT_LEVEL_SCHEMA
                        and state.get("run_id") == run_id
                        and state.get("state") in states):
                    return state
            time.sleep(0.1)
        return None
