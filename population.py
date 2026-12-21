from pathlib import Path
import numpy as np, json, hashlib

d = Path("data/audit")


def merge(name, size):
    p = d / (name + ".npy")
    h = hashlib.sha256()
    with p.open("wb") as out:
        for i in range(0, size, 8 << 20):
            data = (d / f"{name}.{i:09}").read_bytes()
            assert len(data) == min(size - i, 8 << 20)
            out.write(data)
            h.update(data)
    info[name + "_sha256"] = h.hexdigest()
    a = np.load(p, mmap_mode="r", allow_pickle=False)
    assert a.shape == (15020918,)
    return a


info = {}
length = merge("lengths", 120167472)
assert length.min() > 0
info.update(
    n=len(length),
    operations=int(length.sum()),
    mean=float(length.mean()),
    quantiles={
        str(p): float(np.percentile(length, p))
        for p in [0, 25, 50, 75, 90, 95, 99, 99.9, 100]
    },
    tails={
        str(n): [int((length > n).sum()), int(length[length > n].sum())]
        for n in [50, 100, 250, 640, 1000, 10000]
    },
)
print(info, flush=True)
ids = merge("ids", 480669568)
assert (ids["part_idx"] >= 0).all() and (ids["sketch_idx"] >= 0).all()
a = np.sort(ids)
info["duplicate_keys"] = int(np.count_nonzero(a[1:] == a[:-1]))
runs = np.diff(
    np.r_[0, 1 + np.flatnonzero(a["document_id"][1:] != a["document_id"][:-1]), len(a)]
)
runs.sort()
info.update(
    documents=len(runs),
    max_per_doc=int(runs[-1]),
    top1pct_docs_sketches=int(runs[-len(runs) // 100 :].sum()),
    singletons=int((runs == 1).sum()),
)
print(info, flush=True)
Path("reports/population.json").write_text(json.dumps(info, indent=2))
