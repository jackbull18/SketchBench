"""Generate unsolved initial states. Geometry is stored in metres."""

import os

os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
import csv, gzip, json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
from residuals import values, quantity, Skip

TOL = 1e-7
GAP = 1e-5
DIMS = {"LENGTH", "DIAMETER"}


def system(src):
    x = np.array(src["reference"], float)
    offset = np.cumsum([0] + [dict(L=4, C=3, P=2)[t] for t in src["types"]]).tolist()
    scale = src["scale"]

    def residual(z, init=False):
        def get(i, key):
            t = src["types"][i]
            j = offset[i]
            a = complex(z[j], z[j + 1])
            if t == "L":
                b = complex(z[j + 2], z[j + 3])
                if abs(a - b) <= 1e-10:
                    raise Skip("invalid")
                if key == "entityId":
                    return "L", [a, b]
                return "P", [a if key == "startPointId" else b]
            if t == "C" and key == "entityId":
                if z[j + 2] <= 1e-10:
                    raise Skip("invalid")
                return "C", [a, z[j + 2]]
            return "P", [a]

        parts = []
        spans = []
        weights = []
        for k, r, p in src["constraints"]:
            args = {key: get(*ij) for key, ij in r.items()}
            start = len(parts)
            for j, a in enumerate(values(k, args, p)[0]):
                parts.append(a.real)
                if isinstance(a, complex):
                    parts.append(a.imag)
            spans.append(slice(start, len(parts)))
            weights.extend(
                [
                    1.0
                    if k in ("PARALLEL", "PERPENDICULAR")
                    or (k == "COINCIDENT" and j == 1 and a1 == len(parts) - 1)
                    else 1 / scale
                    for a1 in range(start, len(parts))
                ]
            )
        if init:
            return spans, np.array(weights)
        return np.asarray(parts)

    spans, w = residual(x, True)
    return x, offset, spans, w, residual


def jac(f, z, h):
    return np.column_stack(
        [(f(z + u) - f(z - u)) / (2 * h) for u in np.eye(len(z)) * h]
    )


def release(J, mask, block):
    # Orthogonal projection of target gradients onto the feasible tangent space.
    if mask.any():
        _, s, v = np.linalg.svd(J[mask], full_matrices=False)
        basis = v[s > s[0] * 1e-8]
        proj = J[block] - (J[block] @ basis.T) @ basis
    else:
        proj = J[block]
    _, s, v = np.linalg.svd(proj, full_matrices=False)
    if s[0] < 1e-7 * max(1, np.linalg.norm(J[block])):
        return None
    a = v[0]
    return a if a[np.argmax(abs(a))] > 0 else -a


def make(src):
    try:
        return generate(src)
    except Skip as e:
        return dict(source=src, cases=[], excluded=str(e)), Counter(
            {("source", "all", str(e)): 1}
        )


def generate(src):
    x, offset, spans, w, f = system(src)
    scale = src["scale"]
    ops = src["constraints"]

    def weighted(z):
        return f(z) * w

    def errors(z):
        a = f(z)
        return [
            float(
                max(abs(a[b]))
                if k == "COINCIDENT"
                and len(a[b]) == 2
                and all(
                    src["types"][i] == "L" and slot == "entityId"
                    for i, slot in r.values()
                )
                else np.linalg.norm(a[b])
            )
            for b, (k, r, p) in zip(spans, ops)
        ]

    ref = errors(x)
    if max(ref) > TOL:
        raise ValueError(src["id"])

    def valid(z):
        if not np.isfinite(z).all():
            return False
        for i, t in enumerate(src["types"]):
            j = offset[i]
            if t == "C" and z[j + 2] <= 1e-10:
                return False
            if t == "L" and np.linalg.norm(z[j : j + 2] - z[j + 2 : j + 4]) <= 1e-10:
                return False
        return True

    seed = 5249 + int(src["id"].replace("-", ""))
    rng = np.random.default_rng(seed)
    counts = Counter()
    out = []

    def attempt(method, z, level, index=None, **meta):
        if not valid(z):
            return "invalid"
        e = errors(z)
        broken = [i for i, v in enumerate(e) if v > TOL]
        if not broken or max(e) < GAP:
            return "weak"
        if index != None:
            if broken != [index]:
                return "leak"
            k, r, p = ops[index]
            if method == "dimension":
                d = quantity(p["length"])
                d0 = d + f(z)[spans[index]][0]
                if d0 <= 0:
                    return "invalid"
                meta.update(before=float(d0), after=d)
        modified = [
            i
            for i, j in enumerate(offset[:-1])
            if np.any(z[j : offset[i + 1]] != x[j : offset[i + 1]])
        ]
        out.append(
            dict(
                method=method,
                level=level,
                target=index,
                initial=z.tolist(),
                modified=modified,
                violations=broken,
                peak=max(e),
                others=max((v for i, v in enumerate(e) if i != index), default=0)
                if index != None
                else None,
                **meta,
            )
        )
        return "accepted"

    used = sorted({i for k, r, p in ops for i, key in r.values()})
    for method in ["global", "local"]:
        for trial in range(3):
            direction = rng.uniform(-1, 1, len(x))
            who = None
            if method == "local":
                who = int(rng.choice(used))
                direction[: offset[who]] = 0
                direction[offset[who + 1] :] = 0
            for level in (0.001, 0.01, 0.05, 0.1, 0.3):
                result = attempt(
                    method,
                    x + direction * level * scale,
                    level,
                    trial=trial,
                    entity=who,
                )
                counts[(method, str(level), result)] += 1
    J = jac(weighted, x, scale * 1e-6) * scale
    for idx, (k, r, p) in enumerate(ops):
        method = "dimension" if k in DIMS else "incremental"
        mask = np.ones(len(w), dtype=bool)
        mask[spans[idx]] = False
        v = release(J, mask, spans[idx])
        result = "no_first_order"
        if v is not None:

            def keep(z):
                return weighted(z)[mask]

            for level in (0.05, 0.01, 0.001):
                z = x + scale * level * v
                result = "correction_failed"
                for it in range(9):
                    if not valid(z):
                        result = "invalid"
                        break
                    g = keep(z)
                    if not len(g) or max(abs(g)) <= min(
                        1e-9, TOL / (4 * max(scale, 1))
                    ):
                        result = attempt(method, z, level, idx, iterations=it)
                        break
                    if it == 8:
                        break
                    step = np.linalg.lstsq(jac(keep, z, scale * 1e-6), -g, rcond=1e-8)[
                        0
                    ]
                    if np.linalg.norm(step) > scale * level:
                        break
                    z = z + step
                if result == "accepted":
                    break
        counts[(method, k, result)] += 1
    return dict(source=src, seed=seed, reference_peak=max(ref), cases=out), counts


if __name__ == "__main__":
    sources = list(
        map(json.loads, Path("data/p0_sources.jsonl").read_text().splitlines())
    )
    totals = Counter()
    with ProcessPoolExecutor(5) as pool, gzip.open("data/p0.jsonl.gz", "wt") as file:
        for data, counts in pool.map(make, sources, chunksize=4):
            print(json.dumps(data, allow_nan=False, separators=(",", ":")), file=file)
            totals.update(counts)
    with open("reports/p0_attempts.csv", "w", newline="") as f:
        wr = csv.writer(f, lineterminator="\n")
        wr.writerow(["method", "level_or_type", "outcome", "count"])
        for key, n in sorted(totals.items()):
            wr.writerow([*key, n])
    print(sum(totals.values()))
