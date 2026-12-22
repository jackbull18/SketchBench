import os

os.environ["OPENBLAS_NUM_THREADS"] = "1"
import argparse
import collections
import concurrent.futures as cf
import csv
import hashlib
import io
import itertools
import subprocess
import tempfile
import zipfile
from collections import Counter, defaultdict
from functools import lru_cache
from operator import itemgetter
from pathlib import Path

import igraph as ig
import orjson as j

from replay_preflight import measure
from validate import validate


def kind(c):
    t = c["type"][:-2]
    if t == "DirectionDistance":
        return "PointH" if c["direction"][1] else "PointV"
    return t


def structure(d, n):
    objs = d["objects"]
    cs = d["constraints"]
    ids = list(range(len(objs)))
    for c in cs[n:]:
        a, b = c["arguments"]
        ids[a] = b
    entities = set(ids)
    v = len(entities)
    if v < 10:
        return v, None
    index = {i: k for k, i in enumerate(sorted(entities))}
    edges = []
    for i, c in enumerate(cs[:n]):
        edges.extend((v + i, index[u]) for u in {ids[x] for x in c["arguments"]})
    g = ig.Graph(v + n, edges)
    if not g.is_connected():
        return v, None
    labels = [o["type"] for o in objs]
    links = []
    for i, c in enumerate(cs):
        node = len(labels)
        labels.append(("aux" if i >= n else "src") + kind(c))
        for k, x in enumerate(c["arguments"]):
            if c["type"] == "MidPoint2D" and k == 2:
                links.extend([(node, len(labels)), (len(labels), x)])
                labels.append("mid")
            elif c["type"] == "EqualDistance2D":
                if k % 2 == 0:
                    pair = len(labels)
                    labels.append("pair")
                    links.append((node, pair))
                links.append((pair, x))
            else:
                links.append((node, x))
    h = ig.Graph(len(labels), links)
    classes = {s: k for k, s in enumerate(sorted(set(labels)))}
    perm = h.canonical_permutation(color=[classes[x] for x in labels])
    h.vs["color"] = labels
    hp = h.permute_vertices(perm)
    key = hashlib.sha256(
        j.dumps([hp.vs["color"], sorted(hp.get_edgelist())])
    ).hexdigest()
    return v, [
        key,
        len(edges) - v - n + 1,
        max(map(len, g.biconnected_components()), default=0),
        len(set(map(kind, cs[:n]))),
    ]


