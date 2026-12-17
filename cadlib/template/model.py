"""{{name}}: one-line description."""

from build123d import Box

from cadlib import features as F  # noqa: F401

# Every dimension that a requirement or a mating part depends on lives here. Override with `cad build {{name}} -p key=value`.
PARAMS = dict(
    size_x=40.0,
    size_y=30.0,
    size_z=10.0,
)

# Material key from printer.toml [materials]; optional "process", "filament", "slicer" (dict of Bambu process overrides).
PRINT = dict(material="pla")

# Optional section planes for renders: {"part name" or "assembly": ("x"|"y"|"z", offset)}.
SECTIONS = {}


def build(p, s):
    """Return {name: Part} in print orientation. `s` is cadlib.config.Settings (s.clearance("slide"), s.nozzle...)."""
    part = Box(p.size_x, p.size_y, p.size_z)
    return {"part": part}


# def assembly(p, s, parts):
#     """Optional: parts moved into assembled positions, for the assembly render and interference check."""
#     return {"part": parts["part"]}


# def plate(p, s, parts):
#     """Optional: bed position (x, y) of each part's bounding-box front-left corner, instead of the automatic layout."""
#     return {"part": (10.0, 10.0)}


# def measure(p, s, parts):
#     """Optional: numbers for `cad measure` while designing. Yield (label, value) or (label, shape_a, shape_b) for the
#     gap or overlap between two shapes."""
#     yield "part height", parts["part"].bounding_box().size.Z


def features(p, s, parts):
    """Yield named callouts for the review app's labels and walkthrough. Use the words the user should use."""
    bb = parts["part"].bounding_box()
    yield dict(name="top face", part="part", at=(0, 0, bb.max.Z), normal=(0, 0, 1), params=["size_z"],
               text="Upper face; the part is printed with the opposite face on the bed.")


def check(p, s, parts):
    """Yield (ok, message) per requirement, measured from the geometry. Prefix messages with the requirement id."""
    bb = parts["part"].bounding_box()
    yield abs(bb.size.X - p.size_x) < 0.01, f"R1 width {bb.size.X:.2f} mm (want {p.size_x})"
