"""In-memory P0 mapping study only. No Replay export or kernel invocation."""

import json, gzip
from pathlib import Path
from collections import Counter, defaultdict
from p0_verify import decode, length, require
from validate import validate


def check_signature(s):
    flags = set()
    for k, r, p in s["constraints"]:
        sig = "".join(
            sorted(
                s["types"][i] if slot == "entityId" else "P" for i, slot in r.values()
            )
        )
        if any(slot == "centerId" for _, slot in r.values()):
            flags.add("center")
        if k in ("HORIZONTAL", "VERTICAL") and sig == "PP":
            flags.add("two_points")
        if k == "COINCIDENT" and sig in ("LL", "LP"):
            flags.add("support")
    return flags


def trial(s, z, project=False):
    objects = []
    constraints = []
    refs = {}
    ends = {}

    def add(t, **args):
        idx = len(objects)
        objects.append(dict(type=t, id=idx + 1, changeStatus="NotChanged", **args))
        return idx

    for i, (t, a) in enumerate(zip(s["types"], decode(s, z))):
        if t == "L":
            u = refs[i, "startPointId"] = add("Point2D", loc=a[:2])
            v = refs[i, "endPointId"] = add("Point2D", loc=a[2:])
            g = add("Segment2D", points=[u, v])
            ends[g] = [u, v]
        elif t == "C":
            g = add("Circle2D", cen=a[:2], rad=a[2])
        else:
            g = add("Point2D", loc=a)
        refs[i, "entityId"] = g
    for j, (k, r, p) in enumerate(s["constraints"]):
        a = {key: refs[i, slot] for key, (i, slot) in r.items()}
        ix = list(a.values())
        extra = {}
        if k == "COINCIDENT":
            require(
                all(objects[i]["type"] in ("Point2D", "Circle2D") for i in ix),
                "support",
            )
            ix.sort(key=lambda i: objects[i]["type"] != "Point2D")
            t = "Incidence2D"
        elif k in ("HORIZONTAL", "VERTICAL"):
            if len(ix) == 1:
                t = "Horizontality2D" if k == "HORIZONTAL" else "Verticality2D"
            else:
                require(project, "two_points")
                t = "DirectionDistance2D"
                extra = dict(
                    value=0.0, direction=[0.0, 1.0] if k == "HORIZONTAL" else [1.0, 0.0]
                )
        elif k == "PARALLEL":
            t = "Parallelism2D"
        elif k == "PERPENDICULAR":
            t = "Perpendicularity2D"
        elif k == "LENGTH":
            require(p["direction"] == "MINIMUM", "length")
            ix = ends[ix[0]]
            t = "Distance2D"
            extra["value"] = length(p)
        elif k == "DIAMETER":
            t = "Radius2D"
            extra["value"] = length(p) / 2
        elif k == "MIDPOINT":
            t = "MidPoint2D"
            if len(ix) == 3:
                ix = [a["localEntity1"], a["localEntity2"], a["localMidpoint"]]
            else:
                u = next(i for i in ix if i in ends)
                ix = ends[u] + [next(i for i in ix if i != u)]
        elif k == "EQUAL":
            if ix[0] in ends:
                t = "EqualDistance2D"
                ix = ends[ix[0]] + ends[ix[1]]
            else:
                t = "EqualRadius2D"
        else:
            raise ValueError(k)
        constraints.append(
            dict(
                type=t,
                arguments=ix,
                id=len(objects) + j + 1,
                solveMethodStatus="Unknown",
                **extra,
            )
        )
    snap = dict(
        objects=objects,
        constraints=constraints,
        LinearTolerance=1e-7,
        AngularTolerance=1e-7,
        variables=[],
        equations=[],
    )
    return dict(Replay="Solve", Input=snap, Output=snap, Result="Unknown")


