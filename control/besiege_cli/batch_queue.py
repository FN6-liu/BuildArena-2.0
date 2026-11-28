"""Coordinate independent CLI submissions to one local Besiege instance."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
import sqlite3
import sys
import time
import uuid

from controller_sdk.protocol import atomic_write_json

from .paths import datacache_dir


@dataclass(frozen=True)
class BatchRequest:
    request_id: str
    args: argparse.Namespace
    submitted_at: float
    cwd: Path


BatchExecutor = Callable[[list[BatchRequest], Path], Mapping[str, int]]

_READY_GROUP = """
    SELECT group_key, batch_size, max_wait
      FROM requests
     WHERE status = 'pending'
     GROUP BY group_key, batch_size, max_wait
    HAVING COUNT(*) >= batch_size OR MIN(submitted_at) + max_wait <= ?
     ORDER BY MIN(rowid)
     LIMIT 1
"""


def _initialize(database: sqlite3.Connection) -> None:
    with database:
        database.executescript("""
            CREATE TABLE IF NOT EXISTS requests (
                request_id TEXT PRIMARY KEY,
                arguments TEXT NOT NULL,
                cwd TEXT NOT NULL,
                run_dir TEXT NOT NULL,
                submitted_at REAL NOT NULL,
                group_key TEXT NOT NULL,
                batch_size INTEGER NOT NULL,
                max_wait REAL,
                status TEXT NOT NULL DEFAULT 'pending',
                batch_id TEXT,
                exit_code INTEGER,
                error TEXT
            );
            CREATE UNIQUE INDEX IF NOT EXISTS active_run_dir
                ON requests (run_dir) WHERE status IN ('pending', 'running');
            CREATE INDEX IF NOT EXISTS requests_by_status_and_group
                ON requests (status, group_key, batch_size, max_wait);
        """)


def _make_request(args: argparse.Namespace) -> BatchRequest:
    request_id = uuid.uuid4().hex
    values = {key: value for key, value in vars(args).items() if key != "func"}
    if not values.get("run_dir"):
        output_name = f"{time.strftime('%Y%m%d-%H%M%S')}-{request_id[:8]}"
        values["run_dir"] = datacache_dir() / "runs" / output_name
    for key in ("bsg", "controller", "run_dir", "catalog", "besiege_data"):
        if values.get(key):
            values[key] = str(Path(values[key]).resolve())
    return BatchRequest(request_id, argparse.Namespace(**values), time.time(), Path.cwd())


def _request_from_row(row: sqlite3.Row) -> BatchRequest:
    return BatchRequest(
        request_id=row["request_id"],
        args=argparse.Namespace(**json.loads(row["arguments"])),
        submitted_at=row["submitted_at"],
        cwd=Path(row["cwd"]),
    )


def _enqueue(
    database: sqlite3.Connection,
    request: BatchRequest,
    group_key: str,
    batch_size: int,
    max_wait: float | None,
) -> None:
    try:
        with database:
            database.execute(
                """INSERT INTO requests
                (request_id, arguments, cwd, run_dir, submitted_at, group_key, batch_size, max_wait)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    request.request_id,
                    json.dumps(vars(request.args), default=os.fspath),
                    str(request.cwd),
                    os.path.normcase(request.args.run_dir),
                    request.submitted_at,
                    group_key,
                    batch_size,
                    max_wait,
                ),
            )
    except sqlite3.IntegrityError as exc:
        raise ValueError(f"An active batch request already uses {request.args.run_dir}.") from exc


@contextmanager
def _worker_lock(path: Path) -> Iterator[bool]:
    # Use a separate database so waiting clients can still access the queue.
    # SQLite releases the OS lock when the worker dies.
    with closing(sqlite3.connect(path, timeout=0)) as lock:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            yield False
            return
        try:
            yield True
        finally:
            lock.rollback()


def game_queue_dir(game_data: Path) -> Path:
    game = hashlib.sha256(os.path.normcase(str(game_data.resolve())).encode()).hexdigest()[:20]
    return datacache_dir() / "batch-queue" / game


@contextmanager
def standalone_game_lock(game_data: Path) -> Iterator[None]:
    """Keep a direct CLI run from overlapping an active batch on the same game."""
    directory = game_queue_dir(game_data)
    directory.mkdir(parents=True, exist_ok=True)
    while True:
        with _worker_lock(directory / "worker.sqlite") as acquired:
            if acquired:
                yield
                return
        time.sleep(0.1)


def _claim(database: sqlite3.Connection, batch_id: str) -> list[BatchRequest]:
    with database:
        database.execute("BEGIN IMMEDIATE")
        group = database.execute(_READY_GROUP, (time.time(),)).fetchone()
        if group is None:
            return []
        rows = database.execute(
            """SELECT * FROM requests
            WHERE status = 'pending' AND group_key = ? AND batch_size = ? AND max_wait IS ?
            ORDER BY rowid LIMIT ?""",
            (*group, group["batch_size"]),
        ).fetchall()
        database.executemany(
            "UPDATE requests SET status = 'running', batch_id = ? WHERE request_id = ?",
            [(batch_id, row["request_id"]) for row in rows],
        )
    return [_request_from_row(row) for row in rows]


