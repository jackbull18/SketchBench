import csv, json, sys
from collections import Counter
from compare import graph
import networkx as nx

rows = []
for c in map(json.loads, sys.stdin):
    if c["issues"] or not c["constraints"]:
        continue
    kinds = Counter(k["kind"] for k in c["constraints"])
    g = graph(c, range(len(c["constraints"])))
    g.add_nodes_from(("e", i) for i in range(len(c["entities"])))
    rows.append(
        [
            c["id"],
            len(c["entities"]),
            len(c["constraints"]),
            nx.number_connected_components(g),
            kinds["MIRROR"],
            kinds["MIDPOINT"],
            kinds["TANGENT"],
            " ".join(sorted(kinds)),
        ]
    )
w = csv.writer(sys.stdout, lineterminator="\n")
w.writerow("id entities constraints components mirror midpoint tangent types".split())
w.writerows(sorted(rows, key=lambda r: (-sum(r[4:7]), r[1])))
