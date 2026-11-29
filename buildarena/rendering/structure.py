"""Render an orthographic PNG from the BuildArena authoring meshes."""

import argparse
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
from PIL import Image, ImageDraw

from buildarena.build import Machine
from .history import read_history


def machine_from_history(path: Path) -> Machine:
    history = read_history(path)
    machine = Machine(name="structure", save_dir=str(path.parent), write_full_history=False)
    for step, entry in enumerate(history, 1):
        name = entry["op"]
        if name not in machine.operations:
            raise ValueError(f"Unknown operation {name!r} at step {step}")
        result = machine.operations[name](**entry["params"])
        if len(machine.operation_history) != step:
            raise ValueError(f"Cannot replay step {step} ({name}): {str(result)[:400]}")
    return machine


def structure_png(machine: Machine) -> bytes:
    """Return the current assembled geometry as a 1000 x 790 PNG."""
    if not machine.blocks:
        raise ValueError("Start or load a machine before rendering its structure.")
    return render_meshes((block.name, block.outline) for block in machine.blocks.values())


def render_meshes(meshes, *, caption=None) -> bytes:
    """Render named meshes already expressed in a common, Y-up frame."""
    view = np.array([1.25, 0.63, 0.87])
    view /= np.linalg.norm(view)
    right = np.cross([0, 1, 0], view)
    right /= np.linalg.norm(right)
    basis = np.column_stack((right, -np.cross(view, right), view))
    colors = {"Boulder": (118, 128, 145), "Brace": (89, 100, 104),
              "Bomb Holder": (90, 107, 112), "Wheel": (101, 110, 125), "Ballast": (119, 127, 137)}
    faces, shades = [], []
    for name, mesh in meshes:
        faces.append(mesh.triangles @ basis)
        light = 0.54 + 0.44 * np.abs(mesh.face_normals @ [-0.36, 0.80, 0.47])
        shades.append(np.rint(light[:, None] * colors.get(name, (190, 151, 104))))
    triangles = np.concatenate(faces)
    palette = np.concatenate(shades).astype(int)
    xy = triangles[:, :, :2]
    lower, upper = xy.min(axis=(0, 1)), xy.max(axis=(0, 1))
    size = np.array([1000, 790])
    scale = np.min((size - 96) / np.maximum(upper - lower, 1e-9))
    # Draw back to front at double resolution, then downsample for smooth edges.
    pixels = ((xy - (lower + upper) / 2) * scale + size / 2) * 2
    canvas = Image.new("RGB", tuple(size * 2), (249, 249, 246))
    draw = ImageDraw.Draw(canvas)
    for index in np.argsort(triangles[:, :, 2].mean(axis=1), kind="stable"):
        draw.polygon(pixels[index].ravel().tolist(), fill=tuple(palette[index]))
    output = BytesIO()
    image = canvas.resize(tuple(size), Image.Resampling.LANCZOS)
    if caption:
        ImageDraw.Draw(image).text((16, 12), caption, fill=(40, 48, 52))
    image.save(output, format="PNG")
    return output.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path, help="Valid-only build history JSON")
    parser.add_argument("--output", type=Path, help="Default: <history stem>.structure.png")
    args = parser.parse_args()
    path = args.output or args.history.with_suffix(".structure.png")
    if path.suffix.lower() != ".png":
        parser.error("--output must be a PNG path")
    data = structure_png(machine_from_history(args.history))
    save_png(path, data)
    print(path.resolve())


def save_png(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(data)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