def _write_result(
    request: BatchRequest,
    batch_dir: Path | None,
    exit_code: int,
    error: str | None,
) -> tuple[int, str | None]:
    try:
        atomic_write_json(
            Path(request.args.run_dir) / "batch_result.json",
            {
                "schema": "buildarena.batch_result.v1",
                "request_id": request.request_id,
                "batch_id": batch_dir.name if batch_dir is not None else None,
                "batch_dir": str(batch_dir) if batch_dir is not None else None,
                "run_dir": request.args.run_dir,
                "submitted_at": request.submitted_at,
                "finished_at": time.time(),
                "exit_code": exit_code,
                "error": error,
            },
        )
    except (OSError, RuntimeError) as exc:
        detail = f"Could not publish batch result in {request.args.run_dir}: {exc}"
        return exit_code or 1, f"{error}. {detail}" if error else detail
    return exit_code, error


def _finish(
    database: sqlite3.Connection,
    requests: list[BatchRequest],
    batch_dir: Path,
    exit_codes: Mapping[str, int],
    error: str | None = None,
) -> None:
    completed = []
    for request in requests:
        exit_code = exit_codes.get(request.request_id)
        request_error = error
        if type(exit_code) is not int:
            exit_code = 1
            request_error = request_error or "The batch executor returned no exit code for this request."
        if exit_code and not request_error:
            try:
                status = Path(request.args.run_dir) / "run_status.json"
                request_error = json.loads(status.read_text(encoding="utf-8")).get("error") or None
            except (OSError, ValueError):
                pass
        code, message = _write_result(request, batch_dir, exit_code, request_error)
        completed.append((code, message, request.request_id))
    with database:
        database.executemany(
            "UPDATE requests SET status = 'finished', exit_code = ?, error = ? WHERE request_id = ?",
            completed,
        )


def _execute_ready(database: sqlite3.Connection, queue_dir: Path, execute_batch: BatchExecutor) -> None:
    for row in database.execute("SELECT * FROM requests WHERE status = 'running'").fetchall():
        _finish(
            database,
            [_request_from_row(row)],
            queue_dir / "batches" / row["batch_id"],
            {},
            "The previous batch worker stopped before returning a result.",
        )

    batch_id = uuid.uuid4().hex
    requests = _claim(database, batch_id)
    if not requests:
        return
    batch_dir = queue_dir / "batches" / batch_id
    try:
        batch_dir.mkdir(parents=True)
        exit_codes = dict(execute_batch(requests, batch_dir))
    except KeyboardInterrupt:
        exit_codes = {request.request_id: 130 for request in requests}
        _finish(database, requests, batch_dir, exit_codes, "Batch execution was interrupted.")
        raise
    except (Exception, SystemExit) as exc:
        _finish(database, requests, batch_dir, {}, f"{type(exc).__name__}: {exc}")
    else:
        _finish(database, requests, batch_dir, exit_codes)


def coordinate_run(
    args: argparse.Namespace,
    execute_batch: BatchExecutor,
    *,
    queue_dir: Path,
    batch_size: int,
    max_wait: float | None,
    group_key: str = "",
) -> int:
    """Submit, lead a ready batch if elected, and return this request's exit code."""
    if batch_size < 1:
        raise ValueError("Batch size must be positive.")
    if max_wait is not None and (not math.isfinite(max_wait) or max_wait < 0):
        raise ValueError("Maximum batch wait must be a finite nonnegative number.")
    queue_dir = queue_dir.resolve()
    queue_dir.mkdir(parents=True, exist_ok=True)
    request = _make_request(args)
    with closing(sqlite3.connect(queue_dir / "requests.sqlite", timeout=15)) as database:
        database.row_factory = sqlite3.Row
        _initialize(database)
        _enqueue(database, request, group_key, batch_size, max_wait)
        print(f"Queued simulation {request.request_id}. Results: {request.args.run_dir}", flush=True)
        try:
            while True:
                result = database.execute(
                    "SELECT * FROM requests WHERE request_id = ?", (request.request_id,)
                ).fetchone()
                if result["status"] == "finished":
                    if result["error"]:
                        print(result["error"], file=sys.stderr)
                    print(f"Simulation {request.request_id} finished with exit code {result['exit_code']}.")
                    return result["exit_code"]
                if (
                    database.execute(_READY_GROUP, (time.time(),)).fetchone() is not None
                    or database.execute("SELECT 1 FROM requests WHERE status = 'running' LIMIT 1").fetchone()
                ):
                    with _worker_lock(queue_dir / "worker.sqlite") as acquired:
                        if acquired:
                            _execute_ready(database, queue_dir, execute_batch)
                            continue
                time.sleep(0.1)
        except KeyboardInterrupt:
            message = "Stopped waiting for the simulation result."
            with database:
                cancelled = database.execute(
                    """UPDATE requests SET status = 'finished', exit_code = 130, error = ?
                    WHERE request_id = ? AND status = 'pending'""",
                    (message, request.request_id),
                ).rowcount
                if cancelled:
                    _, message = _write_result(request, None, 130, message)
            print(message, file=sys.stderr)
            return 130
