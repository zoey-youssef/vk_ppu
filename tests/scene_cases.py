"""What the systems' renderer tests share (tests/genesis/planes_test.py, ...): drawing made-up
video memory with a system's test program and comparing it with a redraw on the CPU. Runs from the
repository root.

A case is an object with `files` ({name: bytes}, the dump), `width` and `height`.
"""

import importlib.util
import subprocess
import sys
from pathlib import Path

from png import write_png

spec = importlib.util.spec_from_file_location("check_scene", "tools/dump/check-scene.py")
check_scene = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_scene)


def run(title, program_name, cases, options, compare, kind):
    """Draws each of cases() ((name, case, expected rows)) with the program, with validation, and
    compares the pictures exactly. `options(case)` are the program's options for the case. Returns
    the exit status."""
    root = Path("build/web" if kind == "web" else "build") / program_name
    program = ["node", root / f"{program_name}.zgal.main.js"] if kind == "web" else [root / program_name]
    out = Path("build/screenshots-web" if kind == "web" else "build/screenshots") / program_name
    failed, total = [], 0
    for name, case, rows in cases():
        total += 1
        directory = out / name.replace(" ", "_").replace(",", "")
        for file, data in case.files.items():
            (root / "assets").mkdir(parents=True, exist_ok=True)
            (root / "assets" / file).write_bytes(data)
        expected, received = directory / "expected.png", directory / "received.png"
        write_png(expected, case.width, case.height, rows)
        received.unlink(missing_ok=True)
        capture = ["--frames", "1", "--capture", received, "--validation"]
        ok = (
            subprocess.run([*program, *options(case), *capture], check=False).returncode == 0
            and subprocess.run([compare, expected, received], check=False).returncode == 0
        )
        print(f"{'ok  ' if ok else 'FAIL'} {title}: {name}", flush=True)
        if not ok:
            failed.append(name)
    print(f"{title}: {total - len(failed)}/{total} cases ok", end="")
    print(f"; failed: {', '.join(failed)}" if failed else "")
    return 1 if failed else 0


def main(usage, title, program_name, cases, options):
    """The command line every renderer test has (see `usage`, its docstring)."""
    if len(sys.argv) == 3 and sys.argv[2] in ("native", "web"):
        sys.exit(run(title, program_name, cases, options, sys.argv[1], sys.argv[2]))
    else:
        sys.exit(usage)
