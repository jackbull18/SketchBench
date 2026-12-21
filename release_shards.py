"""Publish checked four-shard groups to an existing GitHub Release, without overwrite."""

import hashlib, json, subprocess, sys, time, zipfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

TAG = "dataset-v1.1"
ROOT = Path("run-release")


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True)


def assets():
    url = gh(
        "api", "repos/{owner}/{repo}/releases/tags/" + TAG, "--jq", ".assets_url"
    ).strip()
    data = json.loads(gh("api", url + "?per_page=100", "--paginate", "--slurp"))
    return {a["name"]: a for page in data for a in page if a["state"] == "uploaded"}


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def matches(a, size, sha):
    return a and a.get("size") == size and a.get("digest") == "sha256:" + sha


def upload(p):
    size = p.stat().st_size
    sha = digest(p)
    for i in range(4):
        try:
            a = assets().get(p.name)
            if matches(a, size, sha):
                return
            if a:
                raise ValueError("refusing to overwrite " + p.name)
            gh("release", "upload", TAG, str(p))
        except subprocess.CalledProcessError:
            if i == 3:
                raise
        time.sleep(3 + i * 3)
    if not matches(assets().get(p.name), size, sha):
        raise ValueError(p.name)


def name(n):
    return f"Replay-{n:03}.zip"


def group(n):
    return f"Replay-{n:03}-{n + 3:03}.json"


def build(n):
    from full_replay import process

    process(ROOT, n)


def record(n):
    p = ROOT / name(n)
    d = json.loads((ROOT / f"{n:03}.done.json").read_text())
    if digest(p) != d["zip_sha256"] or d["shard"] != n:
        raise ValueError(p)
    d["bytes"] = p.stat().st_size
    methods = Counter()
    clean = Counter()
    with zipfile.ZipFile(p) as z:
        entries = set(z.namelist()) - {"summary.json", "index.jsonl"}
        for line in z.open("index.jsonl"):
            r = json.loads(line)
            entries.remove(r["file"])
            if not r["source"].startswith(f"{n:03}-"):
                raise ValueError("source")
            methods[r["method"]] += 1
            if r["file"].startswith("clean/"):
                if (
                    not r["reference_pass"]
                    or not r["observed"]
                    or r["observed"] != r["expected"]
                ):
                    raise ValueError("label")
                clean[r["method"]] += 1
        if (
            entries
            or sum(methods.values()) != d["replay"]["total"]
            or sum(clean.values()) != d["replay"]["clean"]
        ):
            raise ValueError("counts")
    d.update(methods=methods, clean_by_method=clean)
    return d


def manifest(p, rows):
    totals = {
        k: dict(
            sum(
                (
                    Counter({a: b for a, b in item[k].items() if type(b) == int})
                    for item in rows
                ),
                Counter(),
            )
        )
        for k in ["scan", "replay", "methods", "clean_by_method"]
    }
    p.write_text(json.dumps(dict(totals=totals, shards=rows), indent=2, sort_keys=True))
    return totals


def summary():
    remote = assets()
    rows = []
    for i in range(5, 129, 4):
        a = remote[group(i)]
        p = ROOT / group(i)
        gh("release", "download", TAG, "--pattern", p.name, "--dir", str(ROOT))
        if not matches(a, p.stat().st_size, digest(p)):
            raise ValueError(p)
        rows.extend(json.loads(p.read_text())["shards"])
    if [r["shard"] for r in rows] != list(range(5, 129)):
        raise ValueError("coverage")
    for r in rows:
        if not matches(remote[name(r["shard"])], r["bytes"], r["zip_sha256"]):
            raise ValueError(r["shard"])
    dst = ROOT / "Replay-005-128.json"
    stats = manifest(dst, rows)["replay"]
    upload(dst)
    gh(
        "release",
        "edit",
        TAG,
        "--latest",
        "--notes",
        f"124 个分片，共 {stats['total']:,} 份 Replay，静态校验 clean 共 {stats['clean']:,} 份。每片独立解压，使用 Replay-005-128.json 校验 SHA-256。初值经过扰动，未运行内核。前四片见 dataset-v1.0。来源 https://github.com/PrincetonLIPS/SketchGraphs",
    )


def main(mode, start=5):
    ROOT.mkdir(exist_ok=True)
    if mode == "summary":
        return summary()
    n = int(start)
    if n not in range(5, 129, 4):
        raise ValueError(n)
    ids = list(range(n, n + 4))
    plan = ROOT / "plan.json"
    if mode == "plan":
        remote = assets()
        plan.write_text(
            json.dumps(
                []
                if group(n) in remote and all(name(i) in remote for i in ids)
                else ids
            )
        )
        return
    if json.loads(plan.read_text()) != ids:
        return
    if mode == "build":
        with ProcessPoolExecutor(4) as pool:
            list(pool.map(build, ids))
    elif mode == "upload":
        rows = [record(i) for i in ids]
        for i in ids:
            upload(ROOT / name(i))
        p = ROOT / group(n)
        manifest(p, rows)
        upload(p)
    else:
        raise ValueError(mode)


if __name__ == "__main__":
    main(*sys.argv[1:])
