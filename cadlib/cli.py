"""`cad` command line: new, build, preview, measure, open, review, comments, reply, profiles, list."""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import bambu
from .config import PROJECT_DIRS, ROOT
from .project import parse_overrides, resolve_project, run_build

TEMPLATE = Path(__file__).parent / "template"


def cmd_new(a) -> int:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", a.name):
        print("project names are lowercase-kebab-case", file=sys.stderr)
        return 2
    dest = (ROOT / "private" if a.private else ROOT / "projects") / a.name
    if dest.exists():
        print(f"{dest} already exists", file=sys.stderr)
        return 1
    shutil.copytree(TEMPLATE, dest)
    for f in dest.rglob("*"):
        if f.is_file():
            f.write_text(f.read_text().replace("{{name}}", a.name))
    print(dest.relative_to(ROOT))
    return 0


def cmd_build(a) -> int:
    project = resolve_project(a.project)
    res = run_build(project, parse_overrides(a.param or []), do_render=not a.no_render, do_slice=not a.no_slice)
    print((project / "out" / "report.md").read_text())
    if a.open and res.slice and res.slice.project_3mf:
        bambu.open_in_studio(res.slice.project_3mf)
    return 1 if res.status == "FAIL" else 0


def cmd_preview(a) -> int:
    from . import quick
    from .render import VIEWS
    panels = a.views.split(",") if a.views else None
    bad = [v for v in panels or [] if v not in VIEWS and v != "section"]
    if bad:
        print(f"unknown view(s) {bad}; choose from {', '.join([*VIEWS, 'section'])}", file=sys.stderr)
        return 2
    try:
        quick.preview(resolve_project(a.project), parse_overrides(a.param or []), only=a.part, panels=panels,
                      section=quick.parse_plane(a.section) if a.section else None,
                      focus=quick.parse_point(a.focus) if a.focus else None)
    except quick.UsageError as e:
        print(e, file=sys.stderr)
        return 2
    return 0


def cmd_measure(a) -> int:
    from . import quick
    try:
        sections = []
        for spec in a.section or []:
            part, _, plane = spec.partition(":")
            sections.append((part, *quick.parse_plane(plane)))
        res = quick.measure(resolve_project(a.project), parse_overrides(a.param or []), sections, gaps=not a.no_gaps)
    except quick.UsageError as e:
        print(e, file=sys.stderr)
        return 2
    print(quick.to_json(res) if a.json else quick.format_measure(res))
    return 0


