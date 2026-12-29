"""Builds dist\\WantedWeaponsOfFate-<version>-windows-x64.zip, the download RecompLauncher installs.

The same program as WantedWeaponsOfFate.exe, but as a folder (PyInstaller's onedir), with recomplauncher.json at the
top and the free build tools that `--prepare` uses (launcher_setup.py): Clang and LLD, CMake, Ninja. Only the parts the
build needs, taken from their projects' own releases, each checked against its SHA-256. Nothing of Microsoft's is in it.

Run after build_installer.bat, which fills payload\\:  python build_zip.py
"""

import hashlib
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE / "build" / "zip"
NAME = "WantedWeaponsOfFate"
GITHUB = "https://github.com/"
RAW = "https://raw.githubusercontent.com/"
# (address, SHA-256, what to take: a pattern whose group is the path inside payload\tools, and the folder it goes to)
TOOLS = [
    (GITHUB + "llvm/llvm-project/releases/download/llvmorg-22.1.8/clang%2Bllvm-22.1.8-x86_64-pc-windows-msvc.tar.xz",
     "d96c2cc1736f4eb7fa43cb9bbdf56d93551a9ae0a9aadb9c99c3c3b2b712a234",
     r"[^/]+/(bin/(?:clang|lld-link|llvm-rc)\.exe|lib/clang/22/include/.+|"
     r"lib/clang/22/lib/windows/clang_rt\.builtins-x86_64\.lib)", "llvm"),
    (GITHUB + "Kitware/CMake/releases/download/v3.31.8/cmake-3.31.8-windows-x86_64.zip",
     "81aa9964dbabd71fe02e7ec50472fd3ad56138c49944515ece9001efbff8d719",
     r"[^/]+/(bin/cmake\.exe|share/cmake-3\.31/.+|doc/cmake/.*(?:Copyright\.txt|LICENSE|COPYING))", "cmake"),
    (GITHUB + "ninja-build/ninja/releases/download/v1.12.1/ninja-win.zip",
     "f550fec705b6d6ff58f2db3c374c2277a37691678d6aba463adcbb129108467a", r"(ninja\.exe)", "ninja"),
    (RAW + "llvm/llvm-project/llvmorg-22.1.8/llvm/LICENSE.TXT",
     "8d85c1057d742e597985c7d4e6320b015a9139385cff4cbae06ffc0ebe89afee", None, "llvm/LICENSE.TXT"),
    (RAW + "ninja-build/ninja/v1.12.1/COPYING",
     "eb7e9ab9690124c5c9f42bdc81383d886a3dede26345b6ed15bbad7caf81f7ea", None, "ninja/COPYING"),
]


def fetch(url, sha256) -> Path:
    file = WORK / "downloads" / sha256
    if not file.is_file():
        print("Downloading", url)
        file.parent.mkdir(parents=True, exist_ok=True)
        part = file.with_name(file.name + ".part")
        with urllib.request.urlopen(url, timeout=60) as r, open(part, "wb") as out:
            shutil.copyfileobj(r, out, 1 << 20)
        with open(part, "rb") as f:
            found = hashlib.file_digest(f, "sha256").hexdigest()
        if found != sha256:
            sys.exit(f"{url}\nhas the SHA-256 {found}, not {sha256}.")
        part.replace(file)
    return file


def files_in(archive: Path):
    """(path, open file) for every file in a .zip or .tar.xz, in the archive's order."""
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            for item in z.infolist():
                if not item.is_dir():
                    yield item.filename, z.open(item)
    else:
        with tarfile.open(archive, "r|xz") as t:
            for item in t:
                if item.isfile():
                    yield item.name, t.extractfile(item)


def collect_tools(folder: Path):
    shutil.rmtree(folder, ignore_errors=True)
    for url, sha256, pattern, into in TOOLS:
        archive = fetch(url, sha256)
        if pattern is None:
            shutil.copyfile(archive, folder / into)
            continue
        for name, src in files_in(archive):
            m = re.fullmatch(pattern, name)
            if m:
                target = folder / into / m.group(1)
                target.parent.mkdir(parents=True, exist_ok=True)
                with src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
    for need in ("llvm/bin/clang.exe", "llvm/bin/lld-link.exe", "llvm/bin/llvm-rc.exe", "cmake/bin/cmake.exe",
                 "ninja/ninja.exe"):
        if not (folder / need).is_file():
            sys.exit(f"{need} wasn't in its archive.")


def main():
    if not (HERE / "payload" / "sdk").is_dir():
        sys.exit("payload\\ is missing: run build_installer.bat first.")
    version = re.search(r'(?m)^VERSION = "(.+)"', (HERE / "wwof_launcher.py").read_text(encoding="utf-8")).group(1)
    collect_tools(WORK / "tools")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--windowed", "--name", NAME,
                    "--icon", str(HERE / "icon.ico"), "--add-data", f"{HERE / 'payload'};payload",
                    "--add-data", f"{WORK / 'tools'};payload/tools", "--add-data", f"{HERE / 'icon.ico'};.",
                    "--specpath", str(WORK), "--workpath", str(WORK / "work"), "--distpath", str(WORK / "dist"),
                    str(HERE / "wwof_launcher.py")], check=True)
    program = WORK / "dist" / NAME
    shutil.copyfile(HERE.parent / "recomplauncher.json", program / "recomplauncher.json")
    out = HERE / "dist" / f"{NAME}-{version}-windows-x64.zip"
    out.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for path in sorted(p for p in program.rglob("*") if p.is_file()):
            z.write(path, path.relative_to(program))
    print(f"Done: {out} ({out.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
