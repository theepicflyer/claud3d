"""Fast looks while designing: `cad preview` renders PNGs and `cad measure` prints numbers.

Neither exports, slices, runs the printability checks or writes out/report.md and out/view.json, so an open review
tab doesn't reload. `cad build` stays the full pipeline.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
from build123d import Face, GeomType, Plane, Shape

from . import checks, render
from .project import Model, load_build

AXES = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}


class UsageError(ValueError):
    """A bad command-line argument: printed without a traceback."""


def parse_plane(spec: str) -> tuple[str, float]:
    """'z=5' -> ('z', 5.0)."""
    axis, _, offset = spec.partition("=")
    axis = axis.strip().lower()
    try:
        if axis in AXES:
            return axis, float(offset)
    except ValueError:
        pass
    raise UsageError(f"expected a plane like z=5, got {spec!r}")


def parse_point(spec: str) -> tuple[float, ...]:
    try:
        vals = tuple(float(v) for v in spec.split(","))
    except ValueError:
        vals = ()
    if len(vals) not in (3, 4):
        raise UsageError(f"expected x,y,z or x,y,z,r, got {spec!r}")
    return vals


def _focus_bounds(focus) -> np.ndarray | None:
    if focus is None:
        return None
    x, y, z, *r = focus
    r = r[0] if r else 10.0
    c = np.array([x, y, z])
    return np.array([c - r, c + r])


def _vec(v) -> list[float]:
    return [round(float(c), 3) + 0.0 for c in (tuple(v) if not hasattr(v, "X") else (v.X, v.Y, v.Z))]


# ---------------------------------------------------------------- preview

def preview(project: Path, overrides: dict | None = None, only: list[str] | None = None,
            panels: list[str] | None = None, section: tuple[str, float] | None = None, focus=None,
            log=print) -> list[Path]:
    """Build the model and render contact sheets to out/preview/. Overhangs and flat ceilings are coloured as in
    `cad build`; thin walls aren't (that check ray-casts and is slower).

    `only` limits it to these parts ("assembly" for the assembly sheet). `focus` (x, y, z[, r]) frames the camera on
    a cube of half-size r (default 10 mm) around a point: the part's print frame for parts, the assembly frame for
    the assembly. Without `section`, the section plane then passes through the focus point."""
    t0 = time.time()
    model = load_build(project, overrides)
    log(f"built {len(model.parts)} part(s) in {time.time() - t0:.1f}s: {', '.join(model.parts)}")
    want = set(only or [])
    unknown = want - set(model.parts) - {"assembly"}
    if unknown:
        raise UsageError(f"unknown part(s) {sorted(unknown)}; parts: {', '.join(model.parts)}")
    out = project / "out" / "preview"
    out.mkdir(parents=True, exist_ok=True)
    for stale in out.glob("*.png"):
        stale.unlink()
    bounds = _focus_bounds(focus)
    if section is None and focus is not None:
        section = ("y", float(focus[1]))
    sections = getattr(model.mod, "SECTIONS", {})
    images = []
    for name, shape in model.parts.items():
        if want and name not in want:
            continue
        mesh = render.tessellate(shape)
        overhang, bridge = checks.downward_faces(mesh, model.s.design["overhang_angle"])
        hdr = "{:.1f} x {:.1f} x {:.1f} mm".format(*mesh.extents)
        images.append(render.part_sheet(name, shape, mesh, out / f"{name}.png", overhang, bridge, None,
                                        section or sections.get(name), hdr, panels=panels, bounds=bounds))
    if not want or "assembly" in want:
        asm = model.assembly()
        if asm:
            images.append(render.assembly_sheet(asm, out / "assembly.png", section or sections.get("assembly"),
                                                bounds=bounds))
    for img in images:
        log(img.relative_to(project))
    log(f"done in {time.time() - t0:.1f}s")
    return images


# ---------------------------------------------------------------- measure

def _box(shape: Shape) -> dict:
    bb = shape.bounding_box()
    return {"min": _vec(bb.min), "max": _vec(bb.max), "size": _vec(bb.size)}


def part_stats(shape: Shape) -> dict:
    return {**_box(shape), "volume_mm3": round(shape.volume, 2), "solids": len(shape.solids())}


def gap(a: Shape, b: Shape) -> dict:
    """Overlap volume and where it is, or the minimum gap and its two closest points."""
    common = a & b
    vol = sum(s.volume for s in common.solids()) if common is not None else 0.0
    if vol > 1e-3:
        return {"overlap_mm3": round(vol, 3), "overlap_box": _box(common)}
    d, pa, pb = a.distance_to_with_closest_points(b)
    return {"gap": round(d, 3), "closest": [_vec(pa), _vec(pb)]}


def cross_section(shape: Shape, axis: str, offset: float) -> dict:
    """Cut `shape` with a plane normal to `axis`: area, extents, and each region's holes (diameter if round)."""
    plane = Plane(origin=tuple(offset * c for c in AXES[axis]), z_dir=AXES[axis])
    sec = shape & Face.make_rect(1e5, 1e5, plane)
    faces = sec.faces() if sec is not None else []
    if not faces:
        return {"plane": f"{axis}={offset:g}", "area_mm2": 0.0, "regions": []}
    regions = []
    for f in sorted(faces, key=lambda f: -f.area):
        holes = []
        for w in f.inner_wires():
            edges = w.edges()
            if len(edges) == 1 and edges[0].geom_type == GeomType.CIRCLE:
                holes.append({"diameter": round(2 * edges[0].radius, 3), "center": _vec(edges[0].arc_center)})
            else:
                holes.append({"box": _box(w)})
        regions.append({"area_mm2": round(f.area, 2), "box": _box(f), "holes": holes})
    return {"plane": f"{axis}={offset:g}", "area_mm2": round(sum(f.area for f in faces), 2),
            "box": _box(sec), "regions": regions}


