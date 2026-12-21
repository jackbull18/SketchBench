"""Canonical 2D replay structural checks. No solver, callback or expression execution."""

import json, sys, math
from pathlib import Path

rules = json.loads(Path(__file__).with_name("rules.json").read_text())
curves = "Spline2D Conic2D Ellipse2D Offset2D CallbackCurve2D CopyCurve2D EvaluatedCurve2D".split()
linear = ["Line2D", "Segment2D"]


def require(ok, where):
    if not ok:
        raise ValueError(where)


def typed(x, k, p):
    if k.startswith("[") or k.startswith("array"):
        require(type(x) == list, p + " array")
        if k.startswith("["):
            require(len(x) == 1 + k.count(","), p + " size")
        elem = k[1:-1].split(",")[0] if k.startswith("[") else k[6:-1]
        for j, y in enumerate(x):
            typed(y, elem, f"{p}[{j}]")
    elif k == "number":
        require(type(x) in (int, float) and math.isfinite(x), p + " number")
    else:
        require(
            type(x) == dict(integer=int, string=str, boolean=bool, Descriptor=dict)[k],
            p + " " + k,
        )
    return x


def idx(x, n, p):
    require(type(x) == int and 0 <= x < n, p + f" index {x} out of range [0,{n})")
    return x


def snapshot(s, path):
    require(type(s) == dict, path)
    for name in ["LinearTolerance", "AngularTolerance"]:
        v = s.get(name)
        require(type(v) == float and math.isfinite(v) and v > 0, path + "." + name)
    groups = ["objects", "variables", "constraints", "equations"]
    for key in groups:
        typed(
            s.get(key, [] if key in ("variables", "equations") else None),
            "array<Descriptor>",
            path + "." + key,
        )
    o, v, c, e = [s.get(k, []) for k in groups]

    def obj(x, p, allowed=None, bound=None):
        t = o[idx(x, len(o) if bound is None else bound, p)].get("type")
        if allowed:
            require(t in allowed, p + " expected " + str(allowed))

    for x in typed(
        s.get("ReferenceGeometries", []),
        "array<integer>",
        path + ".ReferenceGeometries",
    ):
        obj(x, path + ".ReferenceGeometries")
    for key, items in zip(groups, [o, v, c, e]):
        for i, r in enumerate(items):
            p = f"{path}.{key}[{i}]"

            def field(k, kind):
                return typed(r.get(k), kind, p + "." + k)

            def enum(k, values):
                require(r.get(k) in values.split(), p + "." + k)

            t = r.get("type")
            if "id" in r:
                field("id", "integer")
            if key in groups[:2]:
                enum("changeStatus", "Fixed Changed NotChanged Unknown")
                if "status" in r:
                    enum(
                        "status",
                        "Welldefined Underdefined Overdefined NotSolved Unknown",
                    )
            else:
                enum("solveMethodStatus", "Unknown Numerical Analytical")
                for k in ["alignment", "orientation"]:
                    if k in r:
                        enum(k, "Positive Negative Any Current")
                if "satisfiedStatus" in r:
                    enum("satisfiedStatus", "Satisfied NotSatisfied Unknown")
                if "status" in r:
                    enum(
                        "status",
                        "Overdefined BetweenFixed BetweenSetMembers Regular NotSolved Unknown Satisfied NotSatisfied",
                    )
            if key == "variables":
                field("val", "number")
                continue
            field("type", "string")
            if key == "objects":
                require(t in rules["fields"], p + ".type")
                for k, kind in rules["fields"][t].items():
                    field(k, kind)
                for k in ("points", "interpolatedPoints", "arguments"):
                    if k in r:
                        for x in field(k, "array<integer>"):
                            allowed = (
                                ["Point2D"]
                                if k != "arguments"
                                else curves
                                if t in ["Offset2D", "CopyCurve2D"]
                                else linear
                                if t == "GridPattern2D"
                                else None
                            )
                            obj(x, p + "." + k, allowed, i)
                if t == "Spline2D":
                    require(len(r["points"]) == len(r["weights"]) > 0, p + ".weights")
                    require(
                        r["degree"] > 0
                        and r["knots"]
                        and r["knots"] == sorted(r["knots"]),
                        p + ".degree/knots",
                    )
                if t == "CallbackCurve2D":
                    enum("callbackType", "CallbackArc")
                if t.endswith("ScalableSet2D"):
                    enum(
                        "scalable",
                        {
                            "ScalableSet2D": "Scalable",
                            "UniScalableSet2D": "Uniscalable",
                            "BiScalableSet2D": "Biscalable",
                        }[t],
                    )
                    if t != "ScalableSet2D":
                        field("dir", "[number, number]")
                    if t == "BiScalableSet2D":
                        field("scale2", "number")
                if "dir" in r:
                    require(any(field("dir", "[number, number]")), p + ".dir zero")
                for k in ["startParameter", "endParameter"]:
                    if k in r:
                        field(k, "number")
            if key == "constraints":
                require(t in rules["arity"], p + ".type")
                a = field("arguments", "array<integer>")
                n = rules["arity"][t]
                require(
                    len(a) == n if n else len(a) > 0 and len(a) % 2 == 0,
                    p + ".arguments count",
                )
                for j, x in enumerate(a):
                    q = p + f".arguments[{j}]"
                    if t == "VariableFixation2D":
                        idx(x, len(v), q)
                        continue
                    allowed = None
                    if (
                        t
                        in [
                            "Symmetry2D",
                            "ParallelDistance2D",
                            "PerpendicularDistance2D",
                        ]
                        and j == 2
                    ):
                        allowed = linear
                    if (t == "MidPoint2D" and j == 2) or (
                        t in ["CurveLength2D", "ArcLength2D"] and j < 2
                    ):
                        allowed = ["Point2D"]
                    if t == "EqualRadius2D":
                        allowed = ["Circle2D"]
                    if t == "ContourOffset2D":
                        allowed = curves
                    if j == 0 and t in [
                        "Instance2D",
                        "GridInstance2D",
                        "EqualRelativeTransform2D",
                        "Rho2D",
                    ]:
                        allowed = [
                            dict(
                                Instance2D="Pattern2D",
                                GridInstance2D="GridPattern2D",
                                EqualRelativeTransform2D="RelativeTransform2D",
                                Rho2D="Conic2D",
                            )[t]
                        ]
                    obj(x, q, allowed)
                if (
                    t
                    in "Distance2D DirectionDistance2D ParallelDistance2D PerpendicularDistance2D Radius2D MajorRadius2D MinorRadius2D Rho2D Angle2D CurveLength2D ArcLength2D ContourOffset2D".split()
                ):
                    field("value", "number")
                if "variable" in r:
                    idx(r["variable"], len(v), p + ".variable")
                if t == "DirectionDistance2D":
                    field("direction", "[number, number]")
                if t == "Instance2D":
                    field("coefficient", "integer")
                if t == "GridInstance2D":
                    field("coefficients", "[integer, integer]")
                if t == "EqualParameter2D":
                    for x in field("constraints", "[integer, integer]"):
                        idx(x, i, p + ".constraints")
                    if "helpParameters" in r:
                        for x, h in zip(
                            r["constraints"],
                            field("helpParameters", "[integer, integer]"),
                        ):
                            require(
                                h in [4, 5]
                                or (
                                    h in [10, 11] and c[x]["type"] == "EqualDistance2D"
                                ),
                                p + ".helpParameters",
                            )
                for j in range(1, 5):
                    for k, kind in [
                        ("helpPoint", "[number, number]"),
                        ("helpParameter", "number"),
                        ("fixHelpParameter", "boolean"),
                    ]:
                        if k + str(j) in r:
                            field(k + str(j), kind)
            if t in ["Offset2D", "ContourOffset2D"]:
                enum("offsetOrientation", "left right")
            if key == "equations":
                enum("type", "LinearEquation ExpressionEquation")
                if "conditionType" in r:
                    enum(
                        "conditionType",
                        "equalToZero lessThanZero lessEqualZero greaterThanZero greaterEqualZero dragTowardsZero",
                    )
                ds = field("descriptors", "array<Descriptor>")
                if t == "LinearEquation":
                    field("coef", "number")
                    require(
                        len(field("multipliers", "array<number>")) == len(ds),
                        p + ".multipliers",
                    )
                else:
                    field("expression", "string")
            if "descriptors" in r:
                for j, d in enumerate(field("descriptors", "array<Descriptor>")):
                    q = p + f".descriptors[{j}]"
                    require(typed(d.get("index"), "integer", q + ".index") >= 0, q)
                    kind = d.get("type")
                    require(kind in ["Geometry", "Constraint", "Variable"], q + ".type")
                    k, n = {
                        "Geometry": ("object", i if key == "objects" else len(o)),
                        "Variable": ("variableIndex", len(v)),
                        "Constraint": ("constraint", len(c)),
                    }[kind]
                    idx(d.get(k), n, q + "." + k)
                    if t == "ExpressionEquation":
                        typed(d.get("name"), "string", q + ".name")
    for k in ["dragTranslations", "dragTransforms", "dragParameters", "dragVariables"]:
        for j, r in enumerate(typed(s.get(k, []), "array<Descriptor>", path + "." + k)):
            p = f"{path}.{k}[{j}]"
            idx(
                r.get("objectId"),
                len(v if k == "dragVariables" else o),
                p + ".objectId",
            )
            if k == "dragTranslations":
                typed(r.get("translation"), "[number, number]", p + ".translation")
            elif k == "dragTransforms":
                mat = r.get("transformMatrix")
                require(type(mat) == list and len(mat) == 3, p + ".transformMatrix")
                for row in mat:
                    typed(row, "[number, number, number]", p + ".transformMatrix")
            else:
                typed(r.get("targetValue"), "number", p + ".targetValue")
                if k == "dragParameters":
                    require(
                        r.get("type")
                        in "Radius2D MajorRadius2D MinorRadius2D OffsetDistance2D Rho2D".split(),
                        p + ".type",
                    )
    return {k: [(r.get("type"), r.get("id")) for r in s.get(k, [])] for k in groups}


