"""Reproducible random-search and dependency-free CMA-ES implementations."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Callable, Sequence

import numpy as np

from .model import Experiment

BatchObjective = Callable[[list[dict[str, float | int]]], Sequence[float]]


@dataclass(frozen=True)
class Trial:
    index: int
    generation: int
    parameters: dict[str, float | int]
    score: float


@dataclass(frozen=True)
class SearchResult:
    method: str
    seed: int
    trials: tuple[Trial, ...]

    @property
    def best(self) -> Trial:
        if not self.trials:
            raise ValueError("Search contains no trials.")
        return max(self.trials, key=lambda trial: trial.score)

    def as_dict(self) -> dict:
        return {
            "method": self.method,
            "seed": self.seed,
            "best": asdict(self.best),
            "trials": [asdict(trial) for trial in self.trials],
        }


def _evaluate(
    experiment: Experiment,
    objective: BatchObjective,
    points: np.ndarray,
    *,
    generation: int,
    start: int,
) -> list[Trial]:
    candidates = [experiment.decode(point.tolist()) for point in points]
    scores = list(objective(candidates))
    if len(scores) != len(candidates):
        raise ValueError(f"Objective returned {len(scores)} scores for {len(candidates)} candidates.")
    return [
        Trial(start + index, generation, candidate, float(score))
        for index, (candidate, score) in enumerate(zip(candidates, scores, strict=True))
    ]


def random_search(
    experiment: Experiment,
    objective: BatchObjective,
    *,
    evaluations: int,
    batch_size: int = 1,
    seed: int = 0,
) -> SearchResult:
    if evaluations < 1 or batch_size < 1:
        raise ValueError("evaluations and batch_size must be positive.")
    rng = np.random.default_rng(seed)
    trials: list[Trial] = []
    generation = 0
    while len(trials) < evaluations:
        count = min(batch_size, evaluations - len(trials))
        points = rng.random((count, len(experiment.parameters)))
        trials.extend(_evaluate(experiment, objective, points, generation=generation, start=len(trials)))
        generation += 1
    return SearchResult("random", seed, tuple(trials))


def cma_es_search(
    experiment: Experiment,
    objective: BatchObjective,
    *,
    generations: int,
    population_size: int | None = None,
    seed: int = 0,
    initial_sigma: float = 0.25,
) -> SearchResult:
    """Maximize an objective with full-covariance CMA-ES in normalized space."""
    dimension = len(experiment.parameters)
    if generations < 1 or dimension < 1:
        raise ValueError("generations and parameter dimension must be positive.")
    population = population_size or 4 + int(3 * np.log(dimension))
    if population < 2:
        raise ValueError("population_size must be at least 2.")
    if not 0 < initial_sigma <= 1:
        raise ValueError("initial_sigma must be in (0, 1].")

    mu = population // 2
    weights = np.log(mu + 0.5) - np.log(np.arange(1, mu + 1))
    weights /= weights.sum()
    mu_eff = 1.0 / np.sum(weights**2)
    c_sigma = (mu_eff + 2) / (dimension + mu_eff + 5)
    d_sigma = 1 + 2 * max(0.0, np.sqrt((mu_eff - 1) / (dimension + 1)) - 1) + c_sigma
    c_c = (4 + mu_eff / dimension) / (dimension + 4 + 2 * mu_eff / dimension)
    c1 = 2 / ((dimension + 1.3) ** 2 + mu_eff)
    c_mu = min(1 - c1, 2 * (mu_eff - 2 + 1 / mu_eff) / ((dimension + 2) ** 2 + mu_eff))
    expected_norm = np.sqrt(dimension) * (1 - 1 / (4 * dimension) + 1 / (21 * dimension**2))

    rng = np.random.default_rng(seed)
    mean = np.full(dimension, 0.5)
    sigma = float(initial_sigma)
    covariance = np.eye(dimension)
    path_sigma = np.zeros(dimension)
    path_c = np.zeros(dimension)
    trials: list[Trial] = []

    for generation in range(generations):
        eigenvalues, basis = np.linalg.eigh((covariance + covariance.T) / 2)
        eigenvalues = np.maximum(eigenvalues, 1e-12)
        transform = basis @ np.diag(np.sqrt(eigenvalues))
        inverse_sqrt = basis @ np.diag(1 / np.sqrt(eigenvalues)) @ basis.T
        normal = rng.standard_normal((population, dimension))
        steps = normal @ transform.T
        points = np.clip(mean + sigma * steps, 0.0, 1.0)
        generation_trials = _evaluate(
            experiment, objective, points, generation=generation, start=len(trials)
        )
        trials.extend(generation_trials)
        order = np.argsort([-trial.score for trial in generation_trials])[:mu]
        selected = points[order]
        old_mean = mean.copy()
        old_sigma = sigma
        mean = np.sum(selected * weights[:, None], axis=0)
        mean_step = (mean - old_mean) / old_sigma
        path_sigma = (1 - c_sigma) * path_sigma + np.sqrt(c_sigma * (2 - c_sigma) * mu_eff) * (
            inverse_sqrt @ mean_step
        )
        sigma *= np.exp((c_sigma / d_sigma) * (np.linalg.norm(path_sigma) / expected_norm - 1))
        sigma = float(np.clip(sigma, 1e-4, 1.0))
        indicator = float(
            np.linalg.norm(path_sigma)
            / np.sqrt(1 - (1 - c_sigma) ** (2 * (generation + 1)))
            < (1.4 + 2 / (dimension + 1)) * expected_norm
        )
        path_c = (1 - c_c) * path_c + indicator * np.sqrt(c_c * (2 - c_c) * mu_eff) * mean_step
        centered = (selected - old_mean) / old_sigma
        rank_mu = sum(weight * np.outer(step, step) for weight, step in zip(weights, centered, strict=True))
        covariance = (
            (1 - c1 - c_mu) * covariance
            + c1 * (np.outer(path_c, path_c) + (1 - indicator) * c_c * (2 - c_c) * covariance)
            + c_mu * rank_mu
        )
    return SearchResult("cma-es", seed, tuple(trials))
