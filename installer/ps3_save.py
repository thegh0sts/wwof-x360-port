"""Import a PS3 save of the game (from RPCS3) into this port: the whole save. (After 007 Quantum of Solace's ps3_save.py.)

The PS3 game keeps one file, SAVE1.DAT, in <dev_hdd0>/home/<user>/savedata/BLES00504-LIST-0 (or the like): a 16-byte
header (0x12345678, the data's size, 0xAABBCCDD, 0x11335577, big-endian), the save, zeros up to 204800 bytes. The save is
the 360 game's own save0.sav, byte for byte the same format, so it's copied as it is: the act and checkpoint, rewards,
challenges, cheats and options. The PS3's one extra challenge is ignored by the 360 game (docs/PS3-SAVES.md).

RPCS3 stores it unencrypted. A PS3 console's copy is encrypted (PARAM.PFD) and is refused with a message: unlike 007's,
this game's secure file ID isn't known here.

Pure Python. The game has a single save slot, so an import replaces the save; the launcher backs it up first.
"""

import json
import struct
import time
import zipfile
from pathlib import Path

SAVE_FILE = "SAVE1.DAT"
HEADER = struct.Struct(">4I")
MAGIC = (0x12345678, 0xAABBCCDD, 0x11335577)

# The port's save: <user data>/<profile>/<title id>/00000001/save0.sav/save0.sav, and its header.
TITLE_ID = 0x575207DA
SAVE_NAME = "save0.sav"
PROFILE = "B13EBABEBABEBABE"  # the SDK's single profile

SAVE_VERSION = 3  # SaveManager.SUPPORT_VERSION: the 360 game refuses an older save

MAX_FILE = 4 << 20  # SAVE1.DAT is 200 KB; anything bigger isn't it


class ImportError_(Exception):
    """A save that can't be imported; `reason` picks the launcher's message, `fields` fills it in."""

    def __init__(self, reason, **fields):
        super().__init__(reason)
        self.reason = reason
        self.fields = fields


# --- the save's contents (Diesel's saved tables, little-endian) ------------------------------------------------------

_INT, _STR, _BOOL, _FLOAT = b"\xde\xe1\xb9\xaa", b"\xe0\xff\x5c\xb4", b"\x4f\xc6\xe2\x84", b"\x8a\x24\xbc\xb1"
_END = b"\x26\x6b\x84\xf2"


def _value(data, at, depth=0):
    """One value at `at`: (value, where the next one starts). An int is a table's size, its keys and values after it."""
    tag = data[at:at + 4]
    at += 4
    if tag == _INT:
        count = struct.unpack_from("<i", data, at)[0]
        at += 4
        if depth > 32 or not 0 <= count <= len(data):
            raise ValueError("table")
        table = {}
        for _ in range(count):
            key, at = _value(data, at, depth + 1)
            if isinstance(key, dict):
                raise ValueError("key")
            table[key], at = _value(data, at, depth + 1)
        return table, at
    if tag == _FLOAT:
        return struct.unpack_from("<f", data, at)[0], at + 4
    if tag == _BOOL:
        return bool(data[at]), at + 1
    if tag == _STR:
        end = data.index(0, at)
        return data[at:end].decode("utf-8", errors="replace"), end + 1
    raise ValueError("tag")


def read_tables(data):
    """A save's progress, profile_info and zone tables. Raises ValueError if it isn't a whole save of the game."""
    try:
        if struct.unpack_from("<I", data, 0)[0] != 2 or data[-4:] != _END:
            raise ValueError("not a save")
        tables, end = _value(data, struct.unpack_from("<I", data, len(data) - 8)[0])
    except (struct.error, IndexError) as e:
        raise ValueError(str(e))
    if end != len(data) - 8 or not isinstance(tables, dict) \
            or not all(isinstance(tables.get(k), dict) for k in ("progress", "profile_info")):
        raise ValueError("not a save")
    return tables


def display_name(tables):
    """The name the game gives a save: the act and the objective ("ACT 1: GET CLOSE TO THE ENEMY ...")."""
    progress = tables["progress"]
    parts = [str(progress.get(k) or "").strip() for k in ("caption", "objective")]
    return ": ".join(p for p in parts if p) or SAVE_NAME


# --- finding and reading the PS3's file ------------------------------------------------------------------------------

