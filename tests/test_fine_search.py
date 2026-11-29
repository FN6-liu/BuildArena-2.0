import argparse
from dataclasses import replace
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

from buildarena.search import BuildRejected, Evaluation, Parameter, RunFailed, Template, run_batch, run_search
from buildarena.search.runner import simulate


def fixture():
    def build(design, folder):
        return design["width"]

    def control(params, machine, folder):
        return params["mode"]

    def evaluate(width, mode, folder):
        return Evaluation(-abs(2 - width) + (mode == "fast"), {"mode": mode})

    return Template("test/v1", {
        "design.width": Parameter.grid(0, 4, 1, 2, "width"),
        "control.mode": Parameter(("slow", "fast"), "slow", "operating mode"),
    }, build, control, evaluate)


class FineSearchTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.template = fixture()

    def batch(self, **kwargs):
        return run_batch(self.template, self.out, budget=20, **kwargs)

    def test_named_sweep_resume_clips_and_freezes(self):
        sweep = {"operator": "sweep_neighbors", "anchor": "default",
                 "vary": ["design.width"], "steps": [-4, -1, 1, 3]}
        first = self.batch(policy=sweep, batch_size=2)
        second = self.batch()
        self.assertEqual(first["added"], 2)
        self.assertEqual(second["added"], 1)
        self.assertEqual(second["stop"], "scope_exhausted")
        self.assertEqual([t["params"]["design.width"] for t in second["trials"]], [2, 1, 3])
        self.assertTrue(all(t["metrics"]["mode"] == "slow" for t in second["trials"]))
        self.assertEqual(self.batch()["added"], 0)
        repeated = self.batch(policy={"operator": "repeat", "anchor": 1})
        self.assertEqual(repeated["trials"][0]["params"], repeated["trials"][-1]["params"])
        self.assertEqual(self.batch()["added"], 0)

    def test_agent_callback_and_categorical_sweep(self):
        self.batch(batch_size=1)
        advisor = Mock(return_value={"operator": "sweep_neighbors", "vary": ["control.mode"]})
        result = self.batch(should_consult=lambda ctx: len(ctx["trials"]) == 1, suggest=advisor)
        advisor.assert_called_once()
        self.assertEqual(advisor.call_args.args[0]["best"]["score"], 0)
        self.assertEqual(result["best"]["params"], {"control.mode": "fast", "design.width": 2})

    def test_chat_wait_resume_and_reject_stale_or_invalid_replies(self):
        first = self.batch(chat=True, batch_size=1)
        self.assertEqual(first["stop"], "awaiting_advice")
        pending = first["advice_request"]
        request = json.loads((self.out / pending["file"]).read_text(encoding="utf-8"))
        self.assertEqual(request["best"]["id"], 1)
        self.assertEqual(self.batch(chat=True)["added"], 0)
        self.assertEqual(self.batch()["advice_request"], pending)
        reply = dict(request_id=pending["request_id"], policy={"operator": "bad"})
        with self.assertRaises(ValueError):
            self.batch(chat=True, reply=reply)
        reply["policy"] = {"operator": "sweep_neighbors", "vary": ["control.mode"]}
        resumed = self.batch(chat=True, reply=reply)
        self.assertEqual(resumed["added"], 1)
        self.assertEqual(resumed["best"]["params"]["control.mode"], "fast")
        request2 = json.loads((self.out / resumed["advice_request"]["file"]).read_text(encoding="utf-8"))
        self.assertEqual(request2["reason"], "scope_exhausted")
        with self.assertRaisesRegex(ValueError, "pending"):
            self.batch(chat=True, reply=reply)

    def test_chat_custom_trigger_and_terminal_conditions(self):
        first = run_search(self.template, self.out, budget=10, batch_size=1, chat=True,
                           should_consult=lambda ctx: len(ctx["trials"]) >= 3)
        self.assertEqual(len(first["trials"]), 3)
        reply = dict(request_id=first["advice_request"]["request_id"], policy=None)
        done = run_search(self.template, self.out, budget=12, batch_size=2, chat=True,
                          should_consult=lambda ctx: False, reply=reply)
        self.assertEqual(done["stop"], "space_exhausted")
        self.assertEqual(len(done["trials"]), 10)
        self.assertNotIn("advice_request", done)
        with TemporaryDirectory() as other:
            self.assertEqual(run_batch(self.template, other, budget=1, chat=True)["stop"], "budget")

    def test_budget_and_complete_space_without_replacement(self):
        for count in (3, 20):
            result = run_search(self.template, self.out, budget=count, batch_size=2)
            self.assertEqual(len(result["trials"]), min(count, 10))
        self.assertEqual(result["stop"], "scope_exhausted")
        self.assertEqual(len({tuple(sorted(t["params"].items())) for t in result["trials"]}), 10)
        with TemporaryDirectory() as other:
            same = run_search(self.template, other, budget=3, batch_size=2)
            self.assertEqual(same["trials"], result["trials"][:3])

    def test_neighborhood_and_validation_before_build(self):
        for rule in ({"operator": "unknown"}, {"operator": "sample_global", "vary": ["width"]},
                     {"operator": "sample_neighborhood", "radius": -1}):
            with self.assertRaises(ValueError):
                self.batch(policy=rule)
        self.assertFalse((self.out / "trial-00001").exists())
        rule = {"operator": "sample_neighborhood", "radius": 0.25, "vary": ["design.width"]}
        result = self.batch(policy=rule, batch_size=10)
        self.assertEqual({t["params"]["design.width"] for t in result["trials"]}, {1, 2, 3})
        with self.assertRaises(ValueError):
            self.batch(seed=42)

    def test_failures_are_not_scored_and_unexpected_errors_propagate(self):
        for i, (stage, exc, expected) in enumerate([
            ("build", BuildRejected("geometry"), "build_rejected"),
            ("evaluate", RunFailed("no telemetry"), "run_error"),
            ("evaluate", KeyError("bug"), "error"),
        ]):
            folder = self.out / str(i)
            broken = replace(self.template, **{stage: Mock(side_effect=exc)})
            if expected == "error":
                with self.assertRaises(KeyError):
                    run_batch(broken, folder, budget=1)
            else:
                self.assertIsNone(run_batch(broken, folder, budget=1)["best"])
            state = json.loads((folder / "search.json").read_text())
            self.assertEqual(state["trials"][0]["status"], expected)

    def test_interruption_keeps_the_reservation_and_allows_explicit_retry(self):
        stopped = replace(self.template, evaluate=Mock(side_effect=KeyboardInterrupt))
        with self.assertRaises(KeyboardInterrupt):
            run_batch(stopped, self.out, budget=2)
        retry = self.batch(policy={"operator": "repeat", "anchor": 1}, batch_size=1)
        self.assertEqual([t["status"] for t in retry["trials"]], ["interrupted", "ok"])
        self.assertNotEqual(retry["trials"][0]["id"], retry["best"]["id"])

    def test_runner_uses_real_cli_contract_and_reports_failure(self):
        with patch("buildarena.search.runner.subprocess.run", return_value=Mock(returncode=1)) as invoke:
            with self.assertRaises(RunFailed):
                simulate(self.out / "test.bsg", self.out / "test.json", self.out, sandbox="TEST")
        args = invoke.call_args.args[0]
        self.assertEqual(args[1:4], ["-m", "besiege_cli", "run"])
        self.assertEqual(Path(args[args.index("--run-dir") + 1]), self.out / "simulation")

    def test_resume_marks_all_unfinished_members_even_if_last_member_finished(self):
        stopped = replace(self.template, evaluate=Mock(side_effect=KeyboardInterrupt))
        with self.assertRaises(KeyboardInterrupt):
            run_batch(stopped, self.out, budget=3, simulation_batch_size=3)
        path = self.out / "search.json"
        state = json.loads(path.read_text())
        state["trials"][-1].update(status="ok", score=1, metrics={})
        path.write_text(json.dumps(state), encoding="utf-8")
        resumed = run_batch(self.template, self.out, budget=3, simulation_batch_size=3)
        self.assertEqual([t["status"] for t in resumed["trials"]], ["interrupted", "interrupted", "ok"])

    def test_simulation_wave_submits_compatible_members_and_preserves_each_result(self):
        # Enter through the actual search adapter and use the CLI's queue.
        # Only the external game execution is substituted.
        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "control"), *sys.path]):
            from besiege_cli.batch_queue import coordinate_run
        batches = []
        caller = threading.get_ident()

        def build(design, folder):
            self.assertEqual(threading.get_ident(), caller)
            if design["width"] == 1:
                raise BuildRejected("unbuildable")
            return folder / str(design["width"])

        def execute(requests, batch_dir):
            batches.append(len(requests))
            return {r.request_id: int(Path(r.args.bsg).name == "3") for r in requests}

        def submit(command, **kwargs):
            width = int(command[command.index("--batch-size") + 1])
            if width == 1:
                return Mock(returncode=0)
            self.assertEqual(command[command.index("--batch-env") + 1], "WHEEL_TEST")
            args = argparse.Namespace(bsg=command[command.index("--bsg") + 1],
                                      run_dir=command[command.index("--run-dir") + 1])
            wait = float(command[command.index("--batch-max-wait") + 1])
            code = coordinate_run(args, execute, queue_dir=self.out / "queue",
                                  batch_size=width, max_wait=wait)
            return Mock(returncode=code)

        def evaluate(machine, controller, folder):
            simulate(machine, folder / "controller.json", folder, sandbox="TEST", env={"WHEEL_TEST": "1"})
            return Evaluation(int(machine.name))

        template = replace(self.template, build=build, evaluate=evaluate)
        sweep = dict(operator="sweep_neighbors", anchor="default", vary=["design.width"], steps=[-1, 1, 2])
        with patch("buildarena.search.runner.subprocess.run", side_effect=submit):
            result = run_search(template, self.out / "experiment", budget=4, batch_size=4,
                                simulation_batch_size=3, policy=sweep)
        self.assertEqual(batches, [2])
        self.assertEqual([t["status"] for t in result["trials"]], ["ok", "build_rejected", "run_error", "ok"])
        self.assertEqual(result["best"]["params"]["design.width"], 4)
        root = self.out / "experiment"
        receipts = [json.loads((root / f"trial-{i:05d}/simulation/batch_result.json").read_text())
                    for i in (1, 3)]
        self.assertEqual(receipts[0]["batch_id"], receipts[1]["batch_id"])
        self.assertNotEqual(receipts[0]["request_id"], receipts[1]["request_id"])
        self.assertEqual([r["exit_code"] for r in receipts], [0, 1])

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / ".local/setup-report.json").is_file(),
                         "requires local BuildArena block assets")
    def test_wheel_template_binds_design_and_control_in_exported_artifacts(self):
        from control.examples.wheel_fixture.template import TEMPLATE

        first = run_batch(TEMPLATE, self.out, budget=3, batch_size=2,
                          policy={"operator": "sweep_neighbors", "vary": ["design.hub_offset"],
                                  "steps": [4]})
        self.assertAlmostEqual(first["best"]["metrics"]["hub_spacing"], 1.4)
        final = run_batch(TEMPLATE, self.out, budget=3, batch_size=1,
                          policy={"operator": "sweep_neighbors", "vary": ["control.pulse_s"],
                                  "steps": [1]})
        self.assertEqual(final["best"]["score"], 0)
        self.assertEqual((self.out / "trial-00002/machine.bsg").read_bytes(),
                         (self.out / "trial-00003/machine.bsg").read_bytes())


if __name__ == "__main__":
    unittest.main()