def _custom(model: Model) -> list[dict]:
    """A model's optional measure(p, s, parts) yields (label, value) or (label, shape_a, shape_b)."""
    if not hasattr(model.mod, "measure"):
        return []
    out = []
    for item in model.mod.measure(model.p, model.s, model.parts):
        label, *rest = item
        if len(rest) == 2 and all(isinstance(x, Shape) for x in rest):
            out.append({"label": label, **gap(*rest)})
        else:
            v = rest[0] if len(rest) == 1 else rest
            out.append({"label": label, "value": _vec(v) if hasattr(v, "X") else v})
    return out


def measure(project: Path, overrides: dict | None = None, sections: list[tuple[str, str, float]] | None = None,
            gaps: bool = True) -> dict:
    """Numbers for the built model, all in mm: bounding boxes, volumes and solid counts per part (print frame);
    bounding boxes and pairwise gaps or overlaps in the assembly frame; requested cross-sections (print frame); and
    whatever the model's measure() yields."""
    t0 = time.time()
    model = load_build(project, overrides)
    res = {"project": project.name, "parts": {n: part_stats(s) for n, s in model.parts.items()}}
    asm = model.assembly()
    if asm:
        res["assembly"] = {n: _box(s) for n, s in asm.items()}
        if gaps:
            names = list(asm)
            pairs = [{"a": a, "b": b, **gap(asm[a], asm[b])} for i, a in enumerate(names) for b in names[i + 1:]]
            res["gaps"] = sorted(pairs, key=lambda g: -g["overlap_mm3"] if "overlap_mm3" in g else g["gap"])
    secs = []
    for part, axis, offset in sections or []:
        if part not in model.parts:
            raise UsageError(f"unknown part {part!r}; parts: {', '.join(model.parts)}")
        secs.append({"part": part, **cross_section(model.parts[part], axis, offset)})
    if secs:
        res["sections"] = secs
    custom = _custom(model)
    if custom:
        res["custom"] = custom
    res["seconds"] = round(time.time() - t0, 2)
    return res


def _g(v) -> str:
    if not isinstance(v, float):
        return str(v)
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


def _span(b: dict, skip: str = "") -> str:
    return "  ".join(f"{a} {_g(lo)}..{_g(hi)}" for a, lo, hi in zip("xyz", b["min"], b["max"], strict=True)
                     if a != skip)


def _pt(v) -> str:
    return "(" + ", ".join(_g(c) for c in v) + ")"


def _gap_text(g: dict) -> str:
    if "overlap_mm3" in g:
        return f"OVERLAP {_g(g['overlap_mm3'])} mm³ in {_span(g['overlap_box'])}"
    pa, pb = g["closest"]
    word = "touching" if g["gap"] < 1e-3 else f"gap {g['gap']:.3f}"
    return f"{word} between {_pt(pa)} and {_pt(pb)}"


def format_measure(res: dict) -> str:
    w = max(map(len, [*res["parts"], *res.get("assembly", {})]), default=4)
    lines = [f"# {res['project']}  ({res['seconds']}s)", "", "parts, print frame (mm):"]
    for n, st in res["parts"].items():
        size = " x ".join(_g(v) for v in st["size"])
        solids = "" if st["solids"] == 1 else f", {st['solids']} solids"
        lines.append(f"  {n:<{w}}  {size}   {_span(st)}   {st['volume_mm3'] / 1000:.2f} cm³{solids}")
    if "assembly" in res:
        lines += ["", "assembly frame:"]
        lines += [f"  {n:<{w}}  {' x '.join(_g(v) for v in b['size'])}   {_span(b)}" for n, b in res["assembly"].items()]
    if res.get("gaps"):
        lines += ["", "between assembled parts, overlaps then closest first:"]
        lines += [f"  {g['a']} / {g['b']}: {_gap_text(g)}" for g in res["gaps"]]
    for sec in res.get("sections", []):
        ax = sec["plane"][0]
        lines += ["", f"section {sec['part']} {sec['plane']}: "
                  + (f"{_g(sec['area_mm2'])} mm², {len(sec['regions'])} region(s), {_span(sec['box'], ax)}"
                     if sec["regions"] else "plane misses part")]
        for i, r in enumerate(sec["regions"], 1):
            holes = [f"⌀{_g(h['diameter'])} at {_pt(h['center'])}" if "diameter" in h
                     else f"{' x '.join(_g(v) for v in h['box']['size'] if v > 1e-6)} at {_span(h['box'], ax)}"
                     for h in r["holes"]]
            lines.append(f"  region {i}: {_g(r['area_mm2'])} mm² at {_span(r['box'], ax)}"
                         + (f"; {len(holes)} hole(s): " + "; ".join(holes) if holes else "; no holes"))
    if res.get("custom"):
        lines += ["", "model measure():"]
        for c in res["custom"]:
            lines.append(f"  {c['label']}: " + (_gap_text(c) if "value" not in c else str(c["value"])))
    return "\n".join(lines)


def to_json(res: dict) -> str:
    return json.dumps(res, indent=1)