def validate(d):
    require(type(d) == dict, "root")
    require(d.get("Replay") in ["Solve", "Drag"], "Replay")
    require(
        d.get("Result")
        in "Unknown Success ValidationFailed SolutionNotFound InternalFailure TimeOut Processing Aborted".split(),
        "Result",
    )
    a, b = [snapshot(d.get(k), k) for k in ["Input", "Output"]]
    for k in a:
        require(a[k] == b[k], k + " Input/Output order, type or id mismatch")


def unique(pairs):
    d = dict(pairs)
    require(len(d) == len(pairs), "duplicate JSON key")
    return d


def finite(s):
    x = float(s)
    require(math.isfinite(x), "non-finite number")
    return x


def read(path):
    validate(
        json.loads(
            path.read_text(encoding="utf-8-sig"),
            object_pairs_hook=unique,
            parse_constant=finite,
            parse_float=finite,
        )
    )


if __name__ == "__main__":
    failed = 0
    total = 0
    for path in map(Path, sys.argv[1:]):
        for file in sorted(path.rglob("*.replay")) if path.is_dir() else [path]:
            total += 1
            try:
                read(file)
                print("PASS", file)
            except (OSError, ValueError, OverflowError, RecursionError) as exc:
                print("FAIL", file, exc)
                failed += 1
    print("checked", total, "failed", failed)
    sys.exit(2 if not total else int(bool(failed)))
