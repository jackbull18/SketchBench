import argparse
import gzip
import json
import math
import zipfile
from collections import Counter
from copy import deepcopy

from p0_verify import decode, length, require
from validate import validate


def trial(s, z):
    objects = []
    constraints = []
    refs = {}
    ends = {}
    links = []

    def add(t, **args):
        idx = len(objects)
        objects.append(dict(type=t, id=idx + 1, changeStatus="NotChanged", **args))
        return idx

    for i, (t, a) in enumerate(zip(s["types"], decode(s, z))):
        if t == "L":
            u = refs[i, "startPointId"] = add("Point2D", loc=a[:2])
            v = refs[i, "endPointId"] = add("Point2D", loc=a[2:])
            dx, dy = a[2] - a[0], a[3] - a[1]
            norm = math.hypot(dx, dy)
            require(norm > 0, "zero length")
            g = add("Line2D", loc=a[:2], dir=[dx / norm, dy / norm])
            links.extend(("Incidence2D", [x, g]) for x in (u, v))
            ends[g] = [u, v]
        elif t == "C":
            center = refs[i, "centerId"] = add("Point2D", loc=a[:2])
            g = add("Circle2D", cen=a[:2], rad=a[2])
            links.append(("Concentricity2D", [center, g]))
        else:
            g = add("Point2D", loc=a)
        refs[i, "entityId"] = g
    for j, (k, r, p) in enumerate(s["constraints"]):
        a = {key: refs[i, slot] for key, (i, slot) in r.items()}
        ix = list(a.values())
        extra = {}
        if k == "COINCIDENT":
            ix.sort(key=lambda i: objects[i]["type"] != "Point2D")
            t = "Incidence2D"
        elif k in ("HORIZONTAL", "VERTICAL"):
            if len(ix) == 1:
                t = "Horizontality2D" if k == "HORIZONTAL" else "Verticality2D"
            else:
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
    for t, ix in links:
        constraints.append(
            dict(
                type=t,
                arguments=ix,
                id=len(objects) + len(constraints) + 1,
                solveMethodStatus="Unknown",
            )
        )
    snap = dict(
        objects=objects,
        constraints=constraints,
        LinearTolerance=1e-8,
        AngularTolerance=1e-11,
        variables=[],
        equations=[],
    )
    return dict(Replay="Solve", Input=snap, Output=deepcopy(snap), Result="Unknown")


def measure(snap, scaled=False):
    # Recompute residuals strictly from serialized array indices.
    objects = snap["objects"]

    def point(i):
        a = objects[i]
        require(a["type"] == "Point2D", "point")
        return complex(*a["loc"])

    def vector(i):
        a = objects[i]
        require(a["type"] == "Line2D", "line")
        return complex(*a["dir"])

    def radius(i):
        a = objects[i]
        require(a["type"] == "Circle2D", "circle")
        return a["rad"]

    for c in snap["constraints"]:
        t = c["type"]
        idx = c["arguments"]
        u = idx[0]
        if t == "Concentricity2D":
            e = abs(point(u) - complex(*objects[idx[1]]["cen"]))
        elif t == "Incidence2D":
            v = idx[1]
            b = objects[v]
            if b["type"] == "Line2D":
                d = complex(*objects[u]["loc"]) - complex(*b["loc"])
                e = abs((d.conjugate() * vector(v)).imag)
                if objects[u]["type"] == "Line2D":
                    yield (
                        max(
                            e / snap["LinearTolerance"],
                            abs((vector(u).conjugate() * vector(v)).imag)
                            / snap["AngularTolerance"],
                        )
                        if scaled
                        else max(e, abs((vector(u).conjugate() * vector(v)).imag))
                    )
                    continue
            elif b["type"] == "Circle2D":
                e = abs(point(u) - complex(*b["cen"])) - radius(v)
            else:
                e = abs(point(u) - point(v))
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
        angular = t in (
            "Horizontality2D",
            "Verticality2D",
            "Parallelism2D",
            "Perpendicularity2D",
        )
        yield abs(e) / (
            snap["AngularTolerance" if angular else "LinearTolerance"] if scaled else 1
        )


def export(source, out):
    stats = Counter()
    with (
        gzip.open(source, "rt") as f,
        zipfile.ZipFile(out, "x", compression=zipfile.ZIP_DEFLATED) as archive,
    ):
        index = []
        for row in map(json.loads, f):
            s = row["source"]
            n = len(s["constraints"])
            cases = row["cases"] if "cases" in row else [row["case"]]
            if not cases:
                continue
            ref = trial(s, s["reference"])["Input"]
            ok = max(measure(ref, True)) <= 1
            stats["source_rows"] += 1
            stats["reference_pass"] += ok
            for c in cases:
                raw = json.dumps(
                    trial(s, c["initial"]), allow_nan=False, separators=(",", ":")
                )
                d = json.loads(raw)
                validate(d)
                snap = d["Input"]
                require(
                    snap == d["Output"] and snap["constraints"] == ref["constraints"],
                    "snapshot drift",
                )
                errors = list(measure(snap, True))
                require(max(errors[n:], default=0) <= 1, "link drift")
                bad = [i for i, v in enumerate(errors[:n]) if v > 1]
                clean = ok and bad == c["violations"] and bool(bad)
                stats["total"] += 1
                stats["clean"] += clean
                stats["initial_violated"] += bool(bad)
                stats["same_set"] += bad == c["violations"]
                stats["single_target_clean"] += clean and c["target"] is not None
                name = f"{'clean' if clean else 'review'}/{stats['total']:05d}.replay"
                archive.writestr(name, raw)
                index.append(
                    json.dumps(
                        dict(
                            file=name,
                            source=s["id"],
                            method=c["method"],
                            target=c["target"],
                            reference_pass=ok,
                            expected=c["violations"],
                            observed=bad,
                            source_constraints=n,
                        )
                    )
                )
        archive.writestr("index.jsonl", "\n".join(index) + "\n")
        archive.writestr("summary.json", json.dumps(stats, indent=2))
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source")
    parser.add_argument("out")
    export(**vars(parser.parse_args()))
