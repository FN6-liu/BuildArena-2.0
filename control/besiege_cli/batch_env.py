"""Compose each queued controller's environment from its own declared values."""

from collections.abc import Iterable, Mapping
import os


def member_environment(names: Iterable[str], values: Mapping[str, str | None]) -> dict[str, str]:
    # Windows environment names are case-insensitive, including in child processes.
    normalize = str.upper if os.name == "nt" else str
    masked = {normalize(name) for name in names}
    masked.update(normalize(name) for name in values)
    environment = {name: value for name, value in os.environ.items() if normalize(name) not in masked}
    environment.update({normalize(name): value for name, value in values.items() if value is not None})
    return environment
