"""Select one release per connected source, favouring rare operations."""

import csv, gzip, json, hashlib
from collections import Counter, defaultdict
from pathlib import Path


def key(src, item):
    return (src["id"], item["target"])


def kind(src, item):
    return src["constraints"][item["target"]][0]


def select():
    groups = defaultdict(list)
    freq = Counter()
    fingerprints = set()
    with gzip.open("data/p0.jsonl.gz", "rt") as f:
        for row in map(json.loads, f):
            s = row["source"]
            for x in row["cases"]:
                fingerprints.add(
                    hashlib.sha256(
                        json.dumps(
                            [s["types"], s["constraints"], x["initial"]], sort_keys=True
                        ).encode()
                    ).digest()
                )
                if (
                    x["target"] is None
                    or s["components"] != 1
                    or len(s["types"]) < 10
                    or len(s["constraints"]) < 11
                ):
                    continue
                groups[s["id"]].append((s, x))
                freq[kind(s, x)] += 1
    chosen = Counter()
    short = []
    others = []
    for name, group in sorted(
        groups.items(), key=lambda p: (len({kind(*pair) for pair in p[1]}), p[0])
    ):

        def score(pair):
            k = kind(*pair)
            c = pair[1]
            return (
                chosen[k],
                freq[k],
                -c["iterations"],
                -len(c["modified"]),
                c["target"],
            )

        group.sort(key=score)
        short.append(group[0])
        others.extend(group[1:])
        chosen[kind(*group[0])] += 1
    for label, rows in [("smoke", short), ("focused", short + others)]:
        with (
            gzip.open("data/" + label + ".jsonl.gz", "wt") as f,
            open("data/" + label + ".csv", "w", newline="") as idx,
        ):
            w = csv.writer(idx)
            w.writerow(
                "id method target_index target_type entities constraints modified peak retained_peak corrections".split()
            )
            for s, x in rows:
                print(json.dumps(dict(source=s, case=x), allow_nan=False), file=f)
                w.writerow(
                    [
                        s["id"],
                        x["method"],
                        x["target"],
                        kind(s, x),
                        len(s["types"]),
                        len(s["constraints"]),
                        len(x["modified"]),
                        x["peak"],
                        x["others"],
                        x["iterations"],
                    ]
                )
    summary = dict(smoke=chosen, focused=freq, distinct_exact_inputs=len(fingerprints))
    Path("reports/p0_selection.json").write_text(
        json.dumps(summary, sort_keys=True, indent=2)
    )
    print(summary)


if __name__ == "__main__":
    select()
