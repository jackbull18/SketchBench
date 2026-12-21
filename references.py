"""Read-only reference audit on the same shard prefixes as audit.py."""

import json, tarfile, math, hashlib
import zstandard
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from ingest import convert


def sketches(path):
    with zstandard.open(path, "rb") as f, tarfile.open(fileobj=f, mode="r|") as t:
        count = 0
        for m in t:
            if not m.isfile() or not m.name.endswith(".json") or m.size > 100 << 20:
                continue
            try:
                ss = json.load(t.extractfile(m))
            except ValueError:
                continue
            for s in ss:
                if not s["entities"]:
                    continue
                yield s
                count += 1
                if count == 250:
                    return
        raise ValueError(path)


def shape(e, slot):
    m = e["raw"]["message"]
    g = m.get("geometry", {})
    d = g.get("message", {})
    if e["kind"] == "BTMSketchPoint/":
        return "P", [complex(m["x"], m["y"])]
    if g.get("typeName") == "BTCurveGeometryLine":
        pts = [
            complex(d["pntX"], d["pntY"]) + m[k] * complex(d["dirX"], d["dirY"])
            for k in ("startParam", "endParam")
        ]
        if slot == "entityId":
            return "L", pts
    elif g.get("typeName") == "BTCurveGeometryCircle":
        z = complex(d["xCenter"], d["yCenter"])
        if slot == "centerId":
            return "P", [z]
        if e["kind"].startswith("BTMSketchCurve/"):
            return "C", [z, d["radius"]]

        def at(t):
            a = math.atan2(d["yDir"], d["xDir"]) + (-t if d["clockwise"] else t)
            return z + d["radius"] * complex(math.cos(a), math.sin(a))

        pts = [at(m[k]) for k in ("startParam", "endParam")]
        if slot == "entityId":
            return "A", pts + [z, at((m["startParam"] + m["endParam"]) / 2)]
    else:
        return None
    if slot in ("startPointId", "endPointId"):
        return "P", [pts[int(slot == "endPointId")]]


def axis(p, q, eps):
    # Unit normal n and signed offset b: dot(n,x) = b.
    if abs(q - p) <= 10 * eps:
        return None
    n = (q - p) / abs(q - p)
    return n, ((p + q) * n.conjugate()).real / 2


def reflect(ax, x):
    n, b = ax
    return x - 2 * n * ((x * n.conjugate()).real - b)


def candidates(a, b, eps):
    if not a or not b or a[0] != b[0]:
        return []
    k, x = a
    y = b[1]
    if k == "C":
        if abs(x[1] - y[1]) > eps:
            return []
        x = x[:1]
        y = y[:1]
    matches = []
    for z in [y, y[1::-1] + y[2:]] if k in ("L", "A") else [y]:
        p, q = max(zip(x, z), key=lambda pair: abs(pair[0] - pair[1]))
        ax = axis(p, q, eps)
        # Fixed correspondences can constrain an axis even when every pair coincides.
        if (
            ax is None
            and k in ("L", "A")
            and all(abs(u - v) <= eps for u, v in zip(x, z))
        ):
            w = max(x, key=lambda u: abs(u - x[0])) - x[0]
            if abs(w) > 10 * eps:
                normal = 1j * w / abs(w)
                ax = normal, (x[0] * normal.conjugate()).real
        if ax and all(abs(reflect(ax, u) - v) <= eps for u, v in zip(x, z)):
            if not any(
                all(
                    abs(reflect(old, u) - reflect(ax, u)) <= eps
                    for u in [0j, 1 + 0j, 1j]
                )
                for old in matches
            ):
                matches.append(ax)
    return matches


def nodes(x):
    if isinstance(x, dict):
        yield x
        for v in x.values():
            yield from nodes(v)
    elif isinstance(x, list):
        for v in x:
            yield from nodes(v)


