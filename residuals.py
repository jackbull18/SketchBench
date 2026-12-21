"""Scalar residuals on stored coordinates, no conversion or solving."""

from references import (
    Path,
    ProcessPoolExecutor,
    Counter,
    json,
    math,
    hashlib,
    sketches,
    aliases,
    convert,
    shape,
    reflect,
)
import re

CORE = set(
    "COINCIDENT HORIZONTAL VERTICAL PARALLEL PERPENDICULAR TANGENT CONCENTRIC EQUAL FIX MIDPOINT MIRROR DISTANCE ANGLE RADIUS DIAMETER LENGTH".split()
)
SCALES = {
    "mm": 0.001,
    "cm": 0.01,
    "m": 1.0,
    "in": 0.0254,
    "inch": 0.0254,
    "ft": 0.3048,
    "deg": math.pi / 180,
    "rad": 1.0,
}


class Skip(Exception):
    pass


def quantity(expr, angular=False):
    m = re.fullmatch(
        r"\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*\*?\s*([a-zA-Z]+)\s*",
        str(expr),
    )
    if not m or m[2] not in SCALES or angular != (m[2] in ("deg", "rad")):
        raise Skip("expression")
    val = float(m[1]) * SCALES[m[2]]
    if not math.isfinite(val):
        raise Skip("expression")
    return val


def dot(x, y):
    return (x.conjugate() * y).real


def unit(w):
    if abs(w) < 1e-12:
        raise Skip("degenerate")
    return w / abs(w)


def norm(p, l):
    return dot(p - l[0], 1j * unit(l[1] - l[0]))


def radius(t, x):
    return (x[0], x[1]) if t == "C" else (x[2], abs(x[0] - x[2]))


def component(z, d):
    if d == "MINIMUM":
        return abs(z)
    if d == "HORIZONTAL":
        return abs(z.real)
    if d == "VERTICAL":
        return abs(z.imag)
    raise Skip("direction")


def values(k, r, p):
    # Returns equation components and whether branch information was relaxed.
    if k == "FIX":
        raise Skip("no_fix_target")
    if k == "MIRROR":
        if set(r) != {"localFirst", "localSecond", "localMirror"}:
            raise Skip("schema")
        a, b, t = [r[z] for z in ("localFirst", "localSecond", "localMirror")]
        if a[0] != b[0] or t[0] != "L":
            raise Skip("types")
        l = t[1]
        n = 1j * unit(l[1] - l[0])
        ax = n, dot(n, l[0])
        x, y = a[1], b[1]
        if a[0] == "C":
            return [reflect(ax, x[0]) - y[0], x[1] - y[1]], False
        zs = [y, y[1::-1] + y[2:]] if len(y) > 1 else [y]
        return min(
            ([reflect(ax, u) - v for u, v in zip(x, z)] for z in zs),
            key=lambda row: max(map(abs, row)),
        ), False
    if (
        k == "MIDPOINT"
        and len(r) == 3
        and "localMidpoint" in r
        and all(a[0] == "P" for a in r.values())
    ):
        return [
            r["localMidpoint"][1][0]
            - sum(t[1][0] for key, t in r.items() if key != "localMidpoint") / 2
        ], False
    data = sorted(r.values(), key=lambda a: "PLCA".index(a[0]))
    sig = "".join(a[0] for a in data)
    x, y = ([a[1] for a in data] + [None, None])[:2]
    d = p.get("direction")
    if k in ("RADIUS", "DIAMETER", "LENGTH", "DISTANCE"):
        val = quantity(p.get("length"))
    if k == "DISTANCE":
        val = abs(val)  # magnitude only, reported as relaxed
    if k in ("RADIUS", "DIAMETER") and sig in ("C", "A"):
        return [radius(sig, x)[1] * (2 if k == "DIAMETER" else 1) - val], False
    if k == "LENGTH" and sig == "L":
        return [component(x[1] - x[0], d) - val], False
    if k in ("HORIZONTAL", "VERTICAL") and sig in ("L", "PP"):
        z = x[1] - x[0] if sig == "L" else y[0] - x[0]
        return [z.imag if k == "HORIZONTAL" else z.real], False
    if sig == "PP":
        if k == "COINCIDENT":
            return [x[0] - y[0]], False
        if k == "DISTANCE":
            return [component(x[0] - y[0], d) - val], True
    if sig == "PL":
        if k == "COINCIDENT":
            return [norm(x[0], y)], False
        if k == "MIDPOINT":
            return [x[0] - (y[0] + y[1]) / 2], False
        if k == "DISTANCE" and d == "MINIMUM":
            return [abs(norm(x[0], y)) - val], True
    if sig in ("PC", "PA") and k == "COINCIDENT":
        center, rad = radius(sig[1], y)
        return [abs(x[0] - center) - rad], False
    if sig == "LL":
        a, b = x[1] - x[0], y[1] - y[0]
        w = unit(a).conjugate() * unit(b)
        if k == "PARALLEL":
            return [w.imag], False
        if k == "PERPENDICULAR":
            return [w.real], False
        if k == "EQUAL":
            return [abs(a) - abs(b)], False
        if k == "COINCIDENT":
            return [norm(x[0], y), w.imag], False
        if k == "ANGLE":
            target = quantity(p.get("angle"), True)
            return [
                math.acos(min(1.0, abs(w.real))) - math.acos(abs(math.cos(target)))
            ], True
        if k == "DISTANCE" and d == "MINIMUM":
            return [abs(norm(x[0], y)) - val, w.imag], True
    if sig in ("LC", "LA") and k == "TANGENT":
        center, rad = radius(sig[1], y)
        return [abs(norm(center, x)) - rad], True
    if sig in ("CC", "CA", "AA"):
        u, h = radius(sig[0], x)
        v, j = radius(sig[1], y)
        if k == "CONCENTRIC":
            return [u - v], False
        if k == "COINCIDENT":
            return [u - v, h - j], False
        if k == "EQUAL":
            return [h - j], False
        if k == "TANGENT":
            if abs(u - v) < 1e-12:
                raise Skip("degenerate")
            return [min(abs(abs(u - v) - h - j), abs(abs(u - v) - abs(h - j)))], True
    raise Skip("types")


