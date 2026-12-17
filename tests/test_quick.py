import json

import pytest

from cadlib import config, quick
from cadlib.cli import main
from cadlib.config import ROOT
from cadlib.project import resolve_project

PLATE = '''
from build123d import Box, Cylinder, Pos

PARAMS = dict(hole_d=5.0, gap=2.0)


def build(p, s):
    return {"plate": Box(20, 10, 4) - Cylinder(p.hole_d / 2, 10), "peg": Box(4, 4, 4)}


def assembly(p, s, parts):
    return {"plate": parts["plate"], "peg": Pos(10 + p.gap + 2, 0, 0) * parts["peg"]}


def measure(p, s, parts):
    asm = assembly(p, s, parts)
    yield "peg clearance", asm["plate"], asm["peg"]
    yield "hole area", 3.14159 * p.hole_d ** 2 / 4
'''


@pytest.fixture(autouse=True)
def slicerless(monkeypatch):
    local = ROOT / ".tmp-test" / "printer.none.toml"
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_text('[printer]\nslicer = "none"\nbuild_volume = [256, 256, 256]\n')
    monkeypatch.setattr(config, "PRINTER_LOCAL_TOML", local)


@pytest.fixture
def plate(tmp_path):
    (tmp_path / "plate").mkdir()
    (tmp_path / "plate" / "model.py").write_text(PLATE)
    return tmp_path / "plate"


def test_measure_example_box():
    res = quick.measure(resolve_project("example-box"), sections=[("box", "z", 10.0)])
    assert res["parts"]["box"]["size"] == pytest.approx([64, 44, 32], abs=1e-3)
    assert res["parts"]["lid"]["size"] == pytest.approx([64, 44, 5], abs=1e-3)
    assert res["parts"]["box"]["min"][2] == pytest.approx(0, abs=1e-6) and res["parts"]["box"]["solids"] == 1
    assert res["assembly"]["lid"]["max"][2] == pytest.approx(34, abs=1e-3)
    (g,) = res["gaps"]
    assert {g["a"], g["b"]} == {"box", "lid"} and g["gap"] == pytest.approx(0, abs=1e-3)
    (sec,) = res["sections"]
    (region,) = sec["regions"]
    (hole,) = region["holes"]
    assert hole["box"]["size"][:2] == pytest.approx([60, 40], abs=1e-3)  # the cavity
    text = quick.format_measure(res)
    assert "box / lid: touching" in text and "section box z=10" in text


def test_measure_gap_overlap_hole_and_custom(plate):
    res = quick.measure(plate, sections=[("plate", "z", 2.0)])
    (g,) = res["gaps"]
    assert g["gap"] == pytest.approx(2.0)
    assert res["sections"][0]["regions"][0]["holes"][0]["diameter"] == pytest.approx(5.0)
    custom = {c["label"]: c for c in res["custom"]}
    assert custom["peg clearance"]["gap"] == pytest.approx(2.0)
    assert custom["hole area"]["value"] == pytest.approx(19.63, abs=0.01)

    res = quick.measure(plate, {"gap": -1.0})
    (g,) = res["gaps"]
    assert g["overlap_mm3"] == pytest.approx(1 * 4 * 4, rel=1e-3)
    assert g["overlap_box"]["size"] == pytest.approx([1, 4, 4], abs=1e-3)
    assert "OVERLAP 16 mm³" in quick.format_measure(res)


def test_measure_cli(plate, capsys):
    assert main(["measure", str(plate), "--json", "-p", "gap=3"]) == 0
    assert json.loads(capsys.readouterr().out)["gaps"][0]["gap"] == pytest.approx(3.0)
    assert main(["measure", str(plate), "--section", "nope:z=1"]) == 2
    assert main(["measure", str(plate), "--section", "plate:q=1"]) == 2


def test_preview_renders_only_pngs(plate):
    imgs = quick.preview(plate, log=lambda *_: None)
    assert sorted(i.name for i in imgs) == ["assembly.png", "peg.png", "plate.png"]
    assert all(i.parent == plate / "out" / "preview" and i.stat().st_size > 1000 for i in imgs)
    out = plate / "out"
    assert not any(out.glob("*.stl")) and not (out / "view.json").exists() and not (out / "report.md").exists()

    imgs = quick.preview(plate, only=["plate"], panels=["iso", "section"], focus=(0, 0, 2, 5), log=lambda *_: None)
    assert [i.name for i in imgs] == ["plate.png"]
    assert sorted(p.name for p in (out / "preview").glob("*.png")) == ["plate.png"]  # stale sheets cleared
    with pytest.raises(quick.UsageError):
        quick.preview(plate, only=["nope"], log=lambda *_: None)
