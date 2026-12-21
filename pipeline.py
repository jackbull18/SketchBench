"""Build a fresh run from the pinned sample or an existing P0 archive."""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="New run directory")
    parser.add_argument(
        "--start",
        choices=("fetch", "clean", "generate", "verify", "export"),
        default="fetch",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=ROOT,
        help="Prior run containing data/ and reports/",
    )
    parser.add_argument(
        "--sets",
        nargs="+",
        choices=("smoke", "focused", "p0"),
        default=["smoke", "focused", "p0"],
    )
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    (out / "data").mkdir()
    (out / "reports").mkdir()

    def copy(name):
        shutil.copyfile(args.input / name, out / name)

    shutil.copyfile(ROOT / "reports/audit.json", out / "reports/audit.json")
    if args.start == "clean":
        (out / "data/audit").mkdir()
        for path in (args.input / "data/audit").glob("???.zst"):
            copy("data/audit/" + path.name)
    if args.start in ("generate", "verify"):
        copy("data/p0_sources.jsonl")
    if args.start == "verify":
        copy("data/p0.jsonl.gz")
        copy("reports/p0_attempts.csv")
    if args.start == "export":
        for name in args.sets:
            copy(f"data/{name}.jsonl.gz")

    def run(script, *params):
        print("Running", script, *params, flush=True)
        subprocess.run(
            [sys.executable, str(ROOT / script), *params], cwd=out, check=True
        )

    stages = {
        "fetch": [("fetch.py", "raw")],
        "clean": [("residuals.py",), ("rank_probe.py",), ("p0_sources.py",)],
        "generate": [("p0.py",)],
        "verify": [("p0_verify.py",), ("p0_select.py",)],
        "export": [],
    }
    for stage in list(stages)[list(stages).index(args.start) :]:
        for step in stages[stage]:
            run(*step)
    summary = {}
    for name in dict.fromkeys(args.sets):
        src = f"data/{name}.jsonl.gz"
        dest = f"Replay-{name}.zip"
        run("replay_preflight.py", src, dest)
        with zipfile.ZipFile(out / dest) as z:
            stats = json.loads(z.read("summary.json"))
            files = {entry for entry in z.namelist() if entry.endswith(".replay")}
            index = {
                json.loads(line)["file"] for line in z.read("index.jsonl").splitlines()
            }
            if (
                z.testzip()
                or files != index
                or len(files) != stats["total"]
                or not files
            ):
                raise ValueError(dest)
            summary[name] = stats
    (out / "reports/replay_preflight.json").write_text(json.dumps(summary, indent=2))
    paths = sorted([*out.glob("*.zip"), *(out / "data").glob("*.gz")])
    (out / "SHA256SUMS").write_text(
        "".join(
            f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(out).as_posix()}\n"
            for p in paths
        )
    )
    print("Complete", out)


if __name__ == "__main__":
    main()
