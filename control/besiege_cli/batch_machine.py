"""Assemble a single game save from independently submitted machines."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import math
from pathlib import Path
import re
import uuid
import xml.etree.ElementTree as ET

import numpy as np
import quaternion

from .machine import RUN_ID_MACHINE_DATA_KEY
from .preflight import reject_legacy_bsg


@dataclass(frozen=True)
class BatchPlacement:
    """Map original block identities and world coordinates to a batch slot."""

    offset: tuple[float, float, float]
    guid_map: dict[str, str]
    block_index_map: dict[int, int]
    block_guids: tuple[str, ...]


@dataclass
class _Source:
    path: Path
    root: ET.Element
    position: np.ndarray
    rotation: quaternion.quaternion
    blocks: list[ET.Element]
    world_centers: np.ndarray
    data: list[ET.Element]
    mods: list[str]


def _components(element: ET.Element | None, axes: str) -> tuple[float, ...]:
    if element is None or any(axis not in element.attrib for axis in axes):
        raise ValueError(f"Missing transform components {axes!r}.")
    values = tuple(float(element.attrib[axis]) for axis in axes)
    if not all(math.isfinite(value) for value in values):
        raise ValueError("Transform components must be finite.")
    return values


def _pose(element: ET.Element | None) -> tuple[np.ndarray, quaternion.quaternion]:
    if element is None:
        raise ValueError("Missing transform.")
    position = np.array(_components(element.find("Position"), "xyz"))
    x, y, z, w = _components(element.find("Rotation"), "xyzw")
    norm = math.hypot(x, y, z, w)
    if not norm or not math.isfinite(norm):
        raise ValueError("Transform has an invalid quaternion.")
    return position, quaternion.quaternion(w / norm, x / norm, y / norm, z / norm)


def _source(path: Path) -> _Source:
    try:
        root = ET.parse(path).getroot()
        xml_children = [element.tag for element in root]
        if root.tag != "Machine" or any(tag not in {"Global", "Blocks", "Data", "MachineData"} for tag in xml_children):
            raise ValueError("Unsupported machine XML structure.")
        if len(set(xml_children)) != len(xml_children) or {"Data", "MachineData"} <= set(xml_children):
            raise ValueError("Machine contains duplicate top-level sections.")
        global_transform = root.find("Global")
        if global_transform is None or sorted(child.tag for child in global_transform) != ["Position", "Rotation"]:
            raise ValueError("Global transform must contain one Position and one Rotation.")
        position, rotation = _pose(global_transform)
        rotation_matrix = quaternion.as_rotation_matrix(rotation)
        blocks_element = root.find("Blocks")
        if blocks_element is None or not len(blocks_element) or any(block.tag != "Block" for block in blocks_element):
            raise ValueError("Machine must contain at least one Block in its Blocks section.")
        blocks = list(blocks_element)
        world_centers = []
        seen_guids = set()
        for index, block in enumerate(blocks):
            try:
                if not block.get("id"):
                    raise ValueError("Missing block type.")
                guid = block.get("guid", "").lower()
                if guid and guid in seen_guids:
                    raise ValueError(f"Duplicate block GUID {guid!r}.")
                if guid:
                    seen_guids.add(guid)
                transform = block.find("Transform")
                center, _ = _pose(transform)
                _components(transform.find("Scale"), "xyz")
                world_center = position + rotation_matrix @ center
                if not np.all(np.isfinite(world_center)):
                    raise ValueError("Block world position must be finite.")
                world_centers.append(world_center)
            except ValueError as error:
                raise ValueError(f"Block {index}: {error}") from error

        reject_legacy_bsg(path)
        data = root.find("Data")
        if data is None:
            data = root.find("MachineData")
        metadata = []
        mods = []
        for entry in data if data is not None else ():
            key = entry.get("key", "")
            if key == "requiredMods":
                if entry.tag != "StringArray" or len(entry):
                    raise ValueError("Unsupported requiredMods encoding.")
                mods.extend(line.strip() for line in (entry.text or "").splitlines() if line.strip())
            elif key != RUN_ID_MACHINE_DATA_KEY and not key.startswith("telemetry."):
                metadata.append(entry)
    except (ValueError, ET.ParseError) as error:
        raise ValueError(f"Cannot batch {path}: {error}") from error
    return _Source(path, root, position, rotation, blocks, np.array(world_centers), metadata, mods)


def _metadata_key(node: ET.Element) -> tuple:
    return node.tag, tuple(sorted(node.attrib.items())), (node.text or "").strip(), tuple(map(_metadata_key, node))


def _machine_data(sources: Sequence[_Source]) -> ET.Element:
    first = sources[0]
    baseline = sorted(map(_metadata_key, first.data))
    required_mods = {}
    for source in sources:
        if sorted(map(_metadata_key, source.data)) != baseline:
            raise ValueError(f"Cannot batch {source.path}: machine settings differ from {first.path}.")
        for declaration in source.mods:
            identity = declaration.split("~L~", 1)[0].lower()
            if required_mods.setdefault(identity, declaration) != declaration:
                raise ValueError(f"Cannot batch {source.path}: conflicting declarations for required mod {identity}.")
    result = ET.Element("Data")
    ET.SubElement(result, "StringArray", key="requiredMods").text = "\n".join(required_mods.values())
    result.extend(first.data)
    return result


_GUID_TOKEN = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.IGNORECASE)


def _remap_value(value: str, guid_map: dict[str, str]) -> str:
    match = guid_map.get(value.strip().lower())
    if match is not None:
        return match
    return _GUID_TOKEN.sub(lambda found: guid_map.get(found[0].lower(), found[0]), value)


def _remap_block(block: ET.Element, guid_map: dict[str, str], guid: str) -> None:
    for node in block.iter():
        for name, value in node.attrib.items():
            node.set(name, _remap_value(value, guid_map))
        if node.text is not None:
            node.text = _remap_value(node.text, guid_map)
    block.set("guid", guid)


def assemble_batch(
    sources: Sequence[Path], output_bsg: Path, *, spacing: float
) -> tuple[BatchPlacement, ...]:
    """Write a composite BSG with empty XZ spacing between block-center bounds.

    The first candidate keeps its original spawn pose. Other slots translate
    candidates in world XZ without reorienting them. The caller chooses spacing
    for its collider extent and expected movement, including failed machines.
    Each returned GUID map is keyed by lowercase source GUID. A block without
    a saved GUID is still addressable by its original BSG index.
    """
    if not sources:
        raise ValueError("Batch requires at least one BSG.")
    if isinstance(spacing, bool) or not math.isfinite(spacing) or spacing <= 0:
        raise ValueError("Batch spacing must be positive and finite.")
    output_bsg = Path(output_bsg).resolve()
    source_paths = [Path(path).resolve() for path in sources]
    if output_bsg in source_paths:
        raise ValueError("Batch output must be separate from every source BSG.")
    machines = [_source(path) for path in source_paths]
    first = machines[0]
    root_settings = {key: value for key, value in first.root.attrib.items() if key != "name"}
    for machine in machines[1:]:
        settings = {key: value for key, value in machine.root.attrib.items() if key != "name"}
        if settings != root_settings:
            raise ValueError(f"Cannot batch {machine.path}: BSG format differs from {first.path}.")

    root = ET.Element("Machine", {**root_settings, "name": output_bsg.stem})
    root.append(first.root.find("Global"))
    data = _machine_data(machines)
    root.append(data)
    output_blocks = ET.SubElement(root, "Blocks")
    inverse_rotation = first.rotation.conjugate()
    inverse_matrix = quaternion.as_rotation_matrix(inverse_rotation)
    columns = math.ceil(math.sqrt(len(machines)))
    xz_bounds = [(machine.world_centers[:, [0, 2]].min(axis=0),
                  machine.world_centers[:, [0, 2]].max(axis=0)) for machine in machines]
    sizes = [high - low for low, high in xz_bounds]
    center = (xz_bounds[0][0] + xz_bounds[0][1]) / 2
    cell_size = np.max(sizes, axis=0) + spacing

    placements = []
    for slot, (machine, (low, high)) in enumerate(zip(machines, xz_bounds, strict=True)):
        row, column = divmod(slot, columns)
        dx, dz = center + cell_size * [column, row] - (low + high) / 2
        offset = (float(dx), 0.0, float(dz))
        batch_guids = tuple(str(uuid.uuid4()) for _ in machine.blocks)
        guid_map = {
            block.attrib["guid"].lower(): guid
            for block, guid in zip(machine.blocks, batch_guids, strict=True)
            if block.get("guid")
        }
        if any(_remap_value(value, guid_map) != value for entry in data for node in entry.iter()
               for value in (*node.attrib.values(), node.text or "")):
            raise ValueError(f"Cannot batch {machine.path}: machine-level metadata references a block GUID.")
        first_index = len(output_blocks)
        for block, world_center, guid in zip(machine.blocks, machine.world_centers, batch_guids, strict=True):
            if slot:
                transform = block.find("Transform")
                _, rotation = _pose(transform)
                local_center = inverse_matrix @ (world_center + offset - first.position)
                new_rotation = inverse_rotation * machine.rotation * rotation
                rotation_values = (new_rotation.x, new_rotation.y, new_rotation.z, new_rotation.w)
                transform.find("Position").attrib.update(zip("xyz", map(str, local_center), strict=True))
                transform.find("Rotation").attrib.update(zip("xyzw", map(str, rotation_values), strict=True))
            _remap_block(block, guid_map, guid)
            output_blocks.append(block)
        indices = {index: first_index + index for index in range(len(machine.blocks))}
        placements.append(BatchPlacement(offset, guid_map, indices, batch_guids))

    ET.indent(root, space="    ")
    output_bsg.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(output_bsg, encoding="utf-8", xml_declaration=True)
    return tuple(placements)
