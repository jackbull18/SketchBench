import argparse, json, hashlib, tarfile, subprocess, itertools
from pathlib import Path
from collections import Counter
import zstandard


def fetch(n=1, prefix=False):
    name = f"shard_{n:03}_of_128.tar.zst"
    p = Path("data") / ("prefix.zst" if prefix else name)
    p.parent.mkdir(exist_ok=True)
    if not p.exists():
        tmp = p.with_suffix(".part")
        subprocess.run(
            [
                "curl",
                "-fsSL",
                "--retry",
                "3",
                *(["-r", "0-8388607"] if prefix else []),
                "https://sketchgraphs.cs.princeton.edu/shards/" + name,
                "-o",
                str(tmp),
            ],
            check=True,
        )
        if prefix:
            if (
                hashlib.sha256(tmp.read_bytes()[:8388608]).hexdigest()
                != "86389e9d748b5f47d15a604f58b9c2a5a6976642a175a2bc212f073bf1df2a86"
            ):
                raise ValueError("unexpected shard prefix")
        else:
            subprocess.run(["zstd", "-t", str(tmp)], check=True)
        tmp.replace(p)
    return p


def cases(path):
    with (
        zstandard.open(path, "rb") as stream,
        tarfile.open(fileobj=stream, mode="r|") as t,
    ):
        for member in t:
            if member.isfile() and member.name.endswith(".json"):
                try:
                    sketches = json.load(t.extractfile(member))
                except json.JSONDecodeError:
                    import sys

                    print("invalid JSON", member.name, file=sys.stderr)
                    continue
                for i, s in enumerate(sketches):
                    if s["entities"]:
                        yield convert(f"{Path(member.name).stem}_{i}", s)


def convert(key, s):
    aliases = {}
    entities = []
    constraints = []
    issues = []
    for i, e in enumerate(s["entities"]):
        m = e["message"]
        g = m.get("geometry", {})
        entities.append(
            dict(index=i, kind=e["typeName"] + "/" + g.get("typeName", ""), raw=e)
        )
        for k in ["entityId", "startPointId", "endPointId", "centerId"]:
            if m.get(k):
                if m[k] in aliases:
                    issues.append("duplicate")
                aliases[m[k]] = [i, k]
    for j, c in enumerate(s["constraints"]):
        m = c["message"]
        refs = []
        for p in m["parameters"]:
            v = p["message"]
            role = v["parameterId"]
            if role.startswith("local"):
                a = aliases.get(v.get("value"))
                if a is None:
                    issues.append("unresolved")
                else:
                    refs.append([role, *a])
            elif role.startswith("external") or "Query" in p["typeName"]:
                issues.append("external")
        if not refs:
            issues.append("no_local_ref")
        constraints.append(dict(index=j, kind=m["constraintType"], refs=refs, raw=c))
    return dict(
        id=key, entities=entities, constraints=constraints, issues=sorted(set(issues))
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--shard", type=int, choices=range(1, 129), metavar="1..128")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    n = a.shard or 1
    src = fetch(n, not a.shard)
    count = Counter()
    kinds = Counter()
    incidence = Counter()
    dest = Path(f"data/{n:03}.jsonl")
    with dest.with_suffix(".tmp").open("w") as f:
        for c in itertools.islice(cases(src), a.limit if a.shard else a.limit or 1000):
            count["cases"] += 1
            count["entities"] += len(c["entities"])
            count["constraints"] += len(c["constraints"])
            count.update(c["issues"])
            count["clean_constrained"] += int(
                not c["issues"] and bool(c["constraints"])
            )
            types = [v["kind"] for v in c["constraints"]]
            kinds.update(types)
            incidence.update(set(types))
            print(json.dumps(c, separators=(",", ":")), file=f)
    dest.with_suffix(".tmp").replace(dest)
    print(
        json.dumps(
            dict(source=src.name, counts=count, instances=kinds, sketches=incidence),
            indent=2,
            sort_keys=True,
        )
    )
