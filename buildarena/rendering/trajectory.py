"""Render one recorded Besiege telemetry frame against its matching BSG."""

import argparse
import csv
from itertools import groupby
import math
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import quaternion

from buildarena.collider_loader import build_collider_mesh, get_visual_transform
from buildarena.definitions_loader import load_runtime_blocks
from buildarena.mesh_loader import load_aligned_game_mesh
from buildarena.utils import create_connector_mesh
from .structure import render_meshes, save_png


def _read_frame(path, sample_sequence, time_s):
    if (sample_sequence is None) == (time_s is None):
        raise ValueError("Specify exactly one of sample_sequence and time_s.")
    if time_s is not None and not math.isfinite(time_s):
        raise ValueError("Expected finite simulation time.")
    previous = None
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {"block_guid", "sample_sequence", "simulation_time", *"xyz", "qw", "qx", "qy", "qz"}
        if not required.issubset(reader.fieldnames or ()):
            raise ValueError("Expected per-block telemetry with GUIDs, time, positions and quaternions.")
        for seq, group in groupby(reader, lambda row: int(row["sample_sequence"])):
            if sample_sequence is not None and seq < sample_sequence:
                continue
            if sample_sequence is not None and seq > sample_sequence:
                break
            rows = list(group)
            t = float(rows[0]["simulation_time"])
            if not math.isfinite(t) or any(float(row["simulation_time"]) != t for row in rows):
                raise ValueError(f"Inconsistent time in sample {seq}.")
            frame = (seq, t, rows)
            if seq == sample_sequence or (time_s is not None and abs(t - time_s) <= 1e-7):
                return frame
            if time_s is not None and t > time_s:
                if previous is None:
                    break
                return previous if time_s - previous[1] <= t - time_s else frame
            previous = frame
    raise ValueError(f"Requested frame or time is outside the available samples in {path}.")


def _connector_mesh(block):
    endpoints = []
    for key in ("start-position", "end-position"):
        element = block.find(f"./Data/Vector3[@key='{key}']")
        if element is None:
            raise ValueError(f"Missing connector {key} for {block.get('guid')}.")
        endpoints.append(np.array([float(element.findtext(axis)) for axis in "XYZ"]))
    return create_connector_mesh(*endpoints)


def _pose_matrix(row, scale):
    position = [float(row[k]) for k in "xyz"]
    q = np.array([float(row[k]) for k in ("qw", "qx", "qy", "qz")])
    if not np.isfinite([*position, *q, *scale]).all() or np.linalg.norm(q) < 1e-9:
        raise ValueError(f"Invalid pose for {row['block_guid']}.")
    transform = np.eye(4)
    transform[:3, :3] = quaternion.as_rotation_matrix(np.quaternion(*q)) @ np.diag(scale)
    transform[:3, 3] = position
    return transform


def trajectory_png(trajectory_csv: Path, *, sample_sequence=None, time_s=None, machine_bsg=None) -> bytes:
    seq, t, rows = _read_frame(trajectory_csv, sample_sequence, time_s)
    source = machine_bsg or trajectory_csv.with_name("machine_prepared.bsg")
    blocks = {}
    for block in ET.parse(source).findall("./Blocks/Block"):
        guid = block.attrib["guid"].lower()
        if guid in blocks:
            raise ValueError(f"Duplicate BSG GUID: {guid}")
        blocks[guid] = block
    definitions = {d["id"]: (name, d) for name, d in load_runtime_blocks().items()}
    poses = set()
    meshes = []
    originals = {}
    for row in rows:
        guid = row["block_guid"].lower()
        if guid not in blocks:
            raise ValueError(f"Telemetry GUID {guid} is absent from {source}. Use this run's matching BSG.")
        if guid in poses:
            raise ValueError(f"Duplicate telemetry row for {guid} in sample {seq}.")
        poses.add(guid)
        block = blocks[guid]
        type_id = int(block.attrib["id"])
        if type_id not in definitions:
            raise ValueError(f"Unsupported BSG block type {type_id} ({guid}).")
        name, definition = definitions[type_id]
        if definition["type"] == "connection":
            mesh = _connector_mesh(block)
        else:
            if type_id not in originals:
                try:
                    mesh = load_aligned_game_mesh(mesh_key=definition["mesh_key"],
                                                  visual_transform=get_visual_transform(block_id=type_id))
                except FileNotFoundError:
                    mesh = build_collider_mesh(block_id=type_id, solid_only=True)
                if mesh is None:
                    raise ValueError(f"No mesh for block type {type_id} ({name}).")
                originals[type_id] = mesh
            mesh = originals[type_id].copy()
        scale = block.find("./Transform/Scale")
        factors = [float(scale.attrib[k]) for k in "xyz"] if scale is not None else [1, 1, 1]
        mesh.apply_transform(_pose_matrix(row, factors))
        meshes.append((name, mesh))
    return render_meshes(meshes, caption=f"Sample {seq}    {t:.4f} s    Recorded blocks {len(poses)}/{len(blocks)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trajectory_csv", type=Path)
    selector = parser.add_mutually_exclusive_group(required=True)
    selector.add_argument("--sample-sequence", type=int)
    selector.add_argument("--time-s", type=float)
    parser.add_argument("--machine-bsg", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.suffix.lower() != ".png":
        parser.error("--output must be a PNG path")
    png = trajectory_png(args.trajectory_csv, sample_sequence=args.sample_sequence,
                         time_s=args.time_s, machine_bsg=args.machine_bsg)
    save_png(args.output, png)
    print(args.output.resolve())


if __name__ == "__main__":
    main()
