"""Compatibility probes, never turn hypotheses into constraints."""

from residuals import (
    paths,
    sketches,
    evaluate,
    aliases,
    shape,
    values,
    Skip,
    Path,
    ProcessPoolExecutor,
    Counter,
    json,
)
from references import candidates, nodes


def scan(path):
    totals = Counter()
    fails = []
    for ordinal, s in enumerate(sketches(path), 1):
        c, rows = evaluate(s)
        es = c["entities"]
        if not rows or s.get("suppressed") or "duplicate" in c["issues"]:
            continue
        if all(err is not None for _, err, _, _ in rows) and any(
            err > 1e-7 for _, err, _, _ in rows
        ):
            fails.append(
                dict(
                    shard=int(path.stem),
                    ordinal=ordinal,
                    entities=len(es),
                    count=len(rows),
                    failed=Counter(k for k, e, _, _ in rows if e > 1e-7),
                    maximum=max(e for k, e, _, _ in rows),
                )
            )
        if "external" not in c["issues"]:
            continue
        alias, bad = aliases(es)
        axes = []
        origin = []
        other = False
        local_pass = True
        local_weak = False
        for v, (k, err, flag, op) in zip(c["constraints"], rows):
            if flag != "external":
                local_pass &= err is not None and err <= 1e-7
                local_weak |= flag is True
                continue
            r = {key: (i, slot) for key, i, slot in v["refs"]}
            ext = []
            invalid = False
            for p in v["raw"]["message"]["parameters"]:
                m = p["message"]
                key = m["parameterId"]
                ref = m.get("value")
                if key.startswith("local"):
                    if ref in bad:
                        invalid = True
                    if key not in r and ref in alias:
                        r[key] = alias[ref]
                    if key not in r:
                        invalid = True
                elif key.startswith("external") or "Query" in p["typeName"]:
                    ext.append(m)
            if invalid or len(ext) != 1:
                other = True
                continue
            ex = ext[0]
            q = ex.get("queries", [])
            if (
                k == "MIRROR"
                and ex["parameterId"] == "externalMirror"
                and set(r) == {"localFirst", "localSecond"}
            ):
                pair = [
                    shape(es[r[x][0]], r[x][1]) for x in ("localFirst", "localSecond")
                ]
                cand = candidates(*pair, 1e-7)
                axes.append((cand, pair))
            elif (
                k == "COINCIDENT"
                and len(r) == 1
                and len(q) == 1
                and q[0]["typeName"] == "BTMIndividualQuery"
                and not any(n.get("geometryIds") for n in nodes(q))
            ):
                j, slot = next(iter(r.values()))
                g = shape(es[j], slot)
                if g and g[0] == "P":
                    origin.append(g[1][0])
                else:
                    other = True
            else:
                other = True
        single = axes and all(len(cand) == 1 for cand, pair in axes)
        common = False
        if single:
            n, d = axes[0][0][0]
            p = d * n
            common = True
            for cand, (a, b) in axes:
                try:
                    res = values(
                        "MIRROR",
                        dict(
                            localMirror=("L", [p, p + 1j * n]),
                            localFirst=a,
                            localSecond=b,
                        ),
                        {},
                    )[0]
                except Skip:
                    common = False
                    break
                if max(map(abs, res)) > 1e-7:
                    common = False
                    break
            if len(axes) > 1:
                totals["multiple_unique"] += 1
                totals["common_axis"] += int(common)
        if len(origin) > 1:
            totals["multiple_origin_tests"] += 1
            totals["all_at_origin"] += int(all(abs(z) <= 1e-7 for z in origin))
            totals["far_apart"] += int(any(abs(z - origin[0]) > 2e-7 for z in origin))
        if (
            not other
            and (axes or origin)
            and (not axes or common)
            and all(abs(z) <= 1e-7 for z in origin)
        ):
            key = "mixed" if axes and origin else "axis" if axes else "point"
            totals[key + "_possible"] += 1
            if local_pass:
                totals[key + "_local_pass"] += 1
                totals[key + "_local_strong"] += int(not local_weak)
                totals[key + "_no_local"] += int(len(rows) == len(axes) + len(origin))
    return totals, fails


if __name__ == "__main__":
    with ProcessPoolExecutor(5) as pool:
        data = list(pool.map(scan, paths()))
    totals = sum((r[0] for r in data), Counter())
    fails = sum((r[1] for r in data), [])
    Path("reports/joint.json").write_text(
        json.dumps(
            dict(compatibility=totals, complete_failures=fails),
            indent=2,
            sort_keys=True,
        )
    )
    print(totals, fails)
