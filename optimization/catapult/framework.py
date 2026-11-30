"""Adapters between the native BuildArena search template and catapult CMA-ES.

The native search framework owns parameter declarations and the
build/control/evaluate lifecycle.  CMA-ES only proposes values for ordered
numeric parameters; categorical and structural values remain fixed at an
explicit anchor and are better handled by the outer search.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextvars import Token
from dataclasses import dataclass
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

from buildarena.search import BuildRejected, Evaluation, Parameter, RunFailed, Template
from buildarena.search import _simulation_feedback, _simulation_width
from buildarena.search.runner import simulate

from .model import Experiment
from .scoring import score_telemetry
from .search import SearchResult, cma_es_search


ENV_PLAN = "BUILDARENA_CATAPULT_PLAN"


@dataclass(frozen=True)
class CatapultControl:
    """Per-candidate files consumed by the generic catapult controller."""

    plan: Path
    track_spec: Path


class GridSpaceExperiment:
    """Present ordered numeric ``Parameter`` grids as a CMA-ES experiment.

    CMA-ES works in the continuous unit cube.  Every proposal is snapped to
    the nearest value declared by the native finite parameter grid.  Values
    not listed in ``vary`` are copied from ``anchor`` unchanged.
    """

    def __init__(
        self,
        space: Mapping[str, Parameter],
        *,
        vary: Sequence[str] | None = None,
        anchor: Mapping[str, Any] | None = None,
    ) -> None:
        self.space = dict(space)
        self.names = tuple(vary or self.space)
        if not self.names or len(set(self.names)) != len(self.names):
            raise ValueError("vary must contain distinct parameter names")
        unknown = set(self.names) - self.space.keys()
        if unknown:
            raise ValueError(f"Unknown CMA-ES parameters: {sorted(unknown)}")
        self.anchor = {
            name: (anchor[name] if anchor and name in anchor else parameter.default)
            for name, parameter in self.space.items()
        }
        for name, value in self.anchor.items():
            parameter = self.space[name]
            if not any(type(item) is type(value) and item == value for item in parameter.values):
                raise ValueError(f"Anchor value {value!r} is outside parameter {name!r}")
        for name in self.names:
            parameter = self.space[name]
            if not parameter.ordered or len(parameter.values) < 2:
                raise ValueError(f"CMA-ES parameter {name!r} must be an ordered grid")
            if any(type(value) not in (int, float) or isinstance(value, bool) for value in parameter.values):
                raise ValueError(f"CMA-ES parameter {name!r} must contain only numbers")
        # cma_es_search only needs the length of this attribute and decode().
        self.parameters = tuple(self.space[name] for name in self.names)

    def decode(self, unit_values: list[float]) -> dict[str, Any]:
        if len(unit_values) != len(self.names):
            raise ValueError(f"Expected {len(self.names)} normalized values, got {len(unit_values)}")
        candidate = dict(self.anchor)
        for name, unit in zip(self.names, unit_values, strict=True):
            if not math.isfinite(float(unit)):
                raise ValueError("CMA-ES coordinates must be finite")
            values = self.space[name].values
            index = round(min(1.0, max(0.0, float(unit))) * (len(values) - 1))
            candidate[name] = values[index]
        return candidate


class TemplateBatchObjective:
    """Evaluate explicit candidates through a native BuildArena ``Template``."""

    def __init__(self, template: Template, output: str | Path, *, failure_score: float = -100.0):
        self.template = template
        self.output = Path(output).resolve()
        self.output.mkdir(parents=True, exist_ok=True)
        self.failure_score = float(failure_score)
        self.next_index = 0

    @staticmethod
    def _prepare(template: Template, params: dict[str, Any], folder: Path) -> tuple[Any, Any]:
        design = {name[7:]: value for name, value in params.items() if name.startswith("design.")}
        control = {name[8:]: value for name, value in params.items() if name.startswith("control.")}
        machine = template.build(design, folder)
        return machine, template.control(control, machine, folder)

    @staticmethod
    def _evaluate(template: Template, machine: Any, controller: Any, folder: Path, width: int) -> Evaluation:
        width_token: Token = _simulation_width.set(width)
        feedback: dict[str, Any] = {}
        feedback_token: Token = _simulation_feedback.set(feedback)
        try:
            try:
                result = template.evaluate(machine, controller, folder)
            except RunFailed as exc:
                if feedback:
                    exc.metrics = {**(exc.metrics or {}), **feedback}
                raise
        finally:
            _simulation_feedback.reset(feedback_token)
            _simulation_width.reset(width_token)
        if not isinstance(result, Evaluation) or type(result.score) not in (int, float):
            raise TypeError("Template evaluate must return Evaluation with a numeric score")
        if not math.isfinite(float(result.score)) or not isinstance(result.metrics, dict):
            raise ValueError("Template evaluation must contain a finite score and metrics object")
        return Evaluation(float(result.score), {**result.metrics, **feedback})

    def __call__(self, candidates: list[dict[str, Any]]) -> list[float]:
        start = self.next_index
        self.next_index += len(candidates)
        scores = [self.failure_score] * len(candidates)
        ready: list[tuple[int, Any, Any, Path]] = []
        for offset, candidate in enumerate(candidates):
            folder = self.output / "runs" / f"trial-{start + offset:05d}"
            folder.mkdir(parents=True, exist_ok=False)
            try:
                machine, controller = self._prepare(self.template, candidate, folder)
            except BuildRejected as exc:
                self._write(folder, candidate, self.failure_score, "build_rejected", {}, str(exc))
            else:
                ready.append((offset, machine, controller, folder))

        def run(item: tuple[int, Any, Any, Path]) -> tuple[int, Path, Evaluation | None]:
            offset, machine, controller, folder = item
            try:
                evaluation = self._evaluate(self.template, machine, controller, folder, len(ready))
                return offset, folder, evaluation
            except RunFailed as exc:
                metrics = dict(exc.metrics or {})
                self._write(folder, candidates[offset], self.failure_score, "run_error", metrics, str(exc))
                return offset, folder, None

        if len(ready) == 1:
            completed = [run(ready[0])]
        else:
            with ThreadPoolExecutor(max_workers=max(1, len(ready))) as pool:
                completed = list(pool.map(run, ready))
        for offset, folder, evaluation in completed:
            if evaluation is None:
                continue
            scores[offset] = float(evaluation.score)
            self._write(
                folder, candidates[offset], evaluation.score, "ok", evaluation.metrics, None,
            )
        return scores

    @staticmethod
    def _write(
        folder: Path,
        parameters: Mapping[str, Any],
        score: float,
        status: str,
        metrics: Mapping[str, Any],
        error: str | None,
    ) -> None:
        payload = {
            "parameters": dict(parameters), "score": float(score), "status": status,
            "metrics": dict(metrics),
        }
        if error:
            payload["error"] = error
        (folder / "evaluation.json").write_text(
            json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )


def template_from_experiment(experiment: Experiment, *, grid_step: float = 0.05) -> Template:
    """Expose the fixed catapult experiment through the native Template API."""

    if not math.isfinite(grid_step) or grid_step <= 0:
        raise ValueError("grid_step must be positive and finite")

    def parameter(spec) -> Parameter:
        span = spec.maximum - spec.minimum
        count = round(span / grid_step)
        if count < 1 or not math.isclose(count * grid_step, span, abs_tol=1e-9):
            raise ValueError(f"grid_step {grid_step} does not divide the range for {spec.name}")
        default_index = count // 2
        default = spec.minimum + default_index * grid_step
        return Parameter.grid(
            spec.minimum, spec.maximum, grid_step, default,
            f"Runtime {spec.name} slider for the fixed catapult",
        )

    space = {f"control.{spec.name}": parameter(spec) for spec in experiment.parameters}

    def build(_design: dict, _folder: Path) -> Path:
        return experiment.machine

    def control(values: dict, _machine: Path, folder: Path) -> CatapultControl:
        plan = folder / "candidate_plan.json"
        plan.write_text(
            json.dumps(experiment.render_plan(values), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        tracks = {
            experiment.projectile_guid: ["position", "velocity"],
            experiment.base_guids[0]: ["position"],
        }
        if experiment.holder_guid:
            tracks[experiment.holder_guid] = ["position"]
        track_spec = folder / "track-spec.json"
        track_spec.write_text(json.dumps(tracks, indent=2) + "\n", encoding="utf-8")
        return CatapultControl(plan, track_spec)

    def evaluate(machine: Path, artifact: CatapultControl, folder: Path) -> Evaluation:
        simulation = experiment.simulation
        options = [
            "--experiment", "catapult-template-cma",
            "--telemetry-hz", str(simulation.get("telemetry_hz", 50)),
            "--telemetry-profile", "position-only",
            "--recorder-hz", str(simulation.get("recorder_hz", 50)),
            "--pre-controller-hold", str(simulation.get("pre_controller_hold", 0)),
            "--post-completion-hold", str(simulation.get("post_completion_hold", 0)),
            "--controller-timeout", str(simulation.get("controller_timeout", max(60, experiment.duration * 4))),
            "--track-guids", *experiment.tracked_guids,
        ]
        if simulation.get("reload_sandbox"):
            options.append("--reload-sandbox")
        run = simulate(
            machine, Path(__file__).with_name("controller.py"), folder,
            sandbox=experiment.sandbox, options=options,
            env={ENV_PLAN: str(artifact.plan), "BUILDARENA_TRACK_SPEC": str(artifact.track_spec)},
        )
        result = score_telemetry(
            run / "telemetry.csv", projectile_guid=experiment.projectile_guid,
            holder_guid=experiment.holder_guid, base_guids=experiment.base_guids,
            config=experiment.scoring,
        )
        return Evaluation(result.score, result.as_dict())

    return Template(
        key="fixed_trebuchet_high_arc/template-cma-v1",
        space=space, build=build, control=control, evaluate=evaluate,
    )


def cma_es_template_search(
    template: Template,
    output: str | Path,
    *,
    generations: int,
    population_size: int | None = None,
    seed: int = 0,
    vary: Sequence[str] | None = None,
    anchor: Mapping[str, Any] | None = None,
    failure_score: float = -100.0,
) -> SearchResult:
    """Run CMA-ES over a native finite parameter space and Template lifecycle."""

    experiment = GridSpaceExperiment(template.space, vary=vary, anchor=anchor)
    objective = TemplateBatchObjective(template, output, failure_score=failure_score)
    result = cma_es_search(
        experiment, objective, generations=generations,
        population_size=population_size, seed=seed,
    )
    return SearchResult("template-cma", result.seed, result.trials)
