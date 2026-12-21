import json, subprocess, argparse, math, hashlib, statistics
from pathlib import Path
from collections import Counter, defaultdict
import networkx as nx


def graph(case, indices):
    g = nx.Graph()
    for j in indices:
        c = case["constraints"][j]
        g.add_node(("c", j), kind="C:" + c["kind"])
        for k, (role, i, sub) in enumerate(c["refs"]):
            g.add_node(("e", i), kind="E:" + case["entities"][i]["kind"])
            g.add_node((j, k), kind=role + "/" + sub)
            g.add_edges_from([(("c", j), (j, k)), ((j, k), ("e", i))])
    return g


def check(r, c):
    if r["status"] not in ["ok", "failed", "unsupported"]:
        raise ValueError("status")
    if r["status"] == "ok":
        if type(r["full"]) not in (bool, type(None)):
            raise ValueError("full")
        for k in ["ms", "max_residual"]:
            x = r[k]
            if type(x) not in (float, int) or not math.isfinite(x) or x < 0:
                raise ValueError(k)
        for k in ["dof", "redundancy", "largest_block"]:
            if r.get(k) is not None and (type(r[k]) != int or r[k] < 0):
                raise ValueError(k)
        ids = r.get("remaining", [])
        if (
            not isinstance(ids, list)
            or any(type(i) != int or not 0 <= i < len(c["constraints"]) for i in ids)
            or len(set(ids)) != len(ids)
            or (r["full"] and ids)
        ):
            raise ValueError("remaining")
    return r


def invoke(cmd, c, timeout):
    try:
        p = subprocess.run(
            cmd,
            input=json.dumps(c).encode(),
            capture_output=True,
            timeout=timeout,
            check=True,
        )
        return check(json.loads(p.stdout), c)
    except subprocess.TimeoutExpired:
        return dict(status="timeout")
    except subprocess.CalledProcessError as e:
        return dict(status="crash", error=e.stderr.decode(errors="replace")[-500:])
    except (ValueError, TypeError, KeyError, OSError) as e:
        return dict(status="error", error=str(e))


def run(lines, cfg, out):
    out.mkdir()
    counts = Counter()
    times = defaultdict(list)
    buckets = defaultdict(list)
    with (out / "pairs.jsonl").open("w") as f, (out / "gaps.jsonl").open("w") as gaps:
        for line in lines:
            c = json.loads(line)
            counts["total"] += 1
            if c["issues"] or not c["constraints"]:
                counts["excluded"] += 1
                continue
            a, b = [invoke(cfg[k], c, cfg.get("timeout", 20)) for k in ("PSCS", "DCM")]
            row = dict(
                id=c["id"],
                sha256=hashlib.sha256(line.strip().encode()).hexdigest(),
                PSCS=a,
                DCM=b,
            )
            print(json.dumps(row), file=f, flush=True)
            for k, r in zip(("PSCS", "DCM"), (a, b)):
                counts[k + "." + r["status"]] += 1
            if any(r["status"] == "unsupported" for r in (a, b)):
                continue
            counts["attempted_pairs"] += 1
            ok = [
                r["status"] == "ok" and r["max_residual"] <= cfg.get("tol", 1e-7)
                for r in (a, b)
            ]
            counts["accepted_" + str(int(ok[0])) + str(int(ok[1]))] += 1
            if not all(ok):
                continue
            for k, r in zip(("PSCS", "DCM"), (a, b)):
                times[k].append(r["ms"])
            for k in ("dof", "redundancy", "largest_block", "full"):
                if a.get(k) is not None and b.get(k) is not None:
                    counts[k + "_known"] += 1
                    counts[k + "_diff"] += int(a[k] != b[k])
            if None in [a["full"], b["full"]]:
                continue
            counts["full_" + str(int(a["full"])) + str(int(b["full"]))] += 1
            if b["full"] and not a["full"]:
                print(json.dumps(dict(case=c, result=row)), file=gaps)
                if not a.get("remaining"):
                    counts["missing_core"] += 1
                    continue
                g = graph(c, a["remaining"])
                key = nx.weisfeiler_lehman_graph_hash(g, node_attr="kind")
                for h, group in buckets[key]:
                    if nx.is_isomorphic(
                        g,
                        h,
                        node_match=nx.algorithms.isomorphism.categorical_node_match(
                            "kind", ""
                        ),
                    ):
                        break
                else:
                    group = dict(
                        n=0,
                        example=c["id"],
                        types=Counter(
                            c["constraints"][i]["kind"] for i in a["remaining"]
                        ),
                    )
                    buckets[key].append((g, group))
                group["n"] += 1
    summary = dict(
        counts=counts,
        median_ms={k: statistics.median(v) for k, v in times.items()},
        patterns=sorted(
            [r for bucket in buckets.values() for _, r in bucket], key=lambda x: -x["n"]
        ),
    )
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("data")
    p.add_argument("config")
    p.add_argument("out")
    a = p.parse_args()
    with open(a.data) as f:
        print(run(f, json.loads(Path(a.config).read_text()), Path(a.out))["counts"])
