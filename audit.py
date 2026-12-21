import json, tarfile, zstandard, hashlib, csv
from collections import Counter
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from ingest import convert

D = Path("data/audit")


def scan(p):
    stats = Counter()
    geo = Counter()
    kinds = Counter()
    inc = Counter()
    eligible = Counter()
    sigs = Counter()
    roles = Counter()
    docs = set()
    stats["shard"] = int(p.stem)
    with zstandard.open(p, "rb") as f, tarfile.open(fileobj=f, mode="r|") as t:
        try:
            for m in t:
                if not m.isfile() or not m.name.endswith(".json"):
                    continue
                if m.size > 100 << 20:
                    stats["oversize"] += 1
                    continue
                try:
                    ss = json.load(t.extractfile(m))
                except (ValueError, UnicodeError):
                    stats["invalid_json"] += 1
                    continue
                for i, s in enumerate(ss):
                    if not s["entities"]:
                        stats["empty"] += 1
                        continue
                    c = convert(f"{Path(m.name).stem}_{i}", s)
                    docs.add(c["id"].split("_")[0])
                    es = c["entities"]
                    cs = c["constraints"]
                    gs = [
                        e["kind"]
                        .replace("BTMSketch", "")
                        .replace("BTCurveGeometry", "")
                        for e in es
                    ]
                    ks = [v["kind"] for v in cs]
                    stats["n"] += 1
                    stats["entities"] += len(es)
                    stats["constraints"] += len(cs)
                    geo.update(gs)
                    kinds.update(ks)
                    inc.update(set(ks))
                    stats.update(c["issues"])
                    basic = set(gs) <= {
                        "CurveSegment/Line",
                        "Curve/Circle",
                        "CurveSegment/Circle",
                        "Point/",
                    }
                    core = set(ks) <= set(
                        "COINCIDENT HORIZONTAL VERTICAL PARALLEL PERPENDICULAR TANGENT CONCENTRIC EQUAL FIX MIDPOINT MIRROR DISTANCE ANGLE RADIUS DIAMETER LENGTH".split()
                    )
                    flags = set()
                    if not cs:
                        flags.add("free")
                    if any(e["raw"]["message"].get("isConstruction") for e in es):
                        flags.add("construction")
                    if any("Spline" in g for g in gs):
                        flags.add("spline")
                    if basic:
                        flags.add("basic")
                    if basic and core and cs:
                        flags.add("vocabulary")
                    if "MIDPOINT" in ks and "MIRROR" in ks:
                        flags.add("both")
                    parent = list(range(len(es)))

                    def root(i):
                        while i != parent[i]:
                            i = parent[i]
                        return i

                    sigs[
                        hashlib.sha256(
                            repr((gs, [(v["kind"], v["refs"]) for v in cs])).encode()
                        ).hexdigest()
                    ] += 1
                    for v in cs:
                        refs = v["refs"]
                        for _, j, _ in refs[1:]:
                            parent[root(j)] = root(refs[0][1])
                        for q in v["raw"]["message"]["parameters"]:
                            x = q["message"]
                            if "expression" in x:
                                flags.add("expression")
                            if (
                                x["parameterId"].startswith("external")
                                or "Query" in q["typeName"]
                            ):
                                has = any(
                                    a["message"].get("geometryIds")
                                    for a in x.get("queries", [])
                                )
                                roles[
                                    v["kind"]
                                    + "/"
                                    + x["parameterId"]
                                    + ("/ids" if has else "/no_ids")
                                ] += 1
                                if has:
                                    flags.add("external_ids")
                    if cs and not c["issues"]:
                        flags.add("closed")
                        eligible.update(set(ks))
                        if basic and core:
                            flags.add("simple")
                            if len(set(root(j) for j in parent)) == 1:
                                flags.add("connected")
                            if len(es) >= 10:
                                flags.add("at_least_10")
                    if (
                        "external" in c["issues"]
                        and "external_ids" not in flags
                        and set(c["issues"]) == {"external"}
                    ):
                        flags.add("only_query_flag")
                    if (
                        "simple" in flags
                        and "connected" in flags
                        and "at_least_10" in flags
                    ):
                        flags.add("target")
                    if "closed" in flags and "spline" in flags:
                        flags.add("closed_spline")
                    if "closed" in flags and "both" in flags:
                        flags.add("closed_both")
                    if "closed" in flags and "expression" in flags:
                        flags.add("closed_expression")
                    if "simple" in flags:
                        for k in ("MIRROR", "MIDPOINT", "TANGENT", "EQUAL"):
                            if k in ks:
                                flags.add("simple_" + k)
                    if "target" in flags:
                        for k in ("MIRROR", "MIDPOINT", "TANGENT", "EQUAL"):
                            if k in ks:
                                flags.add("target_" + k)
                    stats.update(flags)
                    if stats["n"] >= 250:
                        break
                if stats["n"] >= 250:
                    break
        except tarfile.ReadError:
            stats["prefix_boundary"] = 1
    stats["docs"] = len(docs)
    return stats, geo, kinds, inc, eligible, roles, sigs


if __name__ == "__main__":
    paths = sorted(D.glob("???.zst"))
    assert len(paths) == 128 and all(
        p.stat().st_size == (33554432 if int(p.stem) in (6, 7) else 2097152)
        for p in paths
    )
    with ProcessPoolExecutor(5) as ex:
        rows = list(ex.map(scan, paths))
    with open("reports/shards.csv", "w", newline="") as f:
        w = csv.DictWriter(f, sorted(set().union(*(r[0] for r in rows))), restval=0)
        w.writeheader()
        w.writerows(r[0] for r in rows)
    out = {
        k: sum(vals, Counter())
        for k, vals in zip(
            [
                "counts",
                "geometry",
                "constraints",
                "incidence",
                "closed_incidence",
                "queries",
            ],
            zip(*rows),
        )
    }
    del out["counts"]["shard"]
    all_sigs = Counter()
    for r in rows:
        all_sigs.update(r[-1])
    out["ordered_signatures"] = len(all_sigs)
    out["max_repetitions"] = max(all_sigs.values())
    assert min(r[0]["n"] for r in rows) == 250
    out["min_n"] = min(r[0]["n"] for r in rows)
    out["hashes"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    Path("reports/audit.json").write_text(json.dumps(out, indent=2, sort_keys=True))
    print(out["counts"])