def resolve(v, es, alias, conflicts):
    k = v["kind"]
    r = {key: (i, s) for key, i, s in v["refs"]}
    p = {}
    local = set()
    for param in v["raw"]["message"]["parameters"]:
        m = param["message"]
        key = m["parameterId"]
        if key.startswith("external") or "Query" in param["typeName"]:
            raise Skip("external")
        if key.startswith("local"):
            if key in local or m.get("value") in conflicts:
                raise Skip("ambiguous")
            local.add(key)
            if key not in r and m.get("value") in alias:
                r[key] = alias[m["value"]]
        else:
            p[key] = m.get("expression", m.get("value"))
    if local != set(r) or not r:
        raise Skip("unresolved")
    return k, r, p


def check(k, refs, p, es):
    r = {key: shape(es[i], s) for key, (i, s) in refs.items()}
    if not all(r.values()):
        raise Skip("shape")
    for t, x in r.values():
        if t == "L":
            unit(x[1] - x[0])
        if t in ("C", "A") and radius(t, x)[1] <= 1e-12:
            raise Skip("degenerate")
    row, relaxed = values(k, r, p)
    if not all(math.isfinite(abs(v)) for v in row):
        raise Skip("nonfinite")
    return max(map(abs, row)), relaxed


def evaluate(s):
    c = convert("", s)
    es = c["entities"]
    alias, conflicts = aliases(es)
    results = []
    for v in c["constraints"]:
        k = v["kind"]
        try:
            if k not in CORE:
                raise Skip("outside")
            if "duplicate" in c["issues"]:
                raise Skip("ambiguous")
            op = resolve(v, es, alias, conflicts)
            err, weak = check(*op, es)
            results.append((k, err, weak, op))
        except Skip as exc:
            results.append((k, None, str(exc), None))
    return c, results


def scan(path):
    totals = Counter()
    by = {k: Counter() for k in CORE}
    detail = []
    for i, s in enumerate(sketches(path), 1):
        c, rows = evaluate(s)
        totals["n"] += 1
        totals["records"] += len(rows)
        errs = []
        weak = False
        for k, err, flag, operation in rows:
            if k not in by:
                totals["outside"] += 1
                continue
            b = by[k]
            b["n"] += 1
            if err is None:
                b[flag] += 1
                continue
            b["checked"] += 1
            errs.append(err)
            weak |= flag
            if flag:
                b["relaxed"] += 1
            if k == "DISTANCE" and quantity(operation[2].get("length")) < 0:
                b["negative_targets"] += 1
            for e in (1e-9, 1e-7, 1e-5):
                if err <= e:
                    b[str(e)] += 1
        complete = bool(rows) and len(errs) == len(rows)
        good = complete and max(errs) <= 1e-7
        for label, select in [
            ("all", True),
            ("baseline", bool(rows) and not c["issues"]),
            ("active", not s.get("suppressed")),
        ]:
            if not select:
                continue
            for name, ok in [
                ("any_checked", bool(errs)),
                ("any_failure", any(z > 1e-7 for z in errs)),
                ("complete", complete),
                ("pass", good),
                ("no_relaxed", good and not weak),
                ("nontrivial", good and not weak and len(c["entities"]) >= 10),
            ]:
                totals[label + "_" + name] += int(ok)
            for e in (1e-9, 1e-5):
                totals[label + "_pass_" + str(e)] += int(complete and max(errs) <= e)
        if good and not s.get("suppressed"):
            detail.append((int(path.stem), i, len(c["entities"]), len(rows), int(weak)))
    return totals, by, detail


def paths():
    d = Path("data/audit")
    base = json.loads(Path("reports/audit.json").read_text())
    ps = sorted(d.glob("???.zst"))
    if len(ps) != 128 or any(
        hashlib.sha256(p.read_bytes()).hexdigest() != base["hashes"][p.name] for p in ps
    ):
        raise ValueError("sample mismatch")
    return ps


if __name__ == "__main__":
    with ProcessPoolExecutor(5) as pool:
        results = list(pool.map(scan, paths()))
    totals = sum((r[0] for r in results), Counter())
    assert totals["n"] == 32000 and totals["records"] == 739642
    by = {k: sum((r[1][k] for r in results), Counter()) for k in CORE}
    totals["checked"] = sum(b["checked"] for b in by.values())
    totals["pass_rows"] = sum(b["1e-07"] for b in by.values())
    Path("reports/residuals.json").write_text(
        json.dumps(dict(totals=totals, by_type=by), indent=2, sort_keys=True)
    )
    Path("data/eligible.csv").write_text(
        "shard,ordinal,entities,constraints,relaxed\n"
        + "".join(",".join(map(str, x)) + "\n" for _, _, rows in results for x in rows)
    )
    print(totals)
