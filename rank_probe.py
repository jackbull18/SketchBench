"""Independent first-order checks on a restricted subset. No solving."""

import csv, os

os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
import numpy as np
from residuals import (
    paths,
    sketches,
    values,
    shape,
    evaluate,
    Counter,
    ProcessPoolExecutor,
    Path,
    json,
)


def model(c, rows):
    start = []
    types = []
    scales = []
    for e in c["entities"]:
        if e["kind"] not in {
            "BTMSketchPoint/",
            "BTMSketchCurveSegment/BTCurveGeometryLine",
            "BTMSketchCurve/BTCurveGeometryCircle",
        }:
            return
        t, z = shape(e, "entityId")
        types.append((t, len(start)))
        start.extend([z[0].real, z[0].imag])
        if t == "C":
            start.append(z[1])
            scales.append(z[1])
        if t == "L":
            start.extend([z[1].real, z[1].imag])
            scales.append(abs(z[1] - z[0]))
    if len(start) > 120:
        return
    coords = np.array(start, dtype=float)
    scale = (
        np.median(scales)
        if scales
        else max(np.ptp(coords[::2]), np.ptp(coords[1::2]), 1e-4)
    )
    if scale < 1e-9:
        return
    ops = [row[-1] for row in rows]
    if any(k == "MIRROR" for k, r, p in ops):
        return

    def f(z):
        def get(i, slot):
            t, j = types[i]
            u = complex(z[j], z[j + 1])
            if t == "L":
                w = complex(z[j + 2], z[j + 3])
                if slot == "entityId":
                    return "L", [u, w]
                return "P", [w if slot == "endPointId" else u]
            if t == "C" and slot == "entityId":
                return "C", [u, z[j + 2]]
            return "P", [u]

        out = []
        for k, r, p in ops:
            args = {a: get(*ij) for a, ij in r.items()}
            if k == "LENGTH" and p.get("direction") != "MINIMUM":
                raise ValueError("branch")
            residual, _ = values(k, args, p)
            for v in residual:
                out.append(v.real)
                if isinstance(v, complex):
                    out.append(v.imag)
        return np.array(out)

    return f, coords, scale


def inspect(f, x, scale):
    ranks = []
    m = len(f(x))
    for frac in (1e-5, 1e-6):
        h = scale * frac
        j = np.column_stack(
            [(f(x + u) - f(x - u)) / (2 * h) for u in h * np.eye(len(x))]
        )
        norms = np.linalg.norm(j, axis=1)
        j /= np.where(norms > 1e-8, norms, 1)[:, None]
        sv = np.linalg.svd(j, compute_uv=False)
        ranks.extend(int((sv > sv[0] * tol).sum()) for tol in (1e-6, 1e-8))
    return m, ranks


def probe(job):
    path, chosen = job
    counts = Counter()
    cases = []
    for idx, s in enumerate(sketches(path), 1):
        if idx not in chosen:
            continue
        c, rows = evaluate(s)
        assert rows and all(
            v is not None and v <= 1e-7 and not w for k, v, w, op in rows
        )
        groups = list(range(len(c["entities"])))
        for k, v, w, (_, refs, p) in rows:
            ids = {groups[j] for j, slot in refs.values()}
            groups = [min(ids) if g in ids else g for g in groups]
        linked = len(set(groups)) == 1
        counts["connected_pool"] += int(linked)
        counts["connected_large_pool"] += int(linked and len(groups) >= 10)
        data = model(c, rows)
        if data is None:
            continue
        f, x, scale = data
        try:
            m, ranks = inspect(f, x, scale)
        except ValueError:
            continue
        counts["assessed"] += 1
        if len(set(ranks)) > 1:
            counts["unstable"] += 1
            continue
        r = ranks[0]
        counts["stable"] += 1
        counts["connected"] += int(linked)
        counts["connected_dependent"] += int(linked and r < m)
        rng = np.random.default_rng(int(path.stem) * 1000 + idx)
        changed = 0
        if r < m and m <= len(x):
            for j in range(3):
                _, other = inspect(f, x + rng.normal(size=len(x)) * scale * 1e-3, scale)
                if min(other) > r:
                    changed += 1
            counts["higher_off_solution_" + str(changed)] += 1
        cases.append(
            (
                int(path.stem),
                idx,
                len(groups),
                len(set(groups)),
                len(x),
                m,
                r,
                len(x) - r,
                m - r,
                changed,
            )
        )
        counts["dependent_rows"] += int(r < m)
        counts["m_gt_n"] += int(m > len(x))
        counts["row_deficit_despite_m_le_n"] += int(r < m <= len(x))
        counts["nullity_gt_three"] += int(len(x) - r > 3)
        counts["unreferenced_entities"] += int(
            len({i for _, _, _, (_, refs, _) in rows for i, t in refs.values()})
            < len(c["entities"])
        )
    return counts, cases


if __name__ == "__main__":
    with open("data/eligible.csv") as f:
        rows = list(csv.DictReader(f))
    jobs = [
        (
            p,
            {
                int(x["ordinal"])
                for x in rows
                if x["relaxed"] == "0" and int(x["shard"]) == int(p.stem)
            },
        )
        for p in paths()
    ]
    with ProcessPoolExecutor(5) as pool:
        data = list(pool.map(probe, jobs))
    out = sum((t for t, _ in data), Counter())
    with open("data/rank_cases.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            "shard ordinal entities components variables equations rank nullity dependent higher_off_solution".split()
        )
        for t, rows in data:
            w.writerows(rows)
    out["pool"] = sum(len(j) for p, j in jobs)
    Path("reports/rank.json").write_text(json.dumps(out, indent=2, sort_keys=True))
    print(out)
