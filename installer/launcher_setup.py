"""The install without a window, for RecompLauncher's Easy Setup (recomplauncher.json, `--prepare`).

The same steps as the installer's window (wwof_installer.Installer), into the one folder RecompLauncher gives
(RECOMPLAUNCHER_DATA), with two differences: it prints `progress 0.4 Text` lines, and on Windows the C++ build tools
are kept in that folder instead of installed on the PC. Clang, CMake and Ninja are in the release's zip
(build_zip.py). Microsoft's headers and libraries may not be passed on, so they're downloaded from Microsoft, and only
once the player has accepted Microsoft's terms (the two --accept options). The links below never change what they give:
each file is checked against its SHA-256.

It runs again after every update, and for a build that was cancelled: what is already there is kept.
"""

import argparse
import ctypes
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import time
import zipfile
from pathlib import Path

from wwof_installer import (BAD_PATH_CHARACTERS, BUILD_PATH_EXTRA, DATA_DIR, IS_WINDOWS, MAX_BUILD_PATH, InstallError,
                            Installer, bundled_sdk, default_plugin, download, game_folder, payload_dir, sdk_codegen)

MSVC = "14.51.36231"  # what the SDK bundle is built with: older headers or libraries don't link with it
WINDOWS_SDK = "10.0.26100"
_VS = "https://download.visualstudio.microsoft.com/download/pr/"
_NUGET = "https://api.nuget.org/v3-flatcontainer/"
_VC = rf"Contents/VC/Tools/MSVC/{MSVC}/"
# (address, size, SHA-256, what to unpack: a pattern whose group is the path inside, and the folder it goes to)
MICROSOFT_FILES = [
    (_VS + "a62262cf-b9f6-4770-9454-7372ad8fcec0/e6d9cc5f0750cbc40a6b2468991c57ed0044fa2e242295a6d51bc02d72502b05/"
     "Microsoft.VC.14.51.CRT.Headers.base.vsix", 2067137,
     "e6d9cc5f0750cbc40a6b2468991c57ed0044fa2e242295a6d51bc02d72502b05", _VC + r"include/(.+)", "msvc/include"),
    (_VS + "16ac3a9f-21a9-4b80-a1cb-097bd79ea455/b86f502f4092c11af0c99de3e1b535da17d0116af07e8b18dfec58e0b514485c/"
     "Microsoft.VC.14.51.CRT.x64.Desktop.base.vsix", 65954407,
     "b86f502f4092c11af0c99de3e1b535da17d0116af07e8b18dfec58e0b514485c", _VC + r"lib/x64/([^/]+\.lib)", "msvc/lib"),
    (_VS + "16ac3a9f-21a9-4b80-a1cb-097bd79ea455/1f641df0650a8657f6dc4a9fd030bc11c502a3a735a64a39735b9106c353058a/"
     "Microsoft.VC.14.51.CRT.x64.Store.base.vsix", 29600001,
     "1f641df0650a8657f6dc4a9fd030bc11c502a3a735a64a39735b9106c353058a", _VC + r"lib/x64/([^/]+\.lib)", "msvc/lib"),
    (_VS + "3984a6ef-2ffc-4c07-962e-bf9e9b862819/24a1c8dba0376d9b008ac2ba430d13c06664fc6f163511fd7866485030e289af/"
     "Microsoft.VC.14.51.CRT.Redist.X64.base.vsix", 3397395,
     "24a1c8dba0376d9b008ac2ba430d13c06664fc6f163511fd7866485030e289af",
     rf"Contents/VC/Redist/MSVC/{MSVC}/x64/Microsoft\.VC145\.CRT/([^/]+\.dll)", "redist"),
    (_NUGET + "microsoft.windows.sdk.cpp/10.0.26100.7705/microsoft.windows.sdk.cpp.10.0.26100.7705.nupkg", 160402494,
     "ff455660bee071a744715a9665666fa29c07681579d3d815959a9eec5a556424",
     rf"c/Include/{WINDOWS_SDK}\.0/((?:ucrt|shared|um|winrt)/.+(?<!\.idl))", "winsdk/include"),
    (_NUGET + "microsoft.windows.sdk.cpp.x64/10.0.26100.7705/microsoft.windows.sdk.cpp.x64.10.0.26100.7705.nupkg",
     52949537, "ad6ce90ff94010699d29548b3c2b1e52c89eb81143e2199155d9a5c38001b52b",
     r"c/((?:um|ucrt)/x64/.+)", "winsdk/lib"),
]
TOOLS_ID = hashlib.sha256(repr(MICROSOFT_FILES).encode()).hexdigest()[:16]