def scan(p, expected):
    shard = p.stem[-3:]
    base = Path("meta") / shard
    cnt = collections.Counter()
    with (
        zipfile.ZipFile(p) as z,
        zipfile.ZipFile(
            base.with_suffix(".zip"),
            "w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=1,
        ) as out,
        base.with_suffix(".jsonl").open("wb") as f,
    ):
        for src, group in itertools.groupby(
            map(j.loads, z.open("index.jsonl")), key=itemgetter("source")
        ):
            rows = [
                r
                for r in group
                if r["target"] is not None and r["file"].startswith("clean/")
            ]
            if not rows:
                continue
            m = len(rows)
            cnt["single"] += m
            cnt["sources"] += 1
            n = rows[0]["source_constraints"]
            if n < 11:
                continue
            cnt["constraints"] += m
            d = j.loads(z.read(rows[0]["file"]))["Input"]
            v, info = structure(d, n)
            if v < 10:
                continue
            cnt["entities"] += m
            if not info:
                continue
            cnt["connected"] += m
            cnt["models"] += 1
            choices = {}
            for r in rows:
                assert (
                    r["reference_pass"]
                    and r["observed"] == [r["target"]] == r["expected"]
                )
                c = d["constraints"][r["target"]]
                t = kind(c)
                if t not in choices:
                    choices[t] = []
                choices[t].append(r)
            for t, pool in choices.items():
                r = min(
                    pool,
                    key=lambda x: hashlib.sha256((src + x["file"]).encode()).digest(),
                )
                data = z.read(r["file"])
                out.writestr(r["file"], data)
                f.write(
                    j.dumps(
                        [
                            src,
                            v,
                            n,
                            *info,
                            t,
                            r["method"],
                            r["target"],
                            r["file"],
                            len(pool),
                        ]
                    )
                    + b"\n"
                )
                cnt["options"] += 1
    assert cnt["single"] == expected
    base.with_suffix(".done").write_bytes(j.dumps(cnt))

    print(shard, dict(cnt), flush=True)


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def band(x):
    return min(x[2] // 10, 3) - 1


def selectors(rows):
    # (source, entities, constraints, graph, cycle_rank, biconnected_size, type_count, kind, method, target, path, multiplicity)
    pool = defaultdict(dict)
    graphs = defaultdict(list)
    for x in rows:
        prev = pool[x[7]].get(x[3])
        if prev is None or digest(x[0] + x[10]) < digest(prev[0] + prev[10]):
            pool[x[7]][x[3]] = x
        graphs[x[3]].append(x)
    used = {}
    order = sorted(pool, key=lambda t: (len(pool[t]), t))
    for t in order:
        avail = [x for k, x in pool[t].items() if k not in used and x[4] > 0]
        avail.sort(key=lambda x: (-x[5], -x[6], -x[4], digest(x[3])))
        if len(avail) < 100:
            raise ValueError((t, len(avail)))
        for i in range(100):
            want = [0, 1, 2, 2, 1, 2, 0, 2, 1, 2][i % 10]
            x = next((v for v in avail if band(v) == want), avail[0])
            used[x[3]] = (x, i)
            avail.remove(x)
    count = Counter(x[7] for x, i in used.values())
    for k in sorted(graphs, key=digest):
        if k in used:
            continue
        x = min(graphs[k], key=lambda r: (count[r[7]], digest(r[0] + r[10])))
        used[k] = (x, 100)
        count[x[7]] += 1
    return sorted(used.values(), key=lambda z: (z[1], z[0][7], z[0][3]))


@lru_cache(maxsize=128)
def shard(s):
    return zipfile.ZipFile(f"meta/{s}.zip")


def verify(x):
    src, v, n, key, cycles, block, kinds, typ, _method, target, old, _m = x
    raw = shard(src[:3]).read(old)
    doc = j.loads(raw)
    validate(doc)
    d = doc["Input"]
    assert (
        d == doc["Output"]
        and d["LinearTolerance"] == 1e-8
        and d["AngularTolerance"] == 1e-11
    )
    assert structure(d, n) == (v, [key, cycles, block, kinds])
    assert kind(d["constraints"][target]) == typ
    errors = list(measure(d, True))
    assert [i for i, e in enumerate(errors) if e > 1] == [target]
    ids = list(range(len(d["objects"])))
    for c in d["constraints"][n:]:
        a, b = c["arguments"]
        ids[a] = b
    groups = {i: i for i in set(ids)}
    for i, c in enumerate(d["constraints"][:n]):
        if i == target:
            continue
        g = {groups[ids[a]] for a in c["arguments"]}
        groups = {a: (min(g) if b in g else b) for a, b in groups.items()}
    sig = "-".join(
        d["objects"][a]["type"][:-2] for a in d["constraints"][target]["arguments"]
    )
    return (
        raw,
        errors[target],
        max(errors[:target] + errors[target + 1 :]),
        sig,
        int(len(set(groups.values())) > 1),
    )


def make(base):
    base = Path(base)
    base.mkdir(exist_ok=True)
    rows = []
    tot = Counter()
    for i in range(1, 129):
        tot.update(j.loads(Path(f"meta/{i:03}.done").read_bytes()))
        with open(f"meta/{i:03}.jsonl", "rb") as stream:
            rows.extend(map(j.loads, stream))
    assert (
        tot["single"] == 5182108
        and len(rows) == tot["options"]
        and sum(r[-1] for r in rows) == tot["connected"]
    )
    chosen = selectors(rows)
    print(tot, len(chosen), flush=True)
    sizes = [120, 1200, len(chosen)]
    assert len({x[0] for x, _ in chosen}) == len(chosen)
    files = {
        size: zipfile.ZipFile(
            base / f"SketchBench-{size}.zip", "w", zipfile.ZIP_DEFLATED
        )
        for size in sizes
    }
    meta = []
    summary = {}
    for x, i in chosen:
        src, v, n, key, cycles, block, kinds, typ, method, target, old, _m = x
        raw, gap, rest, sig, split = verify(x)
        dest = f"{method}/{typ}/{src}_{target:03}.replay"
        for size, z in files.items():
            if len(meta) < size:
                z.writestr(dest, raw)
        meta.append(
            {
                "file": dest,
                "source": src,
                "original_zip": "Replay-" + src[:3] + ".zip",
                "original_path": old,
                "method": method,
                "target": target,
                "kind": typ,
                "signature": sig,
                "target_disconnects": split,
                "entities": v,
                "constraints": n,
                "cycles": cycles,
                "largest_block_nodes": block,
                "kinds": kinds,
                "target_over_tol": gap,
                "others_over_tol": rest,
                "structure_sha256": key,
                "file_sha256": hashlib.sha256(raw).hexdigest(),
            }
        )
    for size, z in files.items():
        entries = meta[:size]
        counts = {k: Counter(x[k] for x in entries) for k in ["kind", "method"]}
        counts["constraint_bands"] = Counter(
            "11-19"
            if x["constraints"] < 20
            else "20-29"
            if x["constraints"] < 30
            else "30+"
            for x in entries
        )
        counts["source_shards"] = len({x["source"][:3] for x in entries})
        counts["min_target_over_tol"] = min(x["target_over_tol"] for x in entries)
        counts["max_others_over_tol"] = max(x["others_over_tol"] for x in entries)
        if size <= 1200:
            assert len(counts["kind"]) == 12 and set(counts["kind"].values()) == {
                size // 12
            }
        summary[size] = counts
        buf = io.StringIO()
        wr = csv.DictWriter(buf, fieldnames=list(meta[0]))
        wr.writeheader()
        wr.writerows(entries)
        z.writestr("index.csv", buf.getvalue())
        z.writestr(
            "summary.json",
            j.dumps(
                {"total": size, "selection": counts, "pool": tot}, option=j.OPT_INDENT_2
            ),
        )
        z.writestr("README.md", Path(__file__).with_name("SCREENING.md").read_bytes())
        z.close()
        with zipfile.ZipFile(z.filename) as check:
            assert check.testzip() is None and len(set(check.namelist())) == size + 3
            for e in entries:
                assert (
                    hashlib.sha256(check.read(e["file"])).hexdigest()
                    == e["file_sha256"]
                )
    print(summary, flush=True)


def retrieve(tag, filename, output):
    subprocess.run(
        [
            "curl",
            "-fsSL",
            "--retry",
            "4",
            "--max-time",
            "900",
            f"https://github.com/jackbull18/SketchBench/releases/download/{tag}/{filename}",
            "-o",
            str(output),
        ],
        check=True,
    )


def worker(job):
    record, cache = job
    n = record["shard"]
    name = f"Replay-{n:03}.zip"
    with tempfile.TemporaryDirectory(dir=".") as folder:
        p = cache / name if cache else Path(folder) / name
        if not cache:
            retrieve("dataset-v1.0" if n < 5 else "dataset-v1.1", name, p)
        with p.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != record["zip_sha256"]:
                raise ValueError(name)
        scan(p, record["replay"]["single_target_clean"])


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O to enable checks")
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument(
        "--cache",
        type=Path,
        help="Read both manifests and 128 ZIPs from this directory",
    )
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    cache = args.cache.resolve() if args.cache else None
    args.run.mkdir(parents=True, exist_ok=False)
    os.chdir(args.run)
    Path("meta").mkdir()
    records = []
    for tag, name in [
        ("dataset-v1.0", "Replay-001-004.json"),
        ("dataset-v1.1", "Replay-005-128.json"),
    ]:
        p = cache / name if cache else Path(name)
        if not cache:
            retrieve(tag, name, p)
        records += j.loads(p.read_bytes())["shards"]
    assert [r["shard"] for r in records] == list(range(1, 129))
    with cf.ProcessPoolExecutor(args.workers) as pool:
        list(pool.map(worker, [(r, cache) for r in records]))
    make("results")
