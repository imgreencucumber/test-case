"""Run on Windows: python build_exe.py. Requires PyInstaller 6.20.0."""

import os
import hashlib
import shutil
import subprocess
import sys
import tkinter
from pathlib import Path


if __name__ == "__main__":
    if os.name != "nt":
        raise SystemExit("Сборку Windows exe нужно выполнять на Windows.")
    base = Path(__file__).resolve().parent
    # Fail before packaging if Tcl/Tk is inaccessible in the build environment.
    probe = tkinter.Tk()
    probe.withdraw()
    probe.destroy()
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", "PBM-Compare", "--icon", "NONE", "--distpath", str(base / "dist"),
        "--workpath", str(base / "build/pyinstaller"), "--specpath", str(base / "build"),
        "--add-data", f"{base / 'data'}:data", str(base / "gui.py"),
    ], check=True, cwd=base)
    downloads = base / "downloads"
    downloads.mkdir(exist_ok=True)
    binary = downloads / "PBM-Compare.exe"
    shutil.copyfile(base / "dist/PBM-Compare.exe", binary)
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    (downloads / "SHA256SUMS.txt").write_text(f"{digest}  PBM-Compare.exe\n", encoding="ascii")
    print(base / "dist/PBM-Compare.exe")