def open_console():
    """The windowed .exe has no console, so Python leaves stdout and stderr empty: write to what the launcher passed."""
    if IS_WINDOWS and sys.stdout is None:
        import msvcrt
        get = ctypes.windll.kernel32.GetStdHandle
        get.restype = ctypes.c_void_p
        handle = get(-11)  # STD_OUTPUT_HANDLE
        try:
            sys.stdout = open(msvcrt.open_osfhandle(handle, 0), "w", encoding="utf-8", errors="replace")
        except (OSError, TypeError, OverflowError):  # started without one, from a shortcut
            sys.stdout = open(os.devnull, "w", encoding="utf-8")
    else:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr = sys.stdout


def say(text):
    print(text, flush=True)


class Progress:
    """The installer's messages (Installer.ui) as RecompLauncher's progress lines."""

    def __init__(self):
        self.part, self.text, self.last, self.shown, self.error = 0.0, "Starting", "", 0.0, None

    def put(self, message):
        kind = message[0]
        if kind == "progress":
            self.part = max(self.part, message[1])
        elif kind == "status":
            self.text = " ".join(message[1].split())
        elif kind == "error":
            self.error = message[1]
        line = f"progress {self.part:.2f} {self.text}"
        # Again every half minute while a long step only writes to the log: a silent hour counts as stuck.
        if line != self.last or time.monotonic() - self.shown > 30:
            say(line)
            self.last, self.shown = line, time.monotonic()


class State:
    """setup.json: what the last setup finished, so a cancelled one never looks finished.
    edition: the disc whose files are all in game/. build: what the game was built from (build_id).
    tools: the build tools and place the build folder was made with."""

    def __init__(self, path: Path):
        self.path = path
        try:
            self.values = json.loads(path.read_text(encoding="utf-8"))
            self.values.get("edition")
        except (OSError, ValueError, AttributeError):
            self.values = {}

    def get(self, key):
        return self.values.get(key)

    def set(self, **values):
        self.values.update(values)
        part = self.path.with_name(self.path.name + ".part")
        part.write_text(json.dumps(self.values, indent=2), encoding="utf-8")
        part.replace(self.path)


def build_id(edition_id) -> str:
    """What the game is built from: the disc, the project's files, the SDK and the build tools. A release that changes
    none of them needs no new build."""
    h = hashlib.sha256(f"{edition_id} {(bundled_sdk() or Path()).name} {TOOLS_ID if IS_WINDOWS else ''}".encode())
    project = payload_dir() / "project"
    for path in sorted(p for p in project.rglob("*") if p.is_file()):
        h.update(path.relative_to(project).as_posix().encode() + b"\0" + path.read_bytes())
    return h.hexdigest()


def lock(path: Path):
    """The open lock file, or None while another setup has it. The system lets go of it when this program ends, however
    it ends, so a cancelled setup never leaves it locked."""
    f = open(path, "a+")
    try:
        if IS_WINDOWS:
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def check_location(root: Path):
    """Stops before anything is copied or downloaded when the build can't work in this folder."""
    bad = sorted(set(str(root)) & set(BAD_PATH_CHARACTERS))
    if bad or not str(root).isascii():
        raise InstallError("The game's folder has characters in its path that the build tools can't handle: "
                           + (" ".join(bad) if bad else "letters outside the English alphabet")
                           + f"\nMove the game to another library folder, then set it up again. It's in {root}")
    too_long = len(str(root)) + BUILD_PATH_EXTRA - MAX_BUILD_PATH
    if IS_WINDOWS and too_long > 0:
        raise InstallError(f"The game's folder is too deep for the build: its path is {too_long} characters too long."
                           f"\nMove the game to a library folder with a shorter path, for example C:\\Games, then set "
                           f"it up again. It's in {root}")


DAMAGED = "This copy is damaged: its list of files can't be read."


