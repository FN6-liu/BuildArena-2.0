"""Drive the game's own local level editor and machine simulation."""

from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import time
from uuid import uuid4

from controller_sdk.protocol import FLAT_LEVEL_RECEIPT_FILE, FLAT_LEVEL_SCHEMA, atomic_write_json

from .flat_level import FlatLevel, MOD_DATA, MOD_NAME
from .orchestrator import BesiegeOrchestrator
from .session import ensure_sandbox

NATIVE_SCENE = "MasterSceneMultiplayer"
SCHEMA = "buildarena.native_level.v1"


class NativeLevelSession:
    def __init__(self, besiege_data: Path, level: FlatLevel, *, timeout: float):
        directory = besiege_data / "Mods"
        if not (directory / MOD_NAME / f"{MOD_NAME}.dll").is_file():
            raise ValueError(f"Install the {MOD_NAME} bridge in {directory / MOD_NAME} first.")
        self.request = directory / "Data" / MOD_DATA / "native_level_request.json"
        self.reply = self.request.with_name("native_level_status.json")
        self.level = level
        self.name = Path(level.source).stem
        self.timeout = timeout

    def load(self, orchestrator: BesiegeOrchestrator, run_id: str, run_dir: Path) -> None:
        raw = Path(self.level.source).read_bytes()
        if sha256(raw).hexdigest() != self.level.source_sha256:
            raise ValueError(f"The level changed before it could be loaded: {self.level.source}")
        state = orchestrator.read_state()
        if state.get("simulating"):
            raise RuntimeError("Stop the current simulation before loading a custom level.")
        if state.get("scene") != NATIVE_SCENE:
            ensure_sandbox(orchestrator=orchestrator, timeout=self.timeout, level="TITLE SCREEN")
            self.command("enter")
            orchestrator.wait_for_scene(expected_scene=NATIVE_SCENE, timeout=self.timeout)
        status = self.command("load", level_xml=raw.decode("utf-8-sig"))
        if (status.get("scene"), status.get("level_name"), status.get("environment")) != (
            NATIVE_SCENE, self.name, "None"
        ):
            raise RuntimeError(f"The game did not confirm loading {self.name!r}.")
        atomic_write_json(run_dir / FLAT_LEVEL_RECEIPT_FILE, {
            "schema": FLAT_LEVEL_SCHEMA, "run_id": run_id, **asdict(self.level),
            "mode": "native", "scene": NATIVE_SCENE, "level_name": self.name, "environment": "None",
        })

    def command(self, action: str, **fields) -> dict:
        token = uuid4().hex
        atomic_write_json(self.request, {
            "schema": SCHEMA, "token": token, "action": action, "level_name": self.name, **fields,
        })
        try:
            deadline = time.monotonic() + self.timeout
            while time.monotonic() < deadline:
                try:
                    status = json.loads(self.reply.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    pass
                else:
                    if isinstance(status, dict) and status.get("schema") == SCHEMA and status.get("token") == token:
                        if status.get("state") == "ok":
                            return status
                        raise RuntimeError(f"Native level {action}: {status.get('error')}")
                time.sleep(0.1)
            raise TimeoutError(f"The level bridge did not acknowledge {action!r}. Check that it is enabled.")
        finally:
            self.request.unlink(missing_ok=True)
