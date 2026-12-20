import json
import threading
import urllib.request

import pytest

from cadlib.review import add_reply, apply_submission, format_threads, load_threads
from cadlib.review.server import ReviewServer

PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "demo"
    (p / "out").mkdir(parents=True)
    (p / "out" / "view.json").write_text(json.dumps({"commit": "abc", "dirty": False, "built_at": "now", "parts": {}}))
    (p / "out" / "part.stl").write_text("solid x\nendsolid x\n")
    return p


def test_submission_creates_threads_and_replies(project):
    anchor = {"kind": "circle", "part": "lid", "point": [1, 2, 3], "normal": [0, 0, 1], "radius": 4.0,
              "parts": ["lid", "box"], "view": "assembly", "frame": "part"}
    created, _ = apply_submission(project, {"new": [{"text": "too thin", "anchor": anchor, "screenshot": PNG},
                                                    {"text": "   "}]}, {"commit": "abc"})
    assert [t["id"] for t in created] == [1]
    assert (project / "review" / "shots" / "1.png").read_bytes().startswith(b"\x89PNG")
    add_reply(project, 1, "Thickened to 2 mm", "resolved")
    _, replied = apply_submission(project, {"replies": [{"id": 1, "text": "still thin"}]}, None)
    t = load_threads(project)[0]
    assert replied and t["status"] == "open" and [m["by"] for m in t["messages"]] == ["user", "claude", "user"]
    text = format_threads(project, [t])
    assert "#1 OPEN [lid] circle r=4.0 mm at (1.0, 2.0, 3.0) (also touches box)" in text
    assert "claude: Thickened to 2 mm" in text and "shots/1.png" in text


def test_pin_snap_is_printed(project):
    anchor = {"kind": "point", "part": "lid", "point": [1, 2, 3], "normal": [0, 0, 1], "snap": "center ⌀5.00",
              "view": "print", "frame": "part"}
    created, _ = apply_submission(project, {"new": [{"text": "move this hole", "anchor": anchor}]}, None)
    assert "[lid] point (1.0, 2.0, 3.0) snapped to center ⌀5.00 normal" in format_threads(project, created)


def test_server_round_trip(project):
    srv = ReviewServer(project, 0, keep_running=False)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{port}"
    state = json.loads(urllib.request.urlopen(f"{base}/api/state").read())
    assert state["project"] == "demo" and state["view"]["commit"] == "abc" and state["threads"] == []
    assert urllib.request.urlopen(f"{base}/out/part.stl").read().startswith(b"solid")
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(f"{base}/out/../out/view.json/../../../etc/passwd")
    body = json.dumps({"new": [{"text": "general note", "anchor": None}]}).encode()
    req = urllib.request.Request(f"{base}/api/send", body, {"Content-Type": "application/json"})
    resp = json.loads(urllib.request.urlopen(req).read())
    assert resp["created"] == [1] and resp["closing"] and resp["threads"][0]["build"]["commit"] == "abc"
    th.join(timeout=5)
    assert not th.is_alive()
    srv.server_close()


def test_native_app_sends_and_the_review_ends(project, tmp_path, capsys):
    import sys

    from cadlib.review.server import serve
    # Stands in for the native app: post one comment to the server it was given, as Send does.
    fake = tmp_path / "fake_app.py"
    fake.write_text(
        "import json, sys, urllib.request\n"
        "server = sys.argv[sys.argv.index('--server') + 1]\n"
        "body = json.dumps({'new': [{'text': 'from native', 'anchor': None}]}).encode()\n"
        "req = urllib.request.Request(server + '/api/send', body, {'Content-Type': 'application/json'})\n"
        "assert json.loads(urllib.request.urlopen(req).read())['closing']\n")
    th = threading.Thread(target=serve, args=(project, 0), kwargs={"native": [sys.executable, str(fake)]}, daemon=True)
    th.start()
    th.join(timeout=20)
    assert not th.is_alive()
    out = capsys.readouterr().out
    assert "1 new comment(s)" in out and "from native" in out and "closed without sending" not in out


def test_closing_the_native_app_ends_the_review(project, capsys):
    import sys

    from cadlib.review.server import serve
    th = threading.Thread(target=serve, args=(project, 0), kwargs={"native": [sys.executable, "-c", "pass"]}, daemon=True)
    th.start()
    th.join(timeout=20)
    assert not th.is_alive()
    assert "closed without sending" in capsys.readouterr().out


def test_topology_exports_snap_features():
    from build123d import Box, Cylinder

    from cadlib.topology import topology

    t = topology(Box(20, 20, 10) - Cylinder(3, 20))
    assert len(t["vertices"]) == 8 + 2  # box corners + one seam vertex per hole circle
    circles = [e for e in t["edges"] if e["t"] == "circle"]
    assert len(circles) == 2 and all(c["r"] == 3 and c["full"] for c in circles)
    assert {f["t"] for f in t["faces"]} == {"plane", "cyl"}
    assert next(f for f in t["faces"] if f["t"] == "cyl")["r"] == 3


def test_feature_normalization():
    from types import SimpleNamespace

    from build123d import Box

    from cadlib.project import _feature

    part = Box(10, 10, 10)
    top = part.faces().sort_by()[-1]
    f = _feature(dict(name="top", part="p", at=top, params=["a"], text="t"), {"p": part}, SimpleNamespace(a=3))
    assert f["point"] == [0, 0, 5] and f["normal"] == [0, 0, 1] and f["params"] == {"a": 3}
    with pytest.raises(KeyError):
        _feature(dict(name="x", part="nope", at=(0, 0, 0)), {"p": part}, SimpleNamespace())


def test_open_studio_endpoint(project, monkeypatch):
    from cadlib import bambu

    opened = []
    monkeypatch.setattr(bambu, "open_in_studio", opened.append)
    srv = ReviewServer(project, 0, keep_running=True)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/api/open-studio"
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(urllib.request.Request(url, b"", method="POST"))
    assert err.value.code == 404 and "cad build" in json.loads(err.value.read())["error"]
    target = bambu.project_3mf(project)
    target.parent.mkdir(parents=True)
    target.write_bytes(b"3mf")
    assert json.loads(urllib.request.urlopen(urllib.request.Request(url, b"", method="POST")).read())["ok"]
    assert opened == [target]
    srv.shutdown()
    srv.server_close()