class SetupInstaller(Installer):
    """The installer's steps, with what was finished before kept and the build tools in the game's folder."""

    def __init__(self, source, root: Path, ui, state: State, options, installed):
        super().__init__(source or root / "game", root, ui)
        self.source, self.state, self.options, self.installed = source, state, options, installed
        self.tools = root / "tools"
        self.wrong_copy = None  # why the player's copy can't be used

    def kept(self) -> bool:
        """Whether game/ holds all of this disc's files, from an earlier setup."""
        return self.state.get("edition") == self.disc.edition.id and self.installed_xex_matches()

    def check_disc(self):
        if self.iso.is_dir() and game_folder(self.iso) is None:
            raise InstallError("This folder has no default.xex in it. Choose the folder your disc was extracted into.")
        try:
            super().check_disc()
        except OSError as e:
            raise InstallError(f"This copy couldn't be read ({e.strerror or e}).")
        except (struct.error, ValueError, IndexError, RecursionError):
            raise InstallError(DAMAGED)

    def check_space(self):
        if not self.kept():  # what a first setup needs: a new build goes where the last one was
            super().check_space()

    def extract_game(self):
        if not self.source:
            return
        try:
            if self.source_is_install() and not self.kept():
                raise InstallError("This folder is the game's own, and it isn't complete. Choose your own copy.")
            self.state.set(edition=None)
            super().extract_game()
        except InstallError as e:
            self.wrong_copy = str(e)
            raise
        except (struct.error, ValueError, IndexError, RecursionError):
            self.wrong_copy = DAMAGED
            raise InstallError(DAMAGED)
        self.state.set(edition=self.disc.edition.id)

    # The build tools (Windows; on Linux they're the player's own, as in the installer's window) ----------------
    def ensure_vs(self):
        if not (payload_dir() / "tools").is_dir():
            raise InstallError("This download has no build tools in it. Use the release's windows-x64 zip.")
        if self.read(self.tools / "ready") != TOOLS_ID:
            if not (self.options.accept_msvc_license and self.options.accept_windows_sdk_license):
                raise InstallError("The build needs Microsoft's C++ libraries and Windows SDK, and nothing was "
                                   "downloaded: their license terms haven't been accepted.\nTurn both on, then set "
                                   "the game up again.")
            self.download_tools()
        self.use_tools()
        return self.tools

    @staticmethod
    def read(path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def download_tools(self):
        downloads = self.tools / "downloads"  # kept until all is unpacked: a cancelled download goes on from there
        downloads.mkdir(parents=True, exist_ok=True)
        (self.tools / "ready").unlink(missing_ok=True)
        for old in ("msvc", "redist", "winsdk"):
            shutil.rmtree(self.tools / old, ignore_errors=True)
        total, done = sum(f[1] for f in MICROSOFT_FILES), 0
        self.status(f"Downloading Microsoft's C++ libraries and Windows SDK ({total / 1e6:.0f} MB)...")
        for url, size, sha256, _pattern, _folder in MICROSOFT_FILES:
            file = downloads / sha256
            if not file.is_file():
                self.log(f"Download: {url}")
                part = [0.30 + 0.07 * x / total for x in (done, done + size)]
                self.fetch(url, file, sha256, self.stage(*part))
            done += size
        self.status("Unpacking Microsoft's C++ libraries and Windows SDK...")
        for _url, _size, sha256, pattern, folder in MICROSOFT_FILES:
            with zipfile.ZipFile(downloads / sha256) as z:
                for item in z.infolist():
                    m = re.fullmatch(pattern, item.filename)
                    if m and not item.is_dir():
                        target = self.tools / folder / m.group(1)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with z.open(item) as src, open(target, "wb") as out:
                            shutil.copyfileobj(src, out, 1 << 20)
        (self.tools / "ready").write_text(TOOLS_ID, encoding="utf-8")
        shutil.rmtree(downloads, ignore_errors=True)

    def fetch(self, url, file: Path, sha256, progress):
        part = file.with_name(file.name + ".part")
        for attempt in (1, 2, 3):
            try:
                download(url, part, progress)
                break
            except OSError as e:  # URLError and time-outs are OSErrors too
                self.log(f"Download failed (try {attempt}): {e}")
                if attempt == 3:
                    raise InstallError(f"Couldn't download the build tools from Microsoft ({e}).\nCheck your internet "
                                       "connection and the free space on this drive, then set the game up again.")
                time.sleep(3)
        with open(part, "rb") as f:
            found = hashlib.file_digest(f, "sha256").hexdigest()
        if found != sha256:
            part.unlink()
            raise InstallError("A file downloaded from Microsoft isn't the one this version was made for, so it wasn't "
                               "used.\nSet the game up again. If it happens again, please report it.")
        part.replace(file)

    def use_tools(self):
        """This program's environment, for everything the build starts: these tools alone, whatever the PC has."""
        shipped, system = payload_dir() / "tools", Path(os.environ["SystemRoot"])
        include, lib = self.tools / "winsdk" / "include", self.tools / "winsdk" / "lib"
        for name in ("CC", "CXX", "CFLAGS", "CXXFLAGS", "LDFLAGS", "RCFLAGS", "CMAKE_GENERATOR",
                     "CMAKE_TOOLCHAIN_FILE", "CMAKE_PREFIX_PATH"):
            os.environ.pop(name, None)
        for name, folders in {
            "PATH": [shipped / "llvm" / "bin", shipped / "cmake" / "bin", shipped / "ninja", self.tools / "redist",
                     system / "System32", system],
            "INCLUDE": [self.tools / "msvc" / "include"] + [include / x for x in ("ucrt", "shared", "um", "winrt")],
            "LIB": [self.tools / "msvc" / "lib", lib / "um" / "x64", lib / "ucrt" / "x64"],
            "VCToolsInstallDir": [self.tools / "msvc"],
        }.items():
            os.environ[name] = os.pathsep.join(map(str, folders))

    def build(self, tools, sdk: Path):
        # Other build tools, or a folder RecompLauncher moved: CMake's own files name the old ones, so they go.
        made_with = f"{TOOLS_ID} {self.root}"
        if self.state.get("tools") != made_with:
            (self.exe.parent / "CMakeCache.txt").unlink(missing_ok=True)
            shutil.rmtree(self.exe.parent / "CMakeFiles", ignore_errors=True)
            self.state.set(tools=made_with)
        if not IS_WINDOWS:
            return super().build(tools, sdk)
        if not sdk_codegen(sdk):
            raise InstallError("The ReXGlue SDK is missing its code generator.")
        # clang.exe for C++ too (it goes by the file's name): clang++.exe is the same 108 MB program again.
        clang = (payload_dir() / "tools" / "llvm" / "bin").as_posix()
        compilers = (f'-DCMAKE_C_COMPILER="{clang}/clang.exe" -DCMAKE_CXX_COMPILER="{clang}/clang.exe" '
                     f'-DCMAKE_RC_COMPILER="{clang}/llvm-rc.exe" ')
        self.status("Recompiling the game code (a few minutes)...")
        self.ui.put(("progress", 0.49))
        self.build_project(self.project, f'cd /d "{self.project}" && ', "wwof_codegen", compilers, f"{clang}/clang.exe",
                           sdk.as_posix(), f"out\\build\\{self.exe.parent.name}", 0.56, 0.97,
                           "Building the game... {percent}%")
        if not self.exe.is_file():
            raise InstallError("The build finished but wwof.exe wasn't produced.")
        self.finish_build(sdk)
        for dll in (tools / "redist").glob("*.dll"):  # the PC may not have Microsoft's C++ runtime, or an older one
            shutil.copy2(dll, self.exe.parent / dll.name)

    def make_launchers(self):
        self.installed(self.exe, self.game, self.root, self.disc.edition.id)


def wrong_game(reason) -> int:
    say("wrong-input game " + " ".join(reason.split()))
    return 3


def failed(reason, log=None) -> int:
    # The launcher shows the last lines printed: the reason goes last.
    text = re.sub(r'\s*Click "Open log" for details\.', "", reason)
    head, _, output = text.partition("Last output:\n")
    if output:
        say(output)
    if log:
        say(f"The whole log: {log}")
    for line in head.splitlines():
        if line.strip():
            say(line.strip())
    return 1


def prepare(argv, installed) -> int:
    """Sets the game up in RECOMPLAUNCHER_DATA. installed(exe, game, root, edition id) is called once it's built."""
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--game", type=Path, help="the disc image (.iso) or the extracted game folder; left out, the "
                                                  "game is built from the files an earlier setup kept")
    parser.add_argument("--accept-msvc-license", action="store_true")
    parser.add_argument("--accept-windows-sdk-license", action="store_true")
    options = parser.parse_args(argv)
    if not DATA_DIR:
        return failed("RECOMPLAUNCHER_DATA isn't set: it names the folder the game is set up in.")
    root = DATA_DIR
    try:
        check_location(root)
        root.mkdir(parents=True, exist_ok=True)
        held = lock(root / "setup.lock")
        if held is None:
            return failed("This game is already being set up. Wait for that to finish.")
        with held:
            return run(options, root, installed)
    except InstallError as e:
        return failed(str(e))
    except OSError as e:
        return failed(f"The game's folder couldn't be used ({e}).")


def run(options, root: Path, installed) -> int:
    progress, state = Progress(), State(root / "setup.json")
    job = SetupInstaller(options.game, root, progress, state, options, installed)
    progress.put(("status", "Checking your copy of the game"))
    try:
        job.check_disc()
    except InstallError as e:
        if options.game:
            return wrong_game(str(e))
        return failed("The game's files from the last setup are gone. Choose your copy of the game, then set it up "
                      "again.")
    if not options.game and not job.kept():
        return failed("The game's files from the last setup aren't complete. Choose your copy of the game, then set it "
                      "up again.")
    build = build_id(job.disc.edition.id)
    if state.get("build") == build and job.kept() and job.exe.is_file() and default_plugin(job.exe) == "native":
        if options.game:  # game files that went missing or changed since are put back from the copy
            try:
                job.extract_game()
            except InstallError as e:
                return wrong_game(str(e))
        say("progress 1 Already built")
        return 0
    state.set(build=None)
    job.run()
    if job.wrong_copy:
        return wrong_game(job.wrong_copy)
    if progress.error:
        return failed(progress.error, job.log_path)
    state.set(build=build)
    say("progress 1 Ready to play")
    return 0
