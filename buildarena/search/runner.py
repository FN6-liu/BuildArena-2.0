"""Bridge a search template's evaluator to the existing Besiege CLI."""

import os
from pathlib import Path
import subprocess
import sys

from buildarena.paths import PROJECT_ROOT
from . import RunFailed, _simulation_width


def simulate(machine: Path, controller: Path, folder: Path, *, sandbox: str,
             options=(), env=None) -> Path:
    """Run the original CLI once and return the directory to read telemetry from."""
    run_dir = folder.resolve() / "simulation"
    run_dir.mkdir()
    child_env = {**os.environ, **(env or {})}
    child_env["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(PROJECT_ROOT), child_env.get("PYTHONPATH")]))
    width = _simulation_width.get()
    batch_args = ["--batch-size", str(width)]
    if width > 1:
        # Settings may split requests into separate groups, or a peer may fail
        # before enqueueing. A finite wait lets those groups run undersized.
        batch_args.extend(["--batch-max-wait", child_env.get("BUILDARENA_BATCH_MAX_WAIT") or "10"])
        for name in env or {}:
            batch_args.extend(["--batch-env", name])
    command = [sys.executable, "-m", "besiege_cli", "run",
               "--bsg", str(machine.resolve()), "--controller", str(controller.resolve()),
               "--sandbox", sandbox, "--run-dir", str(run_dir), *batch_args, *options]
    with (run_dir / "cli.log").open("w", encoding="utf-8") as log:
        result = subprocess.run(command, cwd=PROJECT_ROOT / "control", env=child_env,
                                stdout=log, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RunFailed(f"besiege_cli exited with {result.returncode}, see {run_dir / 'cli.log'}")
    return run_dir