def aliases(es):
    explicit = {}
    derived = {}
    clashes = set()
    for i, e in enumerate(es):
        m = e["raw"]["message"]
        base = m["entityId"]
        kind = e["kind"]
        for slot in ("entityId", "startPointId", "endPointId", "centerId"):
            if m.get(slot):
                explicit[m[slot]] = (i, slot)
        fields = []
        if kind in [
            "BTMSketchCurveSegment/BTCurveGeometryLine",
            "BTMSketchCurveSegment/BTCurveGeometryCircle",
        ]:
            fields.extend([(".start", "startPointId"), (".end", "endPointId")])
        if kind.endswith("/BTCurveGeometryCircle"):
            fields.append((".center", "centerId"))
        for suffix, slot in fields:
            if base + suffix in derived:
                clashes.add(base + suffix)
            derived[base + suffix] = (i, slot)
    for key in explicit.keys() & derived.keys():
        if explicit[key] != derived[key]:
            clashes.add(key)
    return {
        k: v for k, v in derived.items() if k not in clashes and k not in explicit
    }, clashes


def scan(path):
    stats = Counter()
    queries = Counter()
    ids = Counter()
    unresolved = Counter()
    origin = Counter()
    mirror = Counter()
    expr = Counter()
    for s in sketches(path):
        c = convert("", s)
        es = c["entities"]
        cs = c["constraints"]
        flags = set()
        stats["n"] += 1
        raw = {a["raw"]["message"].get("entityId") for a in es}
        sub = Counter(
            z for e in es for z in e["raw"]["message"].get("internalIds", []) if z
        )
        derived, clashes = aliases(es)
        if clashes:
            flags.add("ambiguous_alias")
        if s.get("suppressed"):
            flags.add("suppressed")
        closed = bool(cs) and not c["issues"]
        extcount = 0
        all_mirror = True
        all_origin = True
        bad = False
        uses_internal = False
        uses_derived = False
        origin_point_hypothesis = True
        no_conflict = True
        all_mirror_coord = True
        for v in cs:
            k = v["kind"]
            r = (
                {role: shape(es[i], slot) for role, i, slot in v["refs"]}
                if k in ["MIRROR", "COINCIDENT", "VERTICAL", "HORIZONTAL"]
                else dict.fromkeys(x[0] for x in v["refs"])
            )
            ext = []
            extras = 0
            inferred = False
            individual = True
            for p in v["raw"]["message"]["parameters"]:
                x = p["message"]
                role = x["parameterId"]
                if "expression" in x:
                    import re

                    val = str(x["expression"]).strip()
                    cls = (
                        "blank"
                        if not val
                        else "variable"
                        if "#" in val
                        else "literal"
                        if re.fullmatch(
                            r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?(?:\s*\*?\s*(?:mm|cm|m|in|inch|ft|deg|rad))?",
                            val,
                        )
                        else "other"
                    )
                    expr[cls] += 1
                    flags.add("expr_" + cls)
                if role.startswith("local") and x.get("value") in clashes:
                    no_conflict = False
                if role.startswith("local") and role not in r:
                    val = x.get("value")
                    cls = (
                        "empty"
                        if not val
                        else "internal"
                        if sub[val] == 1 and val not in raw
                        else "unknown"
                    )
                    unresolved[k + "/" + cls] += 1
                    flags.add("local_" + cls)
                    if cls == "internal":
                        uses_internal = True
                        extras += 1
                    elif val in derived and val not in sub:
                        j, slot = derived[val]
                        uses_derived = True
                        inferred = True
                        r[role] = (
                            shape(es[j], slot)
                            if k in ("COINCIDENT", "MIRROR", "HORIZONTAL", "VERTICAL")
                            else None
                        )
                        stats["alias_refs"] += 1
                    else:
                        bad = True
                if role.startswith("external") or "Query" in p["typeName"]:
                    ext.append(role)
                    extcount += 1
                    flat = [z for a in nodes(x) for z in a.get("geometryIds", [])]
                    ids.update(flat)
                    if flat:
                        flags.add("deep_ids")
                    if any(
                        q.get("message", {}).get("geometryIds")
                        for q in x.get("queries", [])
                    ):
                        flags.add("direct_ids")
                    types = (
                        ",".join(q["typeName"] for q in x.get("queries", [])) or "none"
                    )
                    if flat or types != "BTMIndividualQuery":
                        individual = False
                    queries[types + ("/id" if flat else "/empty")] += 1
                if role.startswith("local") and not x.get("value"):
                    flags.add("blank_" + k)
            if not r and not extras:
                bad = True
            if (
                k == "COINCIDENT"
                and not ext
                and len(r) == 2
                and all(item and item[0] == "P" for item in r.values())
            ):
                u, w = [item[1][0] for item in r.values()]
                stats[
                    ("alias" if inferred else "explicit")
                    + ("_pass" if abs(u - w) <= 1e-7 else "_fail")
                ] += 1
                if inferred and abs(u - w) > 1e-7:
                    flags.add("alias_residual")
            if ext:
                flags.add("external")
                if k != "PROJECTED":
                    flags.add("nonprojected_ext")
                if k != "MIRROR" or ext != ["externalMirror"]:
                    all_mirror = False
                compatible = False
                if (
                    k in ("COINCIDENT", "VERTICAL", "HORIZONTAL")
                    and len(ext) == 1
                    and len(r) == 1
                ):
                    item = next(iter(r.values()))
                    if item and item[0] == "P":
                        z = item[1][0]
                        dist = {
                            "COINCIDENT": abs(z),
                            "VERTICAL": abs(z.real),
                            "HORIZONTAL": abs(z.imag),
                        }[k]
                        for e in (1e-9, 1e-7, 1e-5):
                            origin[
                                f"{k}/{e}/" + ("fits" if dist <= e else "reject")
                            ] += 1
                        compatible = dist <= 1e-7
                        origin[
                            f"{k}/"
                            + ("empty_individual" if individual else "other_query")
                            + ("/fits" if compatible else "/reject")
                        ] += 1
                        flags.add("point_test")
                        if not compatible:
                            flags.add("origin_rejected")
                if not compatible:
                    all_origin = False
                if not individual or k != "COINCIDENT" or not compatible:
                    origin_point_hypothesis = False
            if k == "MIRROR":
                src = (
                    "external"
                    if "externalMirror" in ext
                    else "local"
                    if "localMirror" in r
                    else "other"
                )
                flags.add("mirror_" + src)
                a, b = r.get("localFirst"), r.get("localSecond")
                truth = r.get("localMirror")
                for eps in (1e-9, 1e-7, 1e-5):
                    axes = candidates(a, b, eps)
                    status = (
                        "unsupported"
                        if not a or not b or a[0] != b[0]
                        else "none"
                        if not axes
                        else "multiple"
                        if len(axes) > 1
                        else "unique"
                    )
                    if status == "unique":
                        if src == "local":
                            if (
                                truth
                                and truth[0] == "L"
                                and abs(truth[1][1] - truth[1][0]) > 10 * eps
                            ):
                                status = (
                                    "verified"
                                    if all(
                                        abs(reflect(axes[0], z) - z) <= 2 * eps
                                        for z in truth[1]
                                    )
                                    else "mismatch"
                                )
                            else:
                                status = "untested"
                        if src == "external" and eps == 1e-7:
                            flags.add("has_candidate")
                            n, d = axes[0]
                            if abs(d) <= eps and min(abs(n.real), abs(n.imag)) <= 1e-7:
                                flags.add("has_coordinate_axis")
                                stats["x_axis" if abs(n.real) <= eps else "y_axis"] += 1
                            else:
                                all_mirror_coord = False
                    elif src == "external" and eps == 1e-7:
                        all_mirror = False
                    if (
                        eps == 1e-7
                        and src == "local"
                        and status in ["verified", "mismatch"]
                    ):
                        stats["mask_" + a[0] + "_" + status] += 1
                        flags.add("mask_" + status)
                        if status == "mismatch":
                            u, w = truth[1]
                            normal = 1j * (w - u) / abs(w - u)
                            given = (normal, (u * normal.conjugate()).real)
                            x, y = a[1], b[1]
                            if a[0] == "C":
                                x, y = x[:1], y[:1]
                            ys = [y, y[1::-1] + y[2:]] if a[0] in ("L", "A") else [y]
                            err = min(
                                max(abs(reflect(given, i) - j) for i, j in zip(x, z))
                                for z in ys
                            )
                            stats["truth_fits" if err <= eps else "truth_fails"] += 1
                        n, d = axes[0]
                        if abs(d) <= eps and min(abs(n.real), abs(n.imag)) <= eps:
                            stats["mask_coordinate_" + status] += 1
                    mirror[f"{src}/{eps}/{status}"] += 1
        if closed:
            flags.add("closed")
        if uses_derived:
            flags.add("derived")
        if not no_conflict:
            flags.add("alias_conflict_used")
        if cs and not bad and "duplicate" not in c["issues"] and no_conflict:
            if not extcount and not uses_internal:
                flags.add("alias_closed")
                if "alias_residual" not in flags:
                    flags.add("alias_screened")
            if not extcount and not uses_derived:
                flags.add("internal_closed")
            if extcount and origin_point_hypothesis:
                flags.add("coincident_only_candidate")
            if extcount and all_mirror and all_mirror_coord:
                flags.add("mirror_axes_only")
            if not extcount:
                flags.add("expanded")
            elif all_mirror:
                flags.add("mirror_only_candidate")
            elif all_origin:
                flags.add("origin_only_candidate")
        if "expanded" in flags:
            if not uses_internal and not flags.intersection(
                {"alias_residual", "suppressed", "expr_variable", "expr_other"}
            ):
                flags.add("review_no_internal")
            if not closed:
                flags.add("new_expanded")
            if (
                "suppressed" not in flags
                and "alias_residual" not in flags
                and "expr_variable" not in flags
                and "expr_other" not in flags
            ):
                flags.add("review")
            if any(v["kind"] == "MIRROR" for v in cs):
                flags.add("expanded_mirror")
            if any(v["kind"] == "MIDPOINT" for v in cs):
                flags.add("expanded_midpoint")
            if any("Spline" in e["kind"] for e in es):
                flags.add("expanded_spline")
        if (
            "coincident_only_candidate" in flags
            and not uses_internal
            and not flags.intersection(
                {"alias_residual", "suppressed", "expr_variable", "expr_other"}
            )
        ):
            flags.add("origin_review")
        if closed and "expanded" not in flags:
            flags.add("lost")
        if "mirror_external" in flags and all_mirror_coord and "has_candidate" in flags:
            flags.add("coord_candidates_only")
        if extcount and "nonprojected_ext" not in flags:
            flags.add("projected_only")
        if "point_test" in flags and "origin_rejected" not in flags:
            flags.add("all_tested_fit")
        stats.update(flags)
    return stats, queries, ids, unresolved, origin, mirror, expr


if __name__ == "__main__":
    base = json.loads(Path("reports/audit.json").read_text())
    paths = sorted(Path("data/audit").glob("???.zst"))
    assert len(paths) == 128 and all(
        hashlib.sha256(p.read_bytes()).hexdigest() == base["hashes"][p.name]
        for p in paths
    )
    with ProcessPoolExecutor(5) as pool:
        rows = list(pool.map(scan, paths))
    data = {
        name: sum(col, Counter())
        for name, col in zip(
            ["stats", "queries", "ids", "unresolved", "origin", "mirror", "expr"],
            zip(*rows),
        )
    }
    for k in ("n", "closed", "external"):
        assert data["stats"][k] == base["counts"][k]
    assert (
        data["stats"]["expanded"]
        == data["stats"]["closed"]
        + data["stats"]["new_expanded"]
        - data["stats"]["lost"]
    )
    data["id_counts"] = dict(
        distinct=len(data["ids"]),
        occurrences=sum(data["ids"].values()),
        top_counts=[n for _, n in data.pop("ids").most_common(10)],
    )
    Path("reports/references.json").write_text(
        json.dumps(data, sort_keys=True, indent=2)
    )