def measure(snap):
    # Recompute residuals strictly from serialized array indices.
    objects = snap["objects"]

    def point(i):
        a = objects[i]
        require(a["type"] == "Point2D", "point")
        return complex(*a["loc"])

    def vector(i):
        a = objects[i]
        require(a["type"] == "Segment2D", "segment")
        x, y = map(point, a["points"])
        return y - x

    def radius(i):
        a = objects[i]
        require(a["type"] == "Circle2D", "circle")
        return a["rad"]

    for c in snap["constraints"]:
        t = c["type"]
        idx = c["arguments"]
        u = idx[0]
        if t == "Incidence2D":
            e = (
                abs(point(u) - point(idx[1]))
                if objects[idx[1]]["type"] == "Point2D"
                else abs(point(u) - complex(*objects[idx[1]]["cen"])) - radius(idx[1])
            )
        elif t == "Distance2D":
            e = abs(point(u) - point(idx[1])) - c["value"]
        elif t == "DirectionDistance2D":
            e = ((point(u) - point(idx[1])).conjugate() * complex(*c["direction"])).real
        elif t == "Radius2D":
            e = radius(u) - c["value"]
        elif t == "EqualRadius2D":
            e = radius(u) - radius(idx[1])
        elif t == "EqualDistance2D":
            a, b, d, f = map(point, idx)
            e = abs(a - b) - abs(d - f)
        elif t == "MidPoint2D":
            a, b, m = map(point, idx)
            e = abs((a + b) / 2 - m)
        elif t == "Horizontality2D":
            e = vector(u).imag
        elif t == "Verticality2D":
            e = vector(u).real
        elif t in ("Parallelism2D", "Perpendicularity2D"):
            a, b = map(vector, idx)
            v = (a / abs(a)).conjugate() * (b / abs(b))
            e = v.imag if t == "Parallelism2D" else v.real
        else:
            raise ValueError(t)
        yield abs(e)


def audit():
    stats = defaultdict(Counter)
    first = []
    with gzip.open("data/p0.jsonl.gz", "rt") as file:
        for row in map(json.loads, file):
            if not row["cases"]:
                continue
            s = row["source"]
            flags = check_signature(s)
            group = (
                "direct"
                if not flags
                else "projection_trial"
                if flags == {"two_points"}
                else "hold"
            )
            labels = ["all"]
            if (
                len(s["types"]) >= 10
                and s["components"] == 1
                and len(s["constraints"]) >= 11
            ):
                labels.append("focused")
            for label in labels:
                count = stats[label]
                count["sources"] += 1
                count["sources_" + group] += 1
                count.update(flags)
            if group != "hold":
                ref = trial(s, s["reference"], True)
                require(max(measure(ref["Input"])) <= 1e-7, "reference")
            for case in row["cases"]:
                for label in labels:
                    if label == "focused" and case["target"] is None:
                        continue
                    stats[label]["cases_" + group] += 1
                    stats[label]["total"] += 1
                    if group == "direct" and case["target"] is not None:
                        stats[label]["single_target"] += 1
                if group == "hold":
                    continue
                replay = json.loads(
                    json.dumps(trial(s, case["initial"], True), allow_nan=False)
                )
                validate(replay)
                require(
                    replay["Input"]["constraints"] == ref["Input"]["constraints"],
                    "dimension drift",
                )
                errors = list(measure(replay["Input"]))
                raw = [i for i, v in enumerate(errors) if v > 1e-7]
                if raw != case["violations"]:
                    stats["native_violation_drift"][group] += 1
                if max(errors) < 1e-5:
                    stats["native_gap_loss"][group] += 1
                if raw == case["violations"] and max(errors) >= 1e-5:
                    stats["native_accepted"][group] += 1
                errors = [
                    v * 2 if op[0] == "DIAMETER" else v
                    for v, op in zip(errors, s["constraints"])
                ]
                require(
                    [i for i, v in enumerate(errors) if v > 1e-7] == case["violations"],
                    "violation drift",
                )
                if max(errors) < 1e-5:
                    stats["threshold"][group] += 1
    with gzip.open("data/smoke.jsonl.gz", "rt") as f:
        for row in map(json.loads, f):
            s = row["source"]
            flags = check_signature(s)
            group = (
                "direct"
                if not flags
                else "projection_trial"
                if flags == {"two_points"}
                else "hold"
            )
            stats["smoke"][group] += 1
            if group == "direct":
                first.append(s["id"])
    for name in ("focused", "smoke"):
        with gzip.open("data/" + name + ".jsonl.gz", "rt") as f:
            for row in map(json.loads, f):
                s = row["source"]
                c = row["case"]
                flags = check_signature(s)
                if flags - {"two_points"}:
                    continue
                errs = list(measure(trial(s, c["initial"], True)["Input"]))
                if (
                    max(errs) >= 1e-5
                    and [i for i, v in enumerate(errs) if v > 1e-7] == c["violations"]
                ):
                    stats[name][
                        "accepted_projection" if flags else "accepted_direct"
                    ] += 1
    result = dict(counts=stats, direct_smoke=first)
    Path("reports/replay_preflight.json").write_text(
        json.dumps(result, indent=2, sort_keys=True)
    )
    print(result)


if __name__ == "__main__":
    audit()
