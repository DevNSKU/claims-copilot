"""Download the free search model (134 MB) from Hugging Face and check that it is the right one.

It runs on your own computer, so no text is sent anywhere: python scripts/download_model.py
"""

import hashlib
import sys
import urllib.request
from pathlib import Path

VERSION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
SOURCE = f"https://huggingface.co/BAAI/bge-small-en-v1.5/resolve/{VERSION}"
FILES = {
    "onnx/model.onnx": "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35",
    "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
}


def checksum(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def main() -> None:
    folder = Path("models/bge-small-en-v1.5")
    folder.mkdir(parents=True, exist_ok=True)
    for name, expected in FILES.items():
        target = folder / Path(name).name
        if target.exists() and checksum(target) == expected:
            print(f"{target} is already there.")
            continue
        part = target.with_suffix(".part")
        urllib.request.urlretrieve(f"{SOURCE}/{name}", part)
        if checksum(part) != expected:
            part.unlink()
            sys.exit(f"{name} is not the expected file, so it was deleted.")
        part.rename(target)
        print(f"{target} was downloaded and checked.")


if __name__ == "__main__":
    main()
