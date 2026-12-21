"""Standalone acceptance checks using real vectors, without generator equations."""

import math, re, gzip, json, csv, hashlib
from collections import Counter, defaultdict
from pathlib import Path


def require(b, msg):
    if not b:
        raise ValueError(msg)


def length(p):
    m = re.fullmatch(r"\s*([0-9.eE+\-]+)\s*\*?\s*([a-z]+)\s*", p["length"])
    return (
        float(m[1])
        * {"mm": 0.001, "m": 1, "cm": 0.01, "in": 0.0254, "inch": 0.0254, "ft": 0.3048}[
            m[2]
        ]
    )


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def direction(l):
    v = sub(l[2:], l)
    d = math.hypot(*v)
    return (v[0] / d, v[1] / d)


def cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def decode(s, z):
    require(all(math.isfinite(x) for x in z), "finite")
    entities = []
    start = 0
    for t in s["types"]:
        n = {"L": 4, "C": 3, "P": 2}[t]
        a = z[start : start + n]
        start += n
        require(len(a) == n, "shape")
        if t == "L":
            require(math.dist(a[:2], a[2:]) > 1e-10, "line")
        if t == "C":
            require(a[2] > 1e-10, "circle")
        entities.append(a)
    require(start == len(z), "size")
    return entities


def error(op, es, override=None):
    k, refs, p = op

    def get(i, slot):
        a = es[i]
        if slot == "entityId":
            return a
        if slot == "endPointId":
            return a[2:]
        require(slot in ("startPointId", "centerId"), "slot")
        return a[:2]

    r = {key: get(*ij) for key, ij in refs.items()}
    args = sorted(r.values(), key=len)
    a = args[0]
    b = args[-1]
    if k in ("LENGTH", "DIAMETER"):
        d = override if override != None else length(p)
        return abs((math.dist(a[:2], a[2:]) if k == "LENGTH" else 2 * a[2]) - d)
    if k in ("HORIZONTAL", "VERTICAL"):
        j = int(k == "HORIZONTAL")
        return abs(a[j] - (a[2 + j] if len(a) == 4 else b[j]))
    if k == "COINCIDENT":
        if len(b) == 2:
            return math.dist(a, b)
        if len(b) == 3:
            return abs(math.dist(a, b[:2]) - b[2])
        dist = abs(cross(direction(b), sub(a, b)))
        return (
            dist if len(a) == 2 else max(dist, abs(cross(direction(a), direction(b))))
        )
    if k == "MIDPOINT":
        if len(r) == 3:
            m = r.pop("localMidpoint")
            u, v = r.values()
        else:
            m, u, v = a, b[:2], b[2:]
        return math.dist(m, [(x + y) * 0.5 for x, y in zip(u, v)])
    if k == "EQUAL":
        if len(a) == 3:
            return abs(a[2] - b[2])
        return abs(math.dist(a[:2], a[2:]) - math.dist(b[:2], b[2:]))
    if k == "PARALLEL":
        return abs(cross(direction(a), direction(b)))
    if k == "PERPENDICULAR":
        return abs(sum(x * y for x, y in zip(direction(a), direction(b))))
    raise ValueError(k)


def verify(s, ref, c):
    es = decode(s, c["initial"])
    ops = s["constraints"]
    changed = [j for j, (a, b) in enumerate(zip(es, ref)) if a != b]
    require(changed == c["modified"] and changed, "modified")
    if c["method"] == "local":
        require(changed == [c["entity"]], "local")
    errs = [error(op, es) for op in ops]
    bad = [i for i, e in enumerate(errs) if e > 1e-7]
    require(bad == c["violations"] and max(errs) >= 1e-5, "violations")
    require(
        math.isclose(max(errs), c["peak"], abs_tol=1e-12),
        (s["id"], max(errs), c["peak"], ops[errs.index(max(errs))][0]),
    )
    i = c["target"]
    if c["method"] in ("dimension", "incremental"):
        require(bad == [i], "target")
        if c["method"] == "dimension":
            require(
                c["before"] > 0
                and error(ops[i], es, c["before"]) <= 1e-7
                and abs(c["after"] - length(ops[i][2])) < 1e-12,
                "dimension",
            )
        return max(errs[:i] + errs[i + 1 :], default=0.0)
    require(i is None, "unexpected target")
    return 0.0


def run():
    stats = defaultdict(Counter)
    coverage = defaultdict(set)
    seen = set()
    digest = hashlib.sha256()
    high = 0.0
    worst = 0.0
    release = Counter()
    failure = Counter()
    srcs = {x["id"]: x for x in map(json.loads, open("data/p0_sources.jsonl"))}
    with gzip.open("data/p0.jsonl.gz", "rb") as f:
        for line in f:
            digest.update(line)
            d = json.loads(line)
            s = d["source"]
            key = s["id"]
            require(s == srcs.pop(key), "source")
            if "excluded" in d:
                require(not d["cases"], "excluded")
                try:
                    decode(s, s["reference"])
                except ValueError:
                    continue
                raise ValueError("unexpected exclusion")
            ref = decode(s, s["reference"])
            err = max(error(op, ref) for op in s["constraints"])
            require(err <= 1e-7, "reference")
            high = max(high, err)
            used = set()
            for c in d["cases"]:
                worst = max(worst, verify(s, ref, c))
                m = c["method"]
                stat = stats[m]
                stat["verified"] += 1
                coverage[m].add(key)
                seen.add(key)
                stat["one_violation"] += int(len(c["violations"]) == 1)
                stat["connected"] += int(s["components"] == 1)
                stat["large_connected"] += int(s["components"] == 1 and len(ref) >= 10)
                stat["multi_constraint"] += int(len(s["constraints"]) > 1)
                if c["target"] != None:
                    idx = c["target"]
                    used.add(idx)
                    stat["corrected"] += int(c["iterations"] > 0)
                    stat["others_at_least_10"] += int(len(s["constraints"]) >= 11)
                    stat["others_at_least_50"] += int(len(s["constraints"]) >= 51)
                    stat["others_at_least_99"] += int(len(s["constraints"]) >= 100)
                    release[key] += 1
            for i, (k, r, p) in enumerate(s["constraints"]):
                if i not in used:
                    failure[(k, key)] += 1
    require(not srcs, "missing source")
    for m in stats:
        stats[m]["sources"] = len(coverage[m])
    attempts = Counter()
    accepted = Counter()
    for row in csv.DictReader(open("reports/p0_attempts.csv")):
        m = row["method"]
        if m == "source":
            continue
        attempts[m] += int(row["count"])
        if row["outcome"] == "accepted":
            accepted[m] += int(row["count"])
    for m in stats:
        require(accepted[m] == stats[m]["verified"], "count")
        stats[m]["attempts"] = attempts[m]
    out = dict(
        methods=stats,
        sources=len(seen),
        release_sources=len(release),
        verified=sum(accepted.values()),
        attempts=sum(attempts.values()),
        max_reference=high,
        max_retained=worst,
        uncompressed_hash=digest.hexdigest(),
        largest_skips=[(k, key, v) for (k, key), v in failure.most_common(8)],
    )
    Path("reports/p0.json").write_text(json.dumps(out, indent=2, sort_keys=True))
    print(out)


if __name__ == "__main__":
    run()
