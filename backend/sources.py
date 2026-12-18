"""Pinned public measurements. Raw files live only in real_data/."""

import argparse
import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx

FILES = {
    "netdata": (
        "Performance_4G_Weekday.csv",
        153135492,
        "5d2f209baa962b4b46e60401a4453016059b3dd7079b824121eb6044011eecc0",
        "https://media.githubusercontent.com/media/tsinghua-fib-lab/NetData/ee9e72d20eae11e934a55b1b7301a1a0e679e6cf/",
    ),
    "city": (
        "traceset.zip",
        14997453,
        "b5d3ddeaa4a6caaf4e02de79e0233b4da96d8f9aec68cb92b2e91fc7c8395b8a",
        "https://raw.githubusercontent.com/caesar0301/city-cellular-traffic-map/96efd78d5bea0eda465afd23965ee37e050d2680/",
    ),
}


def verify(path, key):
    _, size, digest, _ = FILES[key]
    if path.is_symlink() or path.parent.is_symlink() or path.stat().st_size != size:
        raise ValueError("Invalid dataset path or size")
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != digest:
            raise ValueError("Dataset checksum mismatch")


def download(key):
    name, size, _, url = FILES[key]
    folder = Path(__file__).resolve().parents[1] / "real_data"
    folder.mkdir(exist_ok=True)
    target = folder / name
    if target.exists():
        verify(target, key)
        return
    with NamedTemporaryFile(dir=folder, delete=False) as out:
        temp = Path(out.name)
    try:
        with (
            httpx.Client(
                timeout=60,
                follow_redirects=True,
                transport=httpx.HTTPTransport(retries=2),
            ) as client,
            temp.open("wb") as stream,
        ):
            while stream.tell() < size:
                start = stream.tell()
                end = min(size, start + 8_000_000) - 1 if key == "netdata" else size - 1
                for attempt in range(3):
                    try:
                        response = client.get(
                            url + name, headers={"Range": f"bytes={start}-{end}"}
                        )
                        response.raise_for_status()
                        if (
                            response.status_code == 200
                            and not start
                            and len(response.content) == size
                        ):
                            stream.write(response.content)
                            break
                        if (
                            response.headers.get("Content-Range")
                            != f"bytes {start}-{end}/{size}"
                            or len(response.content) != end - start + 1
                        ):
                            raise ValueError("Incorrect download range")
                        stream.write(response.content)
                        break
                    except httpx.HTTPError:
                        if attempt == 2:
                            raise
        verify(temp, key)
        if target.exists():
            verify(target, key)
        else:
            target.hardlink_to(temp)
    finally:
        temp.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", choices=list(FILES), nargs="+")
    for key in parser.parse_args().sources:
        download(key)
        print("Verified", key)
