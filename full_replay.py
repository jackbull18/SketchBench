"""Resumable independent full-shard P0 conversion. Run in a dedicated directory."""

import argparse
import gzip
import hashlib
import json
import shutil
import subprocess
import tarfile
import zipfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from p0 import make
from p0_verify import decode, error, require, verify
from rank_probe import inspect, model
from replay_preflight import export
from residuals import Skip, evaluate, shape

ROOT = Path(__file__).resolve().parent


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def candidate(s, key):
    if s.get("suppressed") or not s["constraints"] or len(s["entities"]) > 60:
        return "inactive_empty_or_large"
    c, rows = evaluate(s)
    if not rows or not all(
        e is not None and e <= 1e-7 and not w for k, e, w, op in rows
    ):
        return "not_strict"
    data = model(c, rows)
    if data is None:
        return "outside_model"
    f, x, scale = data
    try:
        _, ranks = inspect(f, x, scale)
    except ValueError:
        return "rank_domain"
    if len(set(ranks)) != 1:
        return "unstable"
    groups = list(range(len(c["entities"])))
    for _, _, _, (_, refs, _) in rows:
        ids = {groups[j] for j, _ in refs.values()}
        groups = [min(ids) if g in ids else g for g in groups]
    src = {
        "id": key,
        "source_hash": hashlib.sha256(
            json.dumps(s, sort_keys=True).encode()
        ).hexdigest(),
        "types": "".join(shape(e, "entityId")[0] for e in c["entities"]),
        "reference": x.tolist(),
        "scale": float(scale),
        "constraints": [v[-1] for v in rows],
        "components": len(set(groups)),
    }
    src = json.loads(json.dumps(src, sort_keys=True, allow_nan=False))
    batch, _ = make(src)
    if not batch["cases"]:
        return "no_cases"
    ref = decode(src, src["reference"])
    require(max(error(op, ref) for op in src["constraints"]) <= 1e-7, "reference")
    for case in batch["cases"]:
        verify(src, ref, case)
    return batch


def build(raw, cache, log):
    cnt = Counter()
    tmp = cache.with_suffix(".tmp")
    subprocess.run(["zstd", "-qt", str(raw)], check=True)
    with (
        gzip.open(tmp, "wt", compresslevel=2) as out,
        log.open("w") as issues,
        subprocess.Popen(["zstd", "-dcq", str(raw)], stdout=subprocess.PIPE) as proc,
    ):
        with tarfile.open(fileobj=proc.stdout, mode="r|", bufsize=1 << 20) as tar:
            for m in tar:
                if not m.isfile() or not m.name.endswith(".json"):
                    continue
                try:
                    items = json.load(tar.extractfile(m))
                except ValueError:
                    cnt["invalid_json"] += 1
                    print(json.dumps([m.name, "invalid_json"]), file=issues)
                    continue
                for i, s in enumerate(items):
                    if not s["entities"]:
                        continue
                    cnt["nonempty"] += 1
                    key = f"{raw.stem}-{cnt['nonempty']:03d}"
                    try:
                        batch = candidate(s, key)
                    except (
                        KeyError,
                        IndexError,
                        TypeError,
                        ValueError,
                        ArithmeticError,
                        Skip,
                    ) as exc:
                        cnt["exception"] += 1
                        print(
                            json.dumps(
                                [key, m.name, i, type(exc).__name__, str(exc)[:120]]
                            ),
                            file=issues,
                        )
                        continue
                    if isinstance(batch, str):
                        cnt[batch] += 1
                    else:
                        cnt["models"] += 1
                        cnt["cases"] += len(batch["cases"])
                        print(
                            json.dumps(batch, allow_nan=False, separators=(",", ":")),
                            file=out,
                        )
                    if cnt["nonempty"] % 20000 == 0:
                        print(raw.stem, dict(cnt), flush=True)
        while proc.stdout.read(1 << 20):
            pass
        require(proc.wait() == 0, "decompress")
    require(cnt["nonempty"] > 0, "empty shard")
    cnt["sha256"] = digest(raw)
    cache.with_suffix(".json").write_text(json.dumps(cnt, indent=2))
    tmp.replace(cache)


def process(root, n):
    stem = f"{n:03d}"
    raw = root / (stem + ".zst")
    cache = root / (stem + ".jsonl.gz")
    final = root / ("Replay-" + stem + ".zip")
    done = root / (stem + ".done.json")
    if done.exists():
        saved = json.loads(done.read_text())
        require(digest(final) == saved["zip_sha256"], "changed archive")
        return saved
    if not cache.exists():
        downloaded = not raw.exists()
        if downloaded:
            tmp = raw.with_suffix(".download")
            subprocess.run(
                [
                    "curl",
                    "-fsSL",
                    "--retry",
                    "5",
                    "--max-time",
                    "1200",
                    "-o",
                    str(tmp),
                    f"https://sketchgraphs.cs.princeton.edu/shards/shard_{stem}_of_128.tar.zst",
                ],
                check=True,
            )
            tmp.replace(raw)
        with raw.open("rb") as f:
            size = (32 if n in (6, 7) else 2) << 20
            require(
                hashlib.sha256(f.read(size)).hexdigest()
                == json.loads((ROOT / "reports/audit.json").read_text())["hashes"][
                    raw.name
                ],
                "prefix",
            )
        build(raw, cache, root / (stem + ".issues.jsonl"))
        if downloaded:
            raw.unlink()
    counts = json.loads(cache.with_suffix(".json").read_text())
    tmp = final.with_suffix(".partial")
    tmp.unlink(missing_ok=True)
    export(cache, tmp)
    with zipfile.ZipFile(tmp) as z:
        stats = json.loads(z.read("summary.json"))
        require(
            z.testzip() is None
            and stats.get("total", 0)
            == counts.get("cases", 0)
            == len(z.namelist()) - 2,
            "archive",
        )
    tmp.replace(final)
    saved = {"shard": n, "scan": counts, "replay": stats, "zip_sha256": digest(final)}
    temp = done.with_suffix(".tmp")
    temp.write_text(json.dumps(saved, indent=2))
    temp.replace(done)
    return saved


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("output", type=Path)
    p.add_argument("--first", type=int, default=1)
    p.add_argument("--last", type=int, default=128)
    p.add_argument("--workers", type=int, default=2)
    a = p.parse_args()
    require(1 <= a.first <= a.last <= 128 and a.workers > 0, "range")
    a.output.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(a.workers) as pool:
        queue = iter(range(a.first, a.last + 1))
        active = set()
        while True:
            while (
                len(active) < a.workers and shutil.disk_usage(a.output).free > 3 << 30
            ):
                i = next(queue, None)
                if i is None:
                    break
                active.add(pool.submit(process, a.output, i))
            if not active:
                require(next(queue, None) is None, "disk reserve reached")
                break
            task = next(as_completed(active))
            active.remove(task)
            print(task.result(), flush=True)
