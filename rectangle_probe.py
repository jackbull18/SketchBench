"""Control experiment with the topology of shard 005, nonempty sketch 249."""

from rank_probe import np, inspect, model
from residuals import sketches, evaluate, Path, json, Counter


def experiment():
    s = next(
        s for i, s in enumerate(sketches(Path("data/audit/005.zst")), 1) if i == 249
    )
    c, rows = evaluate(s)
    f, x, scale = model(c, rows)
    assert len(x) == 16 and max(abs(f(x))) < 1e-9
    rng = np.random.default_rng(5249)
    counts = Counter()
    for _ in range(100):
        a, b = rng.uniform(-0.2, 0.2, 2)
        w, h = rng.uniform(0.02, 0.3, 2)
        corners = np.array([[a, b], [a + w, b], [a + w, b - h], [a, b - h]])
        y = np.column_stack((corners, np.roll(corners, -1, axis=0))).ravel()
        for name, z in [("on", y), ("off", y + scale * 1e-3 * rng.normal(size=16))]:
            err = max(abs(f(z)))
            if name == "on":
                assert err < 1e-9
            m, r = inspect(f, z, scale)
            counts[
                name + "_rank_" + (str(r[0]) if len(set(r)) == 1 else "unstable")
            ] += 1
            counts[name + "_pass"] += int(err <= 1e-7)
    counts["original_rank"] = inspect(f, x, scale)[1][0]
    return counts


if __name__ == "__main__":
    out = experiment()
    print(out)
    Path("reports/rectangle.json").write_text(json.dumps(out, indent=2, sort_keys=True))