def cmd_open(a) -> int:
    project = resolve_project(a.project)
    out = project / "out"
    if a.step:
        steps = sorted(out.glob("*.step"))
        if not steps or not shutil.which("freecad"):
            print("no STEP files (run `uv run cad build` first) or FreeCAD not installed", file=sys.stderr)
            return 1
        subprocess.Popen(["freecad", *map(str, steps)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return 0
    target = bambu.project_3mf(project)
    if not target.exists():
        print("no sliced project yet; run `uv run cad build` first", file=sys.stderr)
        return 1
    bambu.open_in_studio(target)
    print(f"opened {target.relative_to(ROOT)}")
    return 0


NATIVE = ROOT / "review-native"


def native_app() -> list[str] | None:
    """Builds the experimental native review app if needed and returns its command line."""
    exe = NATIVE / "target" / "release" / ("cad-review.exe" if sys.platform == "win32" else "cad-review")
    if shutil.which("cargo"):
        if not exe.exists():
            print("building the native review app (the first build takes a few minutes)...", file=sys.stderr, flush=True)
        r = subprocess.run(["cargo", "build", "--release", "--quiet", "--manifest-path", str(NATIVE / "Cargo.toml")],
                           stdout=sys.stderr)
        if r.returncode != 0:
            return None
    elif not exe.exists():
        print("the native review app needs Rust (cargo) to build; see review-native/README.md", file=sys.stderr)
        return None
    return [str(exe)]


def cmd_review(a) -> int:
    from .review.server import serve
    project = resolve_project(a.project)
    if not (project / "out" / "view.json").exists():
        print("no build yet; run `uv run cad build` first", file=sys.stderr)
        return 1
    native = None
    if a.native:
        native = native_app()
        if native is None:
            return 1
    try:
        serve(project, a.port, open_browser=not a.no_open, keep_running=a.keep, native=native)
    except OSError as e:
        print(f"could not start the review server: {e}. Is another review of this project still running?",
              file=sys.stderr)
        return 1
    return 0


def cmd_comments(a) -> int:
    from .review import format_threads, load_threads
    project = resolve_project(a.project)
    threads = [t for t in load_threads(project) if a.all or t["status"] == "open"]
    print(format_threads(project, threads) if threads else "no open comments")
    return 0


def cmd_reply(a) -> int:
    from .review import add_reply, format_thread
    project = resolve_project(a.project)
    status = "resolved" if a.resolve else "open" if a.reopen else None
    print(format_thread(project, add_reply(project, a.id, a.text, status)))
    return 0


def cmd_profiles(a) -> int:
    for n in bambu.list_profiles(a.kind, a.pattern or ""):
        print(n)
    return 0


def cmd_list(a) -> int:
    for d in sorted(d for base in PROJECT_DIRS if base.is_dir() for d in base.iterdir()):
        if (d / "model.py").exists():
            rep = d / "out" / "report.md"
            status = re.search(r"Overall: \*\*(\w+)\*\*", rep.read_text()).group(1) if rep.exists() else "not built"
            print(f"{d.name:30s} {status:10s} {d.parent.name}/")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="cad", description="Code-driven CAD for 3D printing")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("new", help="create projects/<name> (or private/<name>) from the template")
    s.add_argument("name")
    s.add_argument("--private", action="store_true", help="create it under the gitignored private/ folder")
    s.set_defaults(fn=cmd_new)

    s = sub.add_parser("build", help="build, export, check, render and slice a project")
    s.add_argument("project", help="project name under projects/ or private/, or a path")
    s.add_argument("-p", "--param", action="append", metavar="KEY=VALUE", help="override a PARAMS entry")
    s.add_argument("--no-render", action="store_true")
    s.add_argument("--no-slice", action="store_true")
    s.add_argument("--open", action="store_true", help="open the sliced project in Bambu Studio afterwards")
    s.set_defaults(fn=cmd_build)

    s = sub.add_parser("preview", help="build and render PNGs only, to out/preview/ (no export, checks or slice)")
    s.add_argument("project")
    s.add_argument("-p", "--param", action="append", metavar="KEY=VALUE", help="override a PARAMS entry")
    s.add_argument("--part", action="append", help="render only this part (repeatable; 'assembly' for the assembly)")
    s.add_argument("--views", metavar="V,V", help="panels for part sheets: iso, iso_below, front, back, left, right, "
                   "top, bottom, section (default: the build's six)")
    s.add_argument("--section", metavar="AXIS=OFFSET", help="section plane, e.g. z=5 (default: SECTIONS or mid-Y)")
    s.add_argument("--focus", metavar="X,Y,Z[,R]", help="frame the camera on a cube of half-size R (default 10) "
                   "around a point (print frame for parts, assembly frame for the assembly)")
    s.set_defaults(fn=cmd_preview)

    s = sub.add_parser("measure", help="print bounding boxes, gaps/overlaps, cross-sections and the model's measure()")
    s.add_argument("project")
    s.add_argument("-p", "--param", action="append", metavar="KEY=VALUE", help="override a PARAMS entry")
    s.add_argument("--section", action="append", metavar="PART:AXIS=OFFSET",
                   help="cross-section of a part in its print frame, e.g. box:z=10 (repeatable)")
    s.add_argument("--no-gaps", action="store_true", help="skip the pairwise gap/overlap between assembled parts")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_measure)

    s = sub.add_parser("open", help="open the latest build in Bambu Studio (or STEP files in FreeCAD)")
    s.add_argument("project")
    s.add_argument("--step", action="store_true", help="open STEP files in FreeCAD instead")
    s.set_defaults(fn=cmd_open)

    s = sub.add_parser("review", help="open the 3D review app; exits with the comments when you press Send")
    s.add_argument("project")
    s.add_argument("--port", type=int, help="default is stable per project")
    s.add_argument("--no-open", action="store_true", help="don't launch a browser")
    s.add_argument("--keep", action="store_true", help="keep serving after comments are sent")
    s.add_argument("--native", action="store_true", help="open the experimental native app instead of a browser tab")
    s.set_defaults(fn=cmd_review)

    s = sub.add_parser("comments", help="print review threads (open ones by default)")
    s.add_argument("project")
    s.add_argument("--all", action="store_true")
    s.set_defaults(fn=cmd_comments)

    s = sub.add_parser("reply", help="reply to a review thread as Claude")
    s.add_argument("project")
    s.add_argument("id", type=int)
    s.add_argument("text")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--resolve", action="store_true")
    g.add_argument("--reopen", action="store_true")
    s.set_defaults(fn=cmd_reply)

    s = sub.add_parser("profiles", help="list Bambu Studio presets")
    s.add_argument("kind", choices=bambu.KINDS)
    s.add_argument("pattern", nargs="?", help="regex filter")
    s.set_defaults(fn=cmd_profiles)

    s = sub.add_parser("list", help="list projects and their last build status")
    s.set_defaults(fn=cmd_list)

    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
