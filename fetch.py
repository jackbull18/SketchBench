from pathlib import Path
import subprocess, concurrent.futures as cf, sys

root = "https://sketchgraphs.cs.princeton.edu/"
d = Path("data/audit")
d.mkdir(parents=True, exist_ok=True)


def get(job):
    url, a, b, out = job
    if out.exists() and out.stat().st_size == b - a:
        return
    tmp = out.with_name(out.name + ".partial")
    subprocess.run(
        [
            "curl",
            "--retry",
            "4",
            "--max-time",
            "120",
            "-fsSL",
            "-r",
            f"{a}-{b - 1}",
            root + url,
            "-o",
            str(tmp),
        ],
        check=True,
    )
    if tmp.stat().st_size != b - a:
        raise ValueError(out)
    tmp.replace(out)


if __name__ == "__main__":
    jobs = []
    for key, start, size in [
        ("lengths", 14387760153, 120167472),
        ("ids", 14507927625, 480669568),
    ]:
        for i in range(0, size, 8 << 20):
            jobs.append(
                (
                    "sequence/sg_all.npy",
                    start + i,
                    start + min(i + (8 << 20), size),
                    d / f"{key}.{i:09}",
                )
            )
    if "raw" in sys.argv:
        jobs.extend(
            (
                f"shards/shard_{i:03}_of_128.tar.zst",
                0,
                (32 if i in (6, 7) else 2) << 20,
                d / f"{i:03}.zst",
            )
            for i in range(1, 129)
        )
    with cf.ThreadPoolExecutor(6) as pool:
        list(pool.map(get, jobs))
