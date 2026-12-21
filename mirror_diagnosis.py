"""Reproduce known-axis disagreements without exporting design geometry."""

from references import (
    sketches,
    aliases,
    shape,
    reflect,
    candidates,
    convert,
    Counter,
    Path,
    json,
    ProcessPoolExecutor,
)


def inspect(path):
    rows = []
    for seq, s in enumerate(sketches(path), 1):
        c = convert("", s)
        es = c["entities"]
        alias, _ = aliases(es)
        canonical = {}
        collisions = set()
        aligned = Counter()
        axis_bins = Counter()
        for i, e in enumerate(es):
            name = e["raw"]["message"]["entityId"]

            def register(label, slot):
                if label in canonical:
                    collisions.add(label)
                canonical[label] = (i, slot)

            register(name, "entityId")
            if e["kind"] in (
                "BTMSketchCurveSegment/BTCurveGeometryLine",
                "BTMSketchCurveSegment/BTCurveGeometryCircle",
            ):
                register(name + ".start", "startPointId")
                register(name + ".end", "endPointId")
            if e["kind"].endswith("/BTCurveGeometryCircle"):
                register(name + ".center", "centerId")
        mismatches = Counter()
        per_axis = Counter()
        fixed = 0
        total = 0
        errors = []
        slots = Counter()
        for v in c["constraints"]:
            if v["kind"] != "MIRROR":
                continue
            roles = {k: (i, t) for k, i, t in v["refs"]}
            for obj in v["raw"]["message"]["parameters"]:
                m = obj["message"]
                key = m["parameterId"]
                if key.startswith("local") and m.get("value") in alias:
                    roles.setdefault(key, alias[m["value"]])
            if not all(
                k in roles for k in ("localFirst", "localSecond", "localMirror")
            ):
                continue
            a, b, t = [
                shape(es[roles[k][0]], roles[k][1])
                for k in ("localFirst", "localSecond", "localMirror")
            ]
            axes = candidates(a, b, 1e-7)
            if len(axes) != 1 or not t or t[0] != "L":
                continue
            p, q = t[1]
            if abs(p - q) <= 1e-6:
                continue
            total += 1
            ok = all(abs(reflect(axes[0], u) - u) <= 2e-7 for u in (p, q))
            canonical_roles = {
                obj["message"]["parameterId"]: obj["message"].get("value")
                for obj in v["raw"]["message"]["parameters"]
            }
            keys = [
                canonical_roles.get(role)
                for role in ("localFirst", "localSecond", "localMirror")
            ]
            cmp = "unavailable"
            if all(z in canonical and z not in collisions for z in keys):
                from residuals import values, Skip

                cr = {
                    role: shape(es[canonical[z][0]], canonical[z][1])
                    for role, z in zip(
                        ("localFirst", "localSecond", "localMirror"), keys
                    )
                }
                if all(cr.values()):
                    try:
                        cmp = (
                            "fit"
                            if max(map(abs, values("MIRROR", cr, {})[0])) <= 1e-7
                            else "fail"
                        )
                    except Skip:
                        pass
            aligned[("pass_" if ok else "fail_") + cmp] += 1
            if ok:
                continue
            nn, dd = axes[0]
            if nn.real < -1e-8 or (abs(nn.real) <= 1e-8 and nn.imag < 0):
                nn, dd = -nn, -dd
            axis_bins[(round(nn.real, 6), round(nn.imag, 6), round(dd, 6))] += 1
            normal = 1j * (p - q) / abs(p - q)
            ax = (normal, (normal.conjugate() * p).real)
            x, y = a[1], b[1]
            if a[0] == "C":
                x = x[:1]
                y = y[:1]

            def check(u, w):
                return min(
                    max(abs(reflect(ax, j) - k) for j, k in zip(u, z))
                    for z in ([w, w[1::-1] + w[2:]] if len(w) > 1 else [w])
                )

            errors.append(check(x, y))
            mismatches[a[0]] += 1
            per_axis[roles["localMirror"][0]] += 1
            r1, r2 = [roles[name] for name in ("localFirst", "localSecond")]
            slots[
                "/".join(
                    es[i]["kind"].split("Geometry")[-1] + ":" + slot
                    for i, slot in [r1, r2]
                )
            ] += 1

            def alternatives(r, z):
                i, slot = r
                if slot in ["startPointId", "endPointId"]:
                    return [
                        z,
                        shape(
                            es[i],
                            "startPointId" if slot == "endPointId" else "endPointId",
                        )[1],
                    ]
                return [z]

            if (
                min(
                    check(u, w)
                    for u in alternatives(r1, x)
                    for w in alternatives(r2, y)
                )
                <= 1e-7
            ):
                fixed += 1
        if mismatches:
            rows.append(
                dict(
                    canonical=aligned,
                    axis_groups=sorted(axis_bins.values(), reverse=True),
                    duplicate="duplicate" in c["issues"],
                    shard=int(path.stem),
                    ordinal=seq,
                    entities=len(es),
                    constraints=len(c["constraints"]),
                    suppressed=s.get("suppressed", False),
                    comparable=total,
                    mismatch=mismatches,
                    axes=sorted(per_axis.values()),
                    slots=slots,
                    swap_fits=fixed,
                    min_error=min(errors),
                    max_error=max(errors),
                    external="external" in c["issues"],
                )
            )
    return rows


if __name__ == "__main__":
    with ProcessPoolExecutor(5) as pool:
        rows = sum(pool.map(inspect, sorted(Path("data/audit").glob("???.zst"))), [])
    assert sum(sum(r["mismatch"].values()) for r in rows) == 346
    Path("reports/mirror_diagnosis.json").write_text(
        json.dumps(rows, indent=2, sort_keys=True)
    )