def _save_in_zip(path):
    """SAVE1.DAT from a zip (read in memory, nothing extracted), at any depth: (its folder's name, the data)."""
    try:
        with zipfile.ZipFile(path) as z:
            found = {}
            for info in z.infolist():
                folder, _, name = info.filename.replace("\\", "/").rpartition("/")
                if name.upper() == SAVE_FILE and info.file_size <= MAX_FILE:
                    found[folder] = info
            if not found:
                raise ImportError_("no_save", folder=Path(path).name)
            if len(found) > 1:
                raise ImportError_("several", folders=", ".join(sorted(f.rsplit("/", 1)[-1] or Path(path).name
                                                                       for f in found)))
            folder, info = next(iter(found.items()))
            return folder.rsplit("/", 1)[-1] or Path(path).stem, z.read(info)
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as e:  # RuntimeError: an encrypted zip
        raise ImportError_("read", error=str(e))


def open_save(path):
    """A PS3 save of the game, from its SAVE1.DAT or a .zip of its folder. Returns (the save's folder name, the 360
    game's save0.sav, its name). Raises ImportError_."""
    path = Path(path)
    try:
        if zipfile.is_zipfile(path):
            folder, raw = _save_in_zip(path)
        else:
            if path.stat().st_size > MAX_FILE:
                raise ImportError_("not_wanted", file=path.name)
            folder, raw = path.parent.name or path.stem, path.read_bytes()
    except OSError as e:
        raise ImportError_("read", error=str(e))
    if len(raw) < HEADER.size:
        raise ImportError_("not_wanted", file=path.name)
    magic, size, *rest = HEADER.unpack_from(raw)
    if (magic, *rest) != MAGIC:
        # A console's copy keeps the file's name and its round size, but not a readable header.
        encrypted = len(raw) >= 0x10000 and len(raw) % 16 == 0 and len(set(raw[:4096])) > 200
        raise ImportError_("encrypted" if encrypted else "not_wanted", file=path.name)
    data = raw[HEADER.size:HEADER.size + size]
    if len(data) != size:
        raise ImportError_("damaged", file=path.name)
    try:
        tables = read_tables(data)
    except (ValueError, RecursionError):
        raise ImportError_("damaged", file=path.name)
    if tables["progress"].get("version") != SAVE_VERSION:
        raise ImportError_("damaged", file=path.name)
    return folder, data, display_name(tables)


# --- writing it as the port's save -----------------------------------------------------------------------------------

def content_header(name):
    """The runtime's <name>.header (XCONTENT_DATA, big-endian): device 1, type 1 (a saved game), the display name (128
    UTF-16 characters), the file name (42 bytes), the title ID."""
    shown = name.encode("utf-16-be")[:254]
    return (struct.pack(">II", 1, 1) + shown.ljust(256, b"\0") + SAVE_NAME.encode("ascii").ljust(56, b"\0")
            + struct.pack(">II", TITLE_ID, 0))


def save_folder(user_data):
    """<user data>/<profile>/<title id>: where the game's save is, or would be."""
    user_data = Path(user_data)
    title = f"{TITLE_ID:08X}"
    existing = sorted(user_data.glob(f"*/{title}/00000001/{SAVE_NAME}/{SAVE_NAME}"))
    return existing[0].parents[2] if existing else user_data / PROFILE / title


# A record of the import in the user data (as 007's): a backup carries it, and restoring a backup from before the import
# removes it. The game doesn't read it.
MARKER = "ps3_import.json"


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def install_save(data, name, user_data, save_name=""):
    """Writes the save and its header over the game's, and the import's record. Returns the save's folder."""
    root = save_folder(user_data)
    folder = root / "00000001" / SAVE_NAME
    _write(root / "Headers" / "00000001" / (SAVE_NAME + ".header"), content_header(name))
    _write(folder / SAVE_NAME, data)
    record = {"save": save_name, "time": int(time.time()), "folder": folder.relative_to(Path(user_data)).as_posix()}
    _write(Path(user_data) / MARKER, (json.dumps(record, indent=2) + "\n").encode("utf-8"))
    return folder


def imported_from(user_data, folder):
    """The import's record ({"save", "time"}) when the save in `folder` came from a PS3 save, else None."""
    try:
        record = json.loads((Path(user_data) / MARKER).read_text(encoding="utf-8"))
        if not record.get("save") or Path(folder).resolve() != (Path(user_data) / str(record.get("folder"))).resolve():
            return None
    except (OSError, ValueError, AttributeError):
        return None
    return record
