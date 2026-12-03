"""Refresh the example inputs in the standalone JavaScript Pages site."""

import shutil
from pathlib import Path


def build():
    base = Path(__file__).resolve().parent
    target = base / "docs"
    (target / "data").mkdir(parents=True, exist_ok=True)
    for relative in ("data/catalog.csv", "data/supplier.csv"):
        shutil.copyfile(base / relative, target / relative)
    (target / ".nojekyll").touch()


if __name__ == "__main__":
    build()
    print("GitHub Pages files: docs/")
