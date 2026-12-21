"""Compact a validated shard ZIP into a streaming tar.zst, preserving every file."""

import argparse
import hashlib
import io
import json
import tarfile
import zipfile
from pathlib import Path

import zstandard


def compact(root, n, out):
    stem = f"{n:03d}"
    src = root / f"Replay-{stem}.zip"
    record = json.loads((root / f"{stem}.done.json").read_text())
    with src.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != record["zip_sha256"]:
            raise ValueError("source digest")
    path = out / f"Replay-{stem}.tar.zst"
    tmp = path.with_suffix(".tmp")
    if path.exists():
        raise FileExistsError(path)
    signature = hashlib.sha256()
    with (
        zipfile.ZipFile(src) as z,
        tmp.open("wb") as dst,
        zstandard.ZstdCompressor(level=4, write_checksum=True).stream_writer(dst) as w,
        tarfile.open(fileobj=w, mode="w|", format=tarfile.USTAR_FORMAT) as t,
    ):
        for entry in z.infolist():
            name = f"{stem}/{entry.filename}"
            info = tarfile.TarInfo(name)
            info.size = entry.file_size
            data = z.read(entry)
            signature.update(name.encode() + hashlib.sha256(data).digest())
            t.addfile(info, io.BytesIO(data))
    actual = hashlib.sha256()
    with zstandard.open(tmp, "rb") as f, tarfile.open(fileobj=f, mode="r|") as t:
        for m in t:
            actual.update(
                m.name.encode() + hashlib.sha256(t.extractfile(m).read()).digest()
            )
        while f.read(1 << 20):
            pass
    if actual.digest() != signature.digest():
        raise ValueError("repack mismatch")
    tmp.replace(path)
    with path.open("rb") as f:
        record["tar_zst_sha256"] = hashlib.file_digest(f, "sha256").hexdigest()
    (out / f"{stem}.packed.json").write_text(json.dumps(record, indent=2))
    return path


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("n", type=int)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    print(compact(**vars(args)))
