"""Prepare reproducible local P0 sources. Does not run a CAD solver."""

import csv, json, hashlib
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from rank_probe import model
from residuals import paths, sketches, evaluate, shape


def extract(job):
    path, chosen = job
    result = []
    for idx, s in enumerate(sketches(path), 1):
        if idx not in chosen:
            continue
        c, rows = evaluate(s)
        if (
            s.get("suppressed")
            or not rows
            or not all(e != None and e <= 1e-7 and not w for k, e, w, op in rows)
        ):
            raise ValueError((path, idx))
        f, x, scale = model(c, rows)
        f(x)
        src = {
            "id": f"{path.stem}-{idx:03}",
            "source_hash": hashlib.sha256(
                json.dumps(s, sort_keys=True).encode()
            ).hexdigest(),
            "types": "".join(shape(e, "entityId")[0] for e in c["entities"]),
            "reference": x.tolist(),
            "scale": float(scale),
            "constraints": [v[-1] for v in rows],
            "components": chosen[idx],
        }
        result.append(src)
    return result


if __name__ == "__main__":
    with open("data/rank_cases.csv") as file:
        rows = list(csv.DictReader(file))
    jobs = [
        (
            p,
            {
                int(r["ordinal"]): int(r["components"])
                for r in rows
                if int(r["shard"]) == int(p.stem)
            },
        )
        for p in paths()
    ]
    with ProcessPoolExecutor(5) as pool:
        all_cases = sum(pool.map(extract, jobs), [])
    assert len(all_cases) == len(rows) == 1341
    Path("data/p0_sources.jsonl").write_text(
        "".join(json.dumps(c, sort_keys=True) + "\n" for c in all_cases)
    )
