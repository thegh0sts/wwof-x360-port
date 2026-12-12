"""
Wanted: Weapons of Fate - PC launcher.

Shows the installer if the game isn't installed yet; otherwise a settings screen and a Play button.
On Play it writes the launcher's settings into wwof.toml (beside wwof.exe) and starts wwof.exe with the
native renderer's environment settings. None of the game's files are changed.

Settings are saved in %LOCALAPPDATA%\\WantedWeaponsOfFatePC\\settings.json.
Adapted from the 007: Quantum of Solace port's launcher (thegh0sts/007-QOS-X360-PORT, 0.2.8), cut to one
program, itself from the Eat Lead and The Bourne Conspiracy ports' launchers.
"""

import json
import mmap
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
import webbrowser
import zipfile
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

import editions
import launcher_text
import xex_achievements
from launcher_text import tr, tr_label
from wwof_installer import (ACCENT, ACCENT_HOVER, APP_NAME, BG, EDGE, KNOB, TROUGH, GROUND_TOP, ON_GROUND, ON_GROUND_DIM, TAB_OFF,
                           TAB_OFF_HOVER, UNLIT, UNLIT_HOVER, GroundBar, PosterHeader, IS_WINDOWS, SlimScrollbar,
                           clean_env, data_home, desktop_dir, dropdown, DIM,
                           exe_name, FG, HEAD_FONT, LAUNCHER_HOME, ON_ACCENT, open_path, plugin_glob, TITLE_FONT, TITLE_TEXT,
                           InstallView, install_info_path, make_root, start_game, supported_editions)

VERSION = "0.1.3"
# The last launcher version that changed the game itself: installs built before it are asked to rebuild.
GAME_VERSION = "0.1.3"
RELEASES_API = "https://api.github.com/repos/thegh0sts/wwof-x360-port/releases/latest"
RELEASES_URL = "https://github.com/thegh0sts/wwof-x360-port/releases/latest"
# The release file "Download and update" fetches: the Windows launcher, or the Linux one (the GitHub workflow's
# WantedWeaponsOfFate-linux-x86_64, one program like the .exe).
UPDATE_ASSET = "WantedWeaponsOfFate.exe" if IS_WINDOWS else "WantedWeaponsOfFate-linux-x86_64"
SETTINGS_PATH = LAUNCHER_HOME / "settings.json"
PANEL = "#1d160d"  # the card the settings sit on (wwof_installer.PANEL)

TABS = ("Game setup", "Display", "Graphics", "Audio", "Controls", "Saves", "Achievements", "Credits")
# The Credits tab: (name, what it gave the port, website or None). Names aren't translated; the texts are.
CREDITS = [
    ("ReXGlue SDK", "The recompiler and runtime that turn the Xbox 360 game into a PC program, built from the Xenia "
                    "emulator.", "https://github.com/rexglue/rexglue-sdk"),
    ("Skullburglar", "The native Vulkan renderer and SDK performance patches. BSD 3-Clause licence.",
     "https://github.com/nlwstein/skullburglar"),
    ("Xenia", "The Xbox 360 emulator the SDK's runtime comes from.", "https://xenia.jp"),
    ("AMD FidelityFX", "FSR 1 upscaling and CAS sharpening.", "https://gpuopen.com"),
    ("Launcher", "Adapted from this author's 007: Quantum of Solace, Eat Lead and The Bourne Conspiracy ports.", None),
]
# The game's languages -> XLanguage ids (--user_language). Which of them a disc has: editions/<disc>/disc.json.
LANGUAGES = {name: lang[2] for name, lang in editions.LANGUAGES.items()}  # game language -> XLanguage id

RESOLUTIONS = ["Original (720p)", "1080p", "1440p", "4K"]
# Display mode, one selector (user, 7 Dec 18:01; a Fullscreen switch and a Borderless / Exclusive choice before):
# Fullscreen switches the display itself to the output resolution (the SDK's fullscreen_exclusive, at the screen's
# best refresh rate for it); Borderless covers the screen with a window at the desktop's own display mode (fast
# Alt+Tab, overlays work, the output resolution scaled to the screen; what "Fullscreen" was until 7 Dec); Windowed is
# a window sized to the output resolution (shrunk to fit the screen).
DISPLAY_MODES = ["Fullscreen", "Borderless", "Windowed"]
# Field of view (src/fov.cpp --fov_scale, 11 Dec): every camera's angle times this, so aiming zoom and cutscenes keep
# their changes in proportion.
FOV_SCALES = ["1.0", "1.1", "1.2", "1.3", "1.4"]
# Aiming zoom (src/fov.cpp --aim_zoom, 12 Dec): how much of the game's aiming zoom is kept.
AIM_ZOOMS = ["0.0", "0.5", "0.75", "1.0", "1.25", "1.5"]


def monitor_count():
    """How many screens Windows has (SM_CMONITORS); 1 elsewhere or if it can't tell."""
    try:
        import ctypes
        return max(1, int(ctypes.windll.user32.GetSystemMetrics(80)))
    except (AttributeError, OSError, ValueError):
        return 1


_GPUS = None


def vulkan_gpus():
    """The graphics cards' names in Vulkan's order: the SDK's vulkan_device index is a position in this list. Asked
    of the Vulkan loader (vulkan-1.dll / libvulkan.so.1) through ctypes, once; [] if there's no Vulkan."""
    global _GPUS
    if _GPUS is not None:
        return _GPUS
    _GPUS = []
    try:
        import ctypes

        class InstanceInfo(ctypes.Structure):  # VkInstanceCreateInfo
            _fields_ = [("sType", ctypes.c_int), ("pNext", ctypes.c_void_p), ("flags", ctypes.c_uint32),
                        ("pApplicationInfo", ctypes.c_void_p), ("enabledLayerCount", ctypes.c_uint32),
                        ("ppEnabledLayerNames", ctypes.c_void_p), ("enabledExtensionCount", ctypes.c_uint32),
                        ("ppEnabledExtensionNames", ctypes.c_void_p)]
        vk = ctypes.WinDLL("vulkan-1.dll") if IS_WINDOWS else ctypes.CDLL("libvulkan.so.1")
        vk.vkCreateInstance.restype = ctypes.c_int
        vk.vkCreateInstance.argtypes = [ctypes.POINTER(InstanceInfo), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        vk.vkEnumeratePhysicalDevices.restype = ctypes.c_int
        vk.vkEnumeratePhysicalDevices.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
        vk.vkGetPhysicalDeviceProperties.restype = None
        vk.vkGetPhysicalDeviceProperties.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        vk.vkDestroyInstance.restype = None
        vk.vkDestroyInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        info = InstanceInfo(sType=1)  # VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, no application info or extensions
        instance = ctypes.c_void_p()
        if vk.vkCreateInstance(ctypes.byref(info), None, ctypes.byref(instance)) != 0:
            return _GPUS
        try:
            count = ctypes.c_uint32(0)
            vk.vkEnumeratePhysicalDevices(instance, ctypes.byref(count), None)
            devices = (ctypes.c_void_p * count.value)()
            vk.vkEnumeratePhysicalDevices(instance, ctypes.byref(count), devices)
            for i in range(count.value):
                props = ctypes.create_string_buffer(4096)  # VkPhysicalDeviceProperties is 824 bytes
                vk.vkGetPhysicalDeviceProperties(devices[i], props)
                # deviceName: char[256] after apiVersion, driverVersion, vendorID, deviceID, deviceType.
                _GPUS.append(props.raw[20:276].split(b"\0", 1)[0].decode("utf-8", "replace").strip())
        finally:
            vk.vkDestroyInstance(instance, None)
    except (OSError, AttributeError, ValueError, TypeError):
        pass
    return _GPUS


def gpu_index(name):
    """The vulkan_device for a card saved by name (names survive a card being added or removed; indices don't):
    -1 (the SDK's pick: a dedicated card first) for Auto or a card that isn't there now."""
    gpus = vulkan_gpus() if name and name != "Auto" else []
    return gpus.index(name) if name in gpus else -1
# Ultrawide output resolutions (experimental; from the Bourne launcher, user 11 Dec): they also set the picture's
# shape: the game draws a wider 720-line picture (--aspect_ratio, src/ultrawide.cpp: 1680 x 720 at 21:9) with the
# cameras widened to match (src/fov.cpp) and the lighting width with it (src/frame_rate.cpp), and the render
# resolutions offered are that shape too (render_scales).
ULTRAWIDE = ["2560×1080 ultrawide (experimental)", "3440×1440 ultrawide (experimental)",
             "3840×1600 ultrawide (experimental)"]
RES_FLAG = {"1080p": "1080p", "1440p": "1440p", "4K": "4k"}
RES_SIZE = {"Original (720p)": (1280, 720), "1080p": (1920, 1080), "1440p": (2560, 1440), "4K": (3840, 2160),
            ULTRAWIDE[0]: (2560, 1080), ULTRAWIDE[1]: (3440, 1440), ULTRAWIDE[2]: (3840, 1600)}
# Screen ratio (Display tab): which of the two lists the output resolution is chosen from.
RATIOS = ["16:9", "21:9"]


def is_ultrawide(resolution):
    return resolution in ULTRAWIDE


def ratio_resolutions(ratio):
    """The output resolutions offered for a screen ratio."""
    return list(ULTRAWIDE) if ratio == RATIOS[1] else list(RESOLUTIONS)


def resolution_labels(resolutions):
    """Short names on the selector: 720p .. 4K for 16:9, the size for an ultrawide one."""
    short = {"Original (720p)": "720p", "1080p": "1080p", "1440p": "1440p", "4K": "4K"}
    return [short.get(r) or r.split(" ")[0] for r in resolutions]


def picture_width(resolution):
    """The game's 720-line picture width for an output resolution: 1280 for 16:9, wider for ultrawide (720 x the
    screen's shape, to 8 pixels, as src/ultrawide.cpp rounds it)."""
    if not is_ultrawide(resolution):
        return 1280
    w, h = RES_SIZE[resolution]
    return round(720 * w / h / 8) * 8
# Render resolution: the size the native renderer draws at (BOTS_GFX_RENDER_SCALE); the game itself draws 1280x720
# (its lighting at 1120x640, dieselx.cfg). Not tested in this game yet: deferred lighting reads exact pixel positions
# (SDK patch 0012 scales them), so the original stays the default.
SCALES = ["1280×720 (original)", "1920×1080", "2560×1440", "3840×2160 (demanding)"]
SCALE_FACTOR = {SCALES[0]: 1, SCALES[1]: 1.5, SCALES[2]: 2, SCALES[3]: 3}


def render_scales(resolution):
    """Render resolutions offered for an output resolution (Bourne's): the 16:9 list for 16:9 outputs; for an
    ultrawide output, its own shape at 720, 1080 and 1440 lines plus its exact size (no 2160: too demanding)."""
    if not is_ultrawide(resolution):
        return list(SCALES)
    pw = picture_width(resolution)
    w, h = RES_SIZE[resolution]
    out = []
    for k in sorted({1, 1.5, 2, h / 720}):
        label = f"{round(pw * k)}×{round(720 * k)}"
        if k == 1:
            label += " (original height)"
        elif abs(k - h / 720) < 1e-6:
            label += " (your screen)"
        out.append(label)
    return out


def render_labels(scales):
    """Short names on the selector: 720p .. 2160p, "UW 1080p" for an ultrawide one."""
    out = []
    for s in scales:
        height = s.split("×")[1].split(" ")[0]
        out.append(("UW " if s not in SCALES else "") + f"{height}p")
    return out


def scale_factor(label):
    """The render scale a render-resolution label stands for (its height / 720)."""
    if label in SCALE_FACTOR:
        return SCALE_FACTOR[label]
    try:
        return int(label.split("×")[1].split()[0]) / 720
    except (IndexError, ValueError):
        return 1


def matching_scale(resolution, label):
    """The render resolution for this output closest to an earlier choice (by render scale)."""
    options = render_scales(resolution)
    if label in options:
        return label
    want = scale_factor(label)
    return min(options, key=lambda o: abs(scale_factor(o) - want))
# SMAA 1x (native 0121, BOTS_GFX_SMAA): smoother edges than no AA without FXAA's blur (A/B 29 Nov).
AA = ["Off", "SMAA", "FXAA"]  # "FXAA (strong)" dropped in 0.2.5 (saved choice becomes FXAA)
# How the picture is scaled to the window (the runtime presenter's --present_effect, Vulkan and D3D12 alike): AMD
# FidelityFX FSR 1 (EASU upscaling + RCAS sharpening) or CAS (sharpening). Spatial only: FSR 2/3 need motion vectors,
# which the native renderer doesn't make.
UPSCALING = ["Bilinear (original)", "AMD FSR 1", "AMD CAS (sharpen only)"]
UPSCALING_EFFECT = {UPSCALING[1]: "fsr", UPSCALING[2]: "cas"}
FXAA_MODE = {"FXAA": "1"}
TEXTURE_FILTERING = ["Game's own", "Anisotropic 4x", "Anisotropic 8x", "Anisotropic 16x"]
ANISOTROPY = {TEXTURE_FILTERING[1]: 4, TEXTURE_FILTERING[2]: 8, TEXTURE_FILTERING[3]: 16}
# Frame rate (src/frame_rate.cpp: --frame_rate), in this order (user, 3 Dec). 30 and 60 are the game's own wait for
# the display (dieselx.cfg's vsync_interval 2 / 1; 60 is the console's); 90 and 120 are the host frame limiter with
# no game wait (frame_pacing.cpp, from Bourne); Uncapped neither (ran without problems in a first test, 3 Dec 2026).
FPS = ["30", "60 (original)", "90", "120", "Uncapped"]
FPS_RATE = {FPS[0]: 30, FPS[1]: 60, FPS[2]: 90, FPS[3]: 120, FPS[4]: 0}
# V-sync, a Disabled | Enabled selector (user, 12 Dec; a switch until then, on by default). Saved as "on" / "off":
# an older settings file's true / false isn't one of them, so it starts at the new default, Disabled.
VSYNC = ["off", "on"]
# Skip intro videos and Achievement pop-ups: Disabled | Enabled selectors too (user, 12 Dec; switches until then).
# Saved as "off" / "on" (hide_achievements keeps its name, so it's "on" when the pop-ups are Disabled); an older
# settings file's true / false is carried over by load_settings.
OFF_ON = ["off", "on"]
FPS_COUNTER = ["Off", "FPS", "Detailed (frame times, GPU, CPU, memory)"]
# Input device (Controls tab; back in the launcher 6 Dec, user, after mouse look, keyboard prompts and the title
# menu's hold-to-quit were tested). Auto: a controller, with Xbox or PlayStation prompts to match the one connected.
# Keyboard and mouse: --mnk_mode --mnk_mouse (src/kbm_binds.cpp keys, src/mouse_look.cpp direct mouse look); the
# prompts follow the last input (keys from prompts/keyboard.txt, or a pad's buttons if one is used). Xbox /
# PlayStation controller: a controller with those prompts fixed (src/pad_prompts.cpp --pad_prompts). Only the chosen
# device's settings are shown (user 6 Dec 09:52).
INPUT_DEVICES = ["Auto", "Keyboard and mouse", "Xbox controller", "PlayStation controller"]
INPUT_PROMPTS = {"Auto": "auto", "Keyboard and mouse": "auto", "Xbox controller": "xbox",
                 "PlayStation controller": "playstation"}
# The setting before 6 Dec: button_prompts Auto / Xbox / PlayStation (controller only).
OLD_BUTTON_PROMPTS = {"Auto": "Auto", "Xbox": "Xbox controller", "PlayStation": "PlayStation controller"}
# Default keys (src/kbm_binds.cpp SetDefaults; keybind_* in wwof.toml change them).
KBM_KEYS = ("W A S D move, mouse looks, left button shoots, right button aims, Shift curves a bullet (hold, steer "
            "with the mouse, let go), Space or Enter jumps / confirms, E or Backspace takes cover / goes back, R "
            "reloads, Q or F picks up, Tab switches weapon, T shows objectives, Esc pauses, arrow keys move in menus.")
# Render threads (Graphics tab): 1 = the renderer alone (original), 2 = plus the draw-recording thread (native patch
# 0093, BOTS_GFX_RECORD_THREAD), 3 = plus the texture worker (native patch 0099, BOTS_GFX_WORKER), 4 = plus the upload
# worker (native patch 0103, BOTS_GFX_UPLOAD_WORKER). Each includes the ones before it. Auto (default, user 27 Nov)
# picks by the PC's logical processors: the game itself keeps several busy too.
RENDER_THREADS = ["Auto", "1 (original)", "2", "3", "4"]
# Audio buffer: how many of the game's audio frames (256 samples, 5.3 ms) the runtime queues ahead of the sound
# device (audio_maxqframes, 4-64; the runtime's default 8). More rides out CPU hitches that otherwise run the queue
# dry (crackling, gaps: "SDLCallback: no frames queued" in the log), at the cost of a little delay. (From Bourne.)
AUDIO_BUFFER = ["Normal", "Large", "Largest"]
AUDIO_FRAMES = {"Normal": 8, "Large": 16, "Largest": 32}
# From the 007 launcher (user, 11 Dec): the speaker setup (src/audio_options.cpp: Auto as Windows' speaker setup,
# else the SDK's stereo fold, tools/sdk-patches/0042; Headphones with the rear channels quieter), dialogue boost and
# mute in the background.
SPEAKERS = ["Auto", "Stereo", "Headphones"]
SPEAKERS_CVAR = {"Auto": "auto", "Stereo": "stereo", "Headphones": "headphones"}


def auto_render_threads():
    n = os.cpu_count() or 4
    return 4 if n >= 12 else 3 if n >= 8 else 2 if n >= 4 else 1


def render_thread_count(value):
    if value == "Auto" or value not in RENDER_THREADS:
        return auto_render_threads()
    return 1 if value == RENDER_THREADS[1] else int(value)
DEFAULTS = {
    "display_mode": "Borderless",
    "monitor": "0",   # the SDK's monitor, as text (a choice's value): "0" the main screen, "2" the second...
    "gpu": "Auto",    # a card's name from vulkan_gpus(), or Auto
    "resolution": "1080p",
    # The original picture by default: render scales, AA and forced anisotropy aren't tested in this game yet.
    "render_scale": SCALES[0],
    "screen_ratio": "16:9",  # follows the saved output resolution (load_settings)
    "aa": "Off",
    "upscaling": UPSCALING[0],
    "texture_filtering": "Game's own",
    # Draw recording, texture and upload workers (native 0093, 0099, 0103), as many as the PC has room for.
    "render_threads": "Auto",
    "audio_buffer": "Normal",
    "speakers": "Auto",
    "dialogue_boost": False,
    "background_mute": True,
    # The native renderer's own brightness curve (wwof_app.h --brightness), on top of the game's slider: 100 = as
    # the game draws it.
    "brightness": 100,
    "fps": FPS[1],
    "vsync": "off",
    "fps_counter": "Off",
    "hide_achievements": "off",
    "skip_intro": "off",  # src/skip_intro.cpp: the four logo videos at start-up (11 Dec)
    "fov": "1.0",         # src/fov.cpp: field of view multiplier, a FOV_SCALES value
    "aim_zoom": "1.0",    # src/fov.cpp: aiming zoom kept, an AIM_ZOOMS value
    "full_res_lighting": False,  # src/frame_rate.cpp: 3D image and lighting at 1280x720, not 1120x640 (11 Dec)
    "motion_blur": True,  # src/skip_intro.cpp: off keeps the level setup from switching the blur effect on (12 Dec)
    "language": "English",
    "deadzone": 0,
    "vibration": True,
    "input_device": "Auto",
    # Keyboard and mouse: mouse look speed in % (mnk_sensitivity 1.0 = 100: mouse_look_scale 0.03 degrees a count).
    "mouse_sensitivity": 100,
    # Keyboard and mouse: how fast the mouse bends a curved bullet, in % (src/mouse_look.cpp mouse_curve_range: 400
    # counts for the full bend at 100; user 12 Dec).
    "curve_sensitivity": 100,
    "mouse_invert": False,
    "close_on_play": True,
    # Renderer status lines every 10 s instead of every minute (BOTS_GFX_STATS_FRAMES, native 0122).
    "detailed_logs": False,
    # The launcher's own language (launcher_text.py): the game's, or English as a backup when the game isn't in
    # English (launcher_language()). Older settings' "same" or another code fall back to the game's.
    "launcher_language": "",
}


# --------------------------------------------------------------------------
# Settings and the install
# --------------------------------------------------------------------------

def version_key(tag):
    """'v0.1.0-1' -> (0, 1, 0, 1): numbers to compare; anything else in the tag counts as 0."""
    tag = tag.strip().lstrip("vV")
    main, _, build = tag.partition("-")
    nums = []
    for part in main.split("."):
        digits = "".join(c for c in part if c.isdigit())
        nums.append(int(digits) if digits else 0)
    nums += [0] * (3 - len(nums))
    digits = "".join(c for c in build if c.isdigit())
    return tuple(nums[:3]) + (int(digits) if digits else 0,)


def latest_release(timeout=5):
    """(tag, page URL, WantedWeaponsOfFate.exe download URL or None) of the newest GitHub release, or None."""
    req = urllib.request.Request(RELEASES_API, headers={"Accept": "application/vnd.github+json",
                                                        "User-Agent": f"WantedWeaponsOfFatePC-launcher/{VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        exe = next((a.get("browser_download_url") for a in data.get("assets", [])
                    if a.get("name", "").lower() == UPDATE_ASSET.lower()), None)
        return data["tag_name"], data.get("html_url") or RELEASES_URL, exe
    except Exception:  # offline, rate-limited, no release yet: no update notice, nothing else
        return None


def download_file(url, dest, progress, timeout=30):
    """Downloads url to dest (via a .part file), calling progress(fraction or None)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": f"WantedWeaponsOfFatePC-launcher/{VERSION}"})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(part, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            progress(done / total if total else None)
    part.replace(dest)


def load_settings():
    s = dict(DEFAULTS)
    try:
        saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        s.update(saved)
        if "input_device" not in saved:  # a settings file from before 6 Dec: carry its button prompts over
            s["input_device"] = OLD_BUTTON_PROMPTS.get(saved.get("button_prompts"), "Auto")
        if "display_mode" not in saved:  # before 7 Dec 18:01: a Fullscreen switch (+ Fullscreen mode for a while)
            s["display_mode"] = ("Windowed" if saved.get("fullscreen") is False else
                                 "Fullscreen" if saved.get("fullscreen_mode") == "Exclusive" else "Borderless")
    except (OSError, ValueError, AttributeError):
        pass
    for key in ("skip_intro", "hide_achievements"):  # switches until 12 Dec: true / false
        if isinstance(s.get(key), bool):
            s[key] = "on" if s[key] else "off"
    for old in ("button_prompts", "fullscreen", "fullscreen_mode"):
        s.pop(old, None)
    for key, values in (("resolution", RESOLUTIONS + ULTRAWIDE), ("aa", AA), ("upscaling", UPSCALING),
                        ("texture_filtering", TEXTURE_FILTERING), ("fps", FPS), ("fps_counter", FPS_COUNTER),
                        ("render_threads", RENDER_THREADS),
                        ("audio_buffer", AUDIO_BUFFER), ("speakers", SPEAKERS), ("input_device", INPUT_DEVICES),
                        ("display_mode", DISPLAY_MODES), ("fov", FOV_SCALES), ("vsync", VSYNC), ("skip_intro", OFF_ON), ("hide_achievements", OFF_ON),
                        ("aim_zoom", AIM_ZOOMS)):
        if s.get(key) not in values:
            s[key] = DEFAULTS[key]
    if not isinstance(s.get("gpu"), str):
        s["gpu"] = "Auto"
    s["render_scale"] = matching_scale(s["resolution"], s.get("render_scale") or SCALES[0])
    s["screen_ratio"] = RATIOS[1] if is_ultrawide(s["resolution"]) else RATIOS[0]  # follows the saved output
    for key, lo, hi in (("brightness", 50, 200), ("deadzone", 0, 40), ("mouse_sensitivity", 10, 300),
                        ("curve_sensitivity", 25, 300),
                        ("monitor", 0, 16)):
        try:
            s[key] = min(hi, max(lo, int(s[key])))
        except (TypeError, ValueError):
            s[key] = DEFAULTS[key]
    s["monitor"] = str(s["monitor"])  # a choice: compared as text
    return s


def save_settings(s):
    LAUNCHER_HOME.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(s, indent=2), encoding="utf-8")


def load_install():
    try:
        info = json.loads(install_info_path().read_text(encoding="utf-8"))
        if Path(info["exe"]).is_file() and (Path(info["game"]) / "default.xex").is_file():
            return info
    except (OSError, ValueError, KeyError):
        pass
    return None


def save_install(exe, game, root=None, edition_id=None):
    """Remembers the install, its disc ("edition", editions/) and that this launcher's version built it ("version")."""
    LAUNCHER_HOME.mkdir(parents=True, exist_ok=True)
    # "version" is the game version built (GAME_VERSION, wwof.exe's marker), not the launcher's: a launcher-only
    # release (0.1.2: launcher 0.1.2, game 0.1.1) recorded 0.1.2, and every start then said wwof.exe wasn't the game
    # this install built (user, 11 Dec).
    info = {"exe": str(exe), "game": str(game), "root": str(root or Path(exe).parent), "version": GAME_VERSION}
    if edition_id:
        info["edition"] = edition_id
    install_info_path().write_text(json.dumps(info, indent=2), encoding="utf-8")
    return info


def built_version(info):
    return (info or {}).get("version") or "0.0.0"


def installer_start_language(s, info):
    """The installer's language when it opens: a reinstall in the launcher's, a first install in Windows' language,
    each only if the installer offers it (the supported discs' languages), else English."""
    codes = editions.installer_codes(supported_editions())
    edition = install_edition(info) if info else None
    if edition and len(edition.languages) == 1:
        return edition.codes[0]  # a one-language disc: always its language, whatever the launcher shows (user, 4 Dec)
    for code in ((launcher_language(s, info),) if info else ()) + (launcher_text.system_language(),):
        if code in codes and code in launcher_text.LANGUAGE_CODES:
            return code
    return "en"


def install_edition(info):
    """The installed game's disc (editions.Edition): saved by the installer, else read from its default.xex. None
    for a game folder that isn't a supported disc (an install from before the disc check)."""
    eds = supported_editions()
    if info and info.get("edition"):
        found = next((e for e in eds if e.id == info["edition"]), None)
        if found:
            return found
    try:
        xex = (Path(info["game"]) / "default.xex").read_bytes() if info else None
    except (OSError, KeyError):
        xex = None
    return editions.identify(eds, xex).edition if xex else None


def game_languages(info):
    """The installed game's languages (English for an install of an unknown disc)."""
    e = install_edition(info)
    return e.languages if e else ["English"]


def game_language(s, info):
    """The game's language: the one chosen at install when the disc has several, else the disc's only one."""
    langs = game_languages(info)
    return s.get("language") if s.get("language") in langs else langs[0]


def launcher_choices(s, info):
    """The launcher's languages in its header: the game's language, with English as a backup when the game isn't in
    English. A game in English: English alone (no buttons)."""
    code = editions.language_code(game_language(s, info))
    return [c for c in (code, "en") if c in launcher_text.LANGUAGE_CODES] if code != "en" else ["en"]


def launcher_language(s, info):
    """The launcher's language: the one picked in the header if the game's languages allow it, else the game's."""
    choices = launcher_choices(s, info)
    pick = s.get("launcher_language")
    return pick if pick in choices else choices[0]


# --------------------------------------------------------------------------
# The game's user data: saves, achievements, logs
# --------------------------------------------------------------------------

def documents_dir():
    """Where ReXGlue keeps a game's user data folder: Windows' Documents (FOLDERID_Documents), Linux's
    XDG_DATA_HOME / ~/.local/share (rex::filesystem::GetUserFolder). None if it can't be found."""
    if not IS_WINDOWS:
        return data_home()
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD), ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]

    docs = GUID(0xFDD39AD0, 0x238F, 0x46AF, (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7))
    out = ctypes.c_wchar_p()
    try:
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(docs), 0, None, ctypes.byref(out)) != 0:
            return None
        return Path(out.value)
    except (OSError, AttributeError):
        return None
    finally:
        if out:
            ctypes.windll.ole32.CoTaskMemFree(out)


def logs_dir(info) -> Path:
    return Path(info.get("root") or Path(info["exe"]).parent)


def user_data_dir(info) -> Path:
    """Where the game keeps its saves and achievements: a user_data_root set in wwof.toml, else the
    runtime's default, Documents\\wwof (Linux: ~/.local/share/wwof)."""
    exe = Path(info["exe"])
    try:
        m = re.search(r'^\s*user_data_root\s*=\s*["\']([^"\']+)["\']', (exe.parent / "wwof.toml").read_text(
            encoding="utf-8", errors="replace"), re.M)
        if m:
            return Path(m.group(1))
    except OSError:
        pass
    docs = documents_dir() or Path.home() / "Documents"
    return docs / "wwof"


def install_summary(s, info) -> str:
    """The Game setup tab's line under the install's folder: which disc it was installed from and the game's language
    (user, 4 Dec: helps with bug reports now that there are several discs). Empty for an unknown disc."""
    edition = install_edition(info)
    if not edition:
        return ""
    return "\n" + tr("Disc: {edition} (media ID {id})", edition=tr(edition.name), id=edition.media_id) + "\n" + \
        tr("Game language: {language}", language=tr(game_language(s, info)))


# Folders in the user data that aren't saves: a backup leaves them out and a restore leaves them alone.
NOT_SAVES = ("cache", "backups")


def backup_saves(info, suffix="") -> Path:
    """Zips the game's user data, leaving out caches and older backups, to <user data>\\backups."""
    root = user_data_dir(info)
    if not root.is_dir():
        raise OSError(f"{root} doesn't exist yet: start the game once first")
    out = root / "backups" / time.strftime(f"saves-%Y%m%d-%H%M%S{suffix}.zip")
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path in root.rglob("*"):
            rel = path.relative_to(root)
            if rel.parts and rel.parts[0] in NOT_SAVES:
                continue
            if path.is_file():
                z.write(path, rel)
    return out


def saves_backup_entries(path: Path):
    """A backup's files, checked before anything is replaced: relative paths only, none under cache/ or backups/.
    Raises ValueError for a zip that isn't a saves backup."""
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
    if not names:
        raise ValueError("empty")
    for n in names:
        parts = Path(n.replace("\\", "/")).parts
        if n.startswith(("/", "\\")) or ":" in n or ".." in parts or (parts and parts[0] in NOT_SAVES):
            raise ValueError(n)
    return names


def restore_saves(info, backup: Path) -> Path:
    """Puts a backup made by backup_saves back: the current saves are backed up first (..._before-restore.zip, the
    returned path), then everything in the user data but cache/ and backups/ is replaced by the backup's files."""
    root = user_data_dir(info)
    saves_backup_entries(backup)
    before = backup_saves(info, "_before-restore") if root.is_dir() else None
    for child in list(root.iterdir()) if root.is_dir() else []:
        if child.name in NOT_SAVES:
            continue
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    with zipfile.ZipFile(backup) as z:
        z.extractall(root)
    return before


def game_running(info) -> bool:
    """wwof.exe of any install is running (a restore under a running game would be overwritten by it)."""
    names = ("wwof.exe",) if IS_WINDOWS else ("wwof",)
    try:
        if IS_WINDOWS:
            out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, errors="replace",
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=10).stdout.lower()
            return any(f'"{n}"' in out for n in names)
        out = subprocess.run(["ps", "-eo", "comm="], capture_output=True, text=True, timeout=10).stdout.split()
        return any(n in out for n in names)
    except (OSError, subprocess.SubprocessError):
        return False


def save_display_name(header: Path):
    """A save's name: XCONTENT_DATA's display name (UTF-16BE, at offset 8) in the runtime's <name>.header."""
    try:
        data = header.read_bytes()[8:8 + 256]
        name = data.decode("utf-16-be", errors="ignore").split("\0", 1)[0].strip()
        return name or None
    except OSError:
        return None


def list_saves(root: Path):
    """The game's saved games: <user data>\\<profile>\\<title id>\\00000001\\<file name>\\, newest first."""
    saves = []
    if not root.is_dir():
        return saves
    for folder in root.glob("*/*/00000001/*"):
        if not folder.is_dir():
            continue
        files = [f for f in folder.rglob("*") if f.is_file()]
        modified = max([f.stat().st_mtime for f in files] or [folder.stat().st_mtime])
        header = folder.parent.parent / "Headers" / "00000001" / (folder.name + ".header")
        saves.append({"path": folder, "name": save_display_name(header) or folder.name, "modified": modified,
                      "size": sum(f.stat().st_size for f in files)})
    return sorted(saves, key=lambda s: s["modified"], reverse=True)


def load_achievements(info, language=1):
    """The game's achievements (src/achievement_list.cpp writes the list on every start, xex_achievements.py on
    the launcher's first opening) with their unlock times, or None before either."""
    folder = user_data_dir(info) / "achievements"
    lists = sorted(folder.glob("*-list.json")) if folder.is_dir() else []
    if not lists:
        return None
    data = json.loads(lists[0].read_text(encoding="utf-8"))
    unlocked = {}
    try:
        text = (folder / f"{data.get('title_id', '')}.toml").read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r"\[unlocked\.(\d+)\]\s*filetime\s*=\s*(\d+)", text):
            unlocked[int(m.group(1))] = int(m.group(2))
    except OSError:
        pass
    for a in data.get("achievements", []):
        ft = unlocked.get(int(a["id"]))
        a["unlocked"] = None if ft is None else time.localtime(max(0, (ft - 116444736000000000) // 10_000_000))
        a["icon_path"] = folder / a["icon"] if a.get("icon") else None
        for key, plural in (("name", "names"), ("description", "descriptions"),
                            ("locked_description", "locked_descriptions")):
            texts = a.get(plural) or {}
            a[key] = texts.get(str(language)) or texts.get("1") or a.get(key, "")
    return data["achievements"]


def rotate_game_log(log: Path):
    """Start each game session with a fresh log: the runtime appends to its log file, so it grew with every session.
    The last session's is kept as game.previous.log. (From Bourne 0.3.8.)"""
    try:
        if log.is_file():
            os.replace(log, log.with_name(log.stem + ".previous.log"))
    except OSError:
        pass  # in use or read-only: the game appends to it as before


def save_crash_report(info) -> Path:
    """Zip the game logs (this session's and the last), the newest crash files, the game's settings file (wwof.toml)
    and the launcher settings onto the desktop."""
    root = logs_dir(info)
    exe_logs = Path(info["exe"]).parent / "logs"
    logs = [root / f"game{suffix}" for suffix in (".log", ".previous.log")]
    files = [p for p in logs + game_tomls(info) + [root / "install.log", SETTINGS_PATH, install_info_path()]
             if p.is_file()]
    crash = sorted(exe_logs.glob("crash-*.*"), key=lambda p: p.stat().st_mtime, reverse=True) if exe_logs.is_dir() else []
    if crash:
        stem = crash[0].stem  # crash-<pid>: the newest crash's .txt and .dmp
        files += [p for p in crash if p.stem == stem]
    desktop = desktop_dir()
    if not desktop.is_dir():
        desktop = Path.home()
    out = desktop / f"WantedWeaponsOfFate-report-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.name)
    return out


# --------------------------------------------------------------------------
# Starting the game
# --------------------------------------------------------------------------

def window_size(s, screen):
    """Window size for windowed mode: the output size, shrunk (keeping its shape) to fit 85% of the screen."""
    w, h = RES_SIZE.get(s["resolution"], (1280, 720))
    if screen:
        sw, sh = int(screen[0] * 0.85), int(screen[1] * 0.85)
        k = min(1.0, sw / w, sh / h)
        if k < 1.0:
            w, h = int(w * k) // 2 * 2, int(h * k) // 2 * 2
    return w, h


def game_args(s, screen=None):
    """The command-line flags the launcher passes: the renderer only. Every other setting the launcher owns goes into
    wwof.toml instead (game_cvars, sync_game_toml): the command line outranks the toml in the runtime, so a hand edit
    of the toml would look ignored (from 007 0.2.5 / Bourne 0.3.8)."""
    return ["--gpu_plugin", "native"]


def game_cvars(s, screen=None) -> dict:
    """The runtime settings (cvars) the launcher owns, with explicit values, defaults included, so a setting turned
    back to its default here also replaces an older value in the toml. Each is a setting this build has: the SDK's
    (display, input, audio), the app's (wwof_app.h: FPS counter, pop-ups, brightness) or the game hooks'
    (src/frame_rate.cpp: frame_rate)."""
    c = {}
    # Always explicit: the runtime's own default is fullscreen. --resolution (a preset) also sizes the window, so
    # it's used full screen only; windowed, the game's output size and the window size are set separately.
    full = s.get("display_mode") != "Windowed"
    # Ultrawide (src/ultrawide.cpp): the picture's shape; 0 keeps the game's 16:9. The video mode is the output's
    # size, so the presenter fits the wider picture to the screen without bars.
    ultrawide = is_ultrawide(s["resolution"])
    c["aspect_ratio"] = RES_SIZE[s["resolution"]][0] / RES_SIZE[s["resolution"]][1] if ultrawide else 0.0
    c["fullscreen"] = full
    c["resolution"] = RES_FLAG[s["resolution"]] if full and not ultrawide and s["resolution"] in RES_FLAG else ""
    if ultrawide or (not full and s["resolution"] in RES_FLAG):
        c["video_mode_width"], c["video_mode_height"] = RES_SIZE[s["resolution"]]
    else:
        c["video_mode_width"], c["video_mode_height"] = 1280, 720  # the runtime's defaults
    c["window_width"], c["window_height"] = (0, 0) if full else window_size(s, screen)
    c["fullscreen_exclusive"] = s.get("display_mode") == "Fullscreen"
    c["monitor"] = int(s.get("monitor", 0))
    c["vulkan_device"] = gpu_index(s.get("gpu"))
    # Frame rate (src/frame_rate.cpp) and the runtime's V-sync (the presenter waiting for the screen's refresh).
    c["frame_rate"] = FPS_RATE.get(s.get("fps"), 60)
    c["vsync_interval"] = -1  # by hand only: an older launcher's value would otherwise outrank frame_rate
    c["vsync"] = s.get("vsync") == "on"
    counter = s.get("fps_counter", "Off")
    c["show_fps"] = counter != "Off"
    c["show_fps_detail"] = counter.startswith("Detailed")
    c["achievement_popups"] = s.get("hide_achievements") not in ("on", True)
    c["skip_intro"] = s.get("skip_intro") in ("on", True)
    c["speakers"] = SPEAKERS_CVAR.get(s.get("speakers"), "auto")
    c["dialogue_boost"] = bool(s.get("dialogue_boost"))
    c["background_mute"] = bool(s.get("background_mute", True))
    c["fov_scale"] = float(s.get("fov", "1.0"))
    c["aim_zoom"] = float(s.get("aim_zoom", "1.0"))
    c["full_res_lighting"] = bool(s.get("full_res_lighting"))
    c["motion_blur"] = bool(s.get("motion_blur", True))
    c["brightness"] = int(s.get("brightness", 100)) / 100  # the native renderer's last pass
    # FSR / CAS need FidelityFX, which only the Windows SDK has (tools/build_sdk.sh leaves it out on Linux).
    c["present_effect"] = UPSCALING_EFFECT.get(s.get("upscaling"), "bilinear") if IS_WINDOWS else "bilinear"
    c["user_language"] = LANGUAGES.get(game_language(s, load_install()), 1)  # the disc's / the one chosen at install
    c["audio_maxqframes"] = AUDIO_FRAMES.get(s.get("audio_buffer"), 8)
    # Controls: an extra dead zone on both sticks (the SDK's, as a fraction; 0 leaves the game's own) and rumble.
    deadzone = int(s.get("deadzone", 0)) / 100
    c["left_stick_deadzone_percentage"] = deadzone
    c["right_stick_deadzone_percentage"] = deadzone
    c["vibration"] = bool(s.get("vibration", True))
    device = s.get("input_device", "Auto")
    kbm = device == "Keyboard and mouse"
    c["pad_prompts"] = INPUT_PROMPTS.get(device, "auto")
    c["mnk_mode"] = kbm
    c["mnk_mouse"] = kbm
    c["mnk_sensitivity"] = int(s.get("mouse_sensitivity", 100)) / 100 if kbm else 1.0
    c["mouse_invert"] = bool(s.get("mouse_invert")) and kbm
    c["mouse_curve_range"] = round(400.0 * 100 / max(25, int(s.get("curve_sensitivity", 100)))) if kbm else 400
    return c


def toml_literal(value) -> str:
    """A value as the runtime's toml writes it: true/false, whole numbers, decimals with a point, quoted strings."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        text = f"{value:.6g}"
        return text if any(ch in text for ch in ".en") else text + ".0"
    return json.dumps(str(value))


_TOML_LINE = re.compile(r'^\s*([A-Za-z0-9_]+)\s*=\s*(.*?)\s*$')


def _toml_value(text: str):
    """The value of a top-level `name = value` line (what the runtime's settings save writes), or None."""
    text = text.strip()
    if text.startswith('"'):
        try:
            return json.JSONDecoder().raw_decode(text)[0]
        except ValueError:
            return None
    if text.startswith("'"):
        end = text.find("'", 1)
        return text[1:end] if end > 0 else None
    text = text.split("#", 1)[0].strip()
    if text in ("true", "false"):
        return text == "true"
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return None


# A TOML basic string's escapes, matched in order: group 1 is a backslash starting none of them (\T in D:\The_...).
_TOML_ESCAPE = re.compile(r'\\(?:[btnfr"\\]|u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8})|(\\)')


def repair_toml_line(line: str):
    """A `name = "..."` line with invalid escapes, rewritten with the string escaped, or None if the line is fine.
    Up to 0.2.5 the game's debug menu saved Windows paths unescaped (log_file = "D:\\Games\\...", SDK patch 0036
    fixes that), so the whole wwof.toml failed to parse and the game ignored every setting in it (found
    in the Bourne port: its GitHub issue 24)."""
    line_match = _TOML_LINE.match(line)
    if not line_match or line.lstrip().startswith("#"):
        return None
    text = line_match.group(2)
    if len(text) < 2 or not text.startswith('"') or text.startswith('"""'):
        return None
    end = text.rfind('"')
    if end <= 0 or not any(m.group(1) for m in _TOML_ESCAPE.finditer(text[1:end])):
        return None
    return f"{line_match.group(1)} = {toml_literal(text[1:end])}" + (" " + text[end + 1:].strip() if text[end + 1:].strip() else "")


# The release wwof.exe was built as: src/version_log.cpp keeps "WWOF_EXE_VERSION=<release>" in the exe.
# Used to warn when wwof.exe isn't the build this install made (from Bourne 0.3.10, GitHub issue 24 there: an old
# tbc.exe copied from another install into the folder the new launcher started).
EXE_VERSION_MARKER = b"WWOF_EXE_VERSION="
FIRST_MARKED_VERSION = "0.1.0"


def exe_version(exe: Path):
    """The release in wwof.exe's version marker, or None (no marker: built before 0.1.0, or unreadable)."""
    try:
        with open(exe, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            at = m.find(EXE_VERSION_MARKER)
            if at < 0:
                return None
            start = at + len(EXE_VERSION_MARKER)
            end = m.find(b"\0", start, start + 32)
            text = m[start:end if end > 0 else start + 32].decode("ascii", "replace")
            return text if text and all(c.isalnum() or c in ".-" for c in text) else None
    except (OSError, ValueError):
        return None


def exe_mismatch(info):
    """(found, expected) when wwof.exe isn't the build this install recorded: its marker names another release, or it
    has none though the install was built with a launcher whose builds have one. None when it matches or can't be
    told."""
    expected = built_version(info)
    exe = Path((info or {}).get("exe", ""))
    if not exe.is_file():
        return None
    found = exe_version(exe)
    # An install recorded by a launcher-only release (the launcher's version, newer than the game it built): the game
    # it built is GAME_VERSION.
    if version_key(expected) > version_key(GAME_VERSION):
        expected = GAME_VERSION
    if found is None:  # no marker: only a mismatch if this install's build should have one
        return (None, expected) if version_key(expected) >= version_key(FIRST_MARKED_VERSION) else None
    return None if version_key(found)[:3] == version_key(expected)[:3] else (found, expected)


# Which runtime settings (wwof.toml) each launcher setting sets: a launcher setting touched since the last Play
# (TOUCHED) has its runtime settings written at Play, even if it was set back to the same value (clicking a setting is
# the way to make the game use it again after the debug menu changed it), and a runtime setting kept from the toml is
# shown under the launcher setting it belongs to. (From Bourne 0.3.10.)
_DISPLAY_CVARS = ("fullscreen", "resolution", "video_mode_width", "video_mode_height", "window_width", "window_height",
                  "fullscreen_exclusive", "aspect_ratio")
LAUNCHER_CVARS = {
    "monitor": ("monitor",),
    "gpu": ("vulkan_device",),
    "display_mode": _DISPLAY_CVARS,
    "resolution": _DISPLAY_CVARS,
    "screen_ratio": _DISPLAY_CVARS,
    "fps": ("frame_rate", "vsync_interval"),
    "vsync": ("vsync",),
    "fps_counter": ("show_fps", "show_fps_detail"),
    "hide_achievements": ("achievement_popups",),
    "skip_intro": ("skip_intro",),
    "fov": ("fov_scale",),
    "aim_zoom": ("aim_zoom",),
    "full_res_lighting": ("full_res_lighting",),
    "motion_blur": ("motion_blur",),
    "brightness": ("brightness",),
    "upscaling": ("present_effect",),
    "language": ("user_language",),
    "audio_buffer": ("audio_maxqframes",),
    "speakers": ("speakers",),
    "dialogue_boost": ("dialogue_boost",),
    "background_mute": ("background_mute",),
    "deadzone": ("left_stick_deadzone_percentage", "right_stick_deadzone_percentage"),
    "vibration": ("vibration",),
    "input_device": ("pad_prompts", "mnk_mode", "mnk_mouse", "mnk_sensitivity", "mouse_invert", "mouse_curve_range"),
    "mouse_sensitivity": ("mnk_sensitivity",),
    "mouse_invert": ("mouse_invert",),
    "curve_sensitivity": ("mouse_curve_range",),
}
# Launcher settings touched since the last Play (module level: kept when the window is drawn again in another
# language), and whether "Use the launcher's settings" asked for all of them to be written at the next Play.
TOUCHED = set()
FORCE_ALL = {"on": False}


def touched_cvars(keys) -> set:
    return {name for key in keys for name in LAUNCHER_CVARS.get(key, ())}


# Runtime settings set together by one launcher setting: a change to any of them counts as a change to all (so
# switching the FPS counter from Detailed to FPS also writes show_fps, which a debug-menu save may have left out).
CVAR_GROUPS = [
    ("show_fps", "show_fps_detail"),
    ("left_stick_deadzone_percentage", "right_stick_deadzone_percentage"),
    _DISPLAY_CVARS,
]


def sync_game_toml(path: Path, wanted: dict, state: dict, force=(), write=True):
    """Put the launcher's settings into the game's toml (wwof.toml beside wwof.exe), which the runtime reads at start and its debug menu saves to. The most recent change wins:
    - a setting changed in the toml since the last sync (by hand, or from the debug menu) is kept, and stays kept at
      later syncs, until the launcher's own setting for it is changed;
    - a setting changed in the launcher since the last sync is written, with the others in its CVAR_GROUPS group,
      and so are the settings in `force` (touched in the launcher, or all with "Use the launcher's settings");
    - a setting missing from the file is written if the launcher's setting changed since the last sync, or the
      file is new; otherwise it was removed from the file since the last sync, and stays out (the debug menu's
      save leaves out settings at their defaults, so a setting changed back to its default there is missing:
      re-adding it would undo that change).
    Everything else in the file is kept as it is. (From Bourne 0.3.8 and 0.3.10.)

    `state` (settings key "toml_written", one entry per toml) is the last sync's {"launcher": what the launcher
    wanted, "file": what the file then held}, as toml literals (a setting left out of the file has no "file" entry).
    Returns (new state, kept, defaulted): `kept` names the settings whose value in the toml isn't the launcher's,
    `defaulted` the ones left out of it (the game's default; mostly settings at their default anyway, as the debug
    menu leaves out every one: the launcher shows only how many). With write=False the file isn't changed (what Play
    would do, for the settings tabs' notes)."""
    last_launcher, last_file = (state or {}).get("launcher", {}), (state or {}).get("file", {})
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        existed = True
    except FileNotFoundError:
        lines, existed = [], False
    table = next((i for i, line in enumerate(lines) if line.lstrip().startswith("[")), len(lines))
    for i in range(len(lines)):  # tables too: one bad line anywhere fails the whole file
        fixed = repair_toml_line(lines[i])
        if fixed is not None:
            lines[i] = fixed
    found = {}
    for i in range(table):
        m = _TOML_LINE.match(lines[i])
        if m and not lines[i].lstrip().startswith("#"):
            found[m.group(1)] = (i, _toml_value(m.group(2)))
    new_launcher, new_file, kept, added, defaulted = {}, {}, [], [], []
    changed = {name for name, value in wanted.items()
               if name not in last_launcher or toml_literal(value) != last_launcher[name]} | set(force)
    for group in CVAR_GROUPS:
        if changed & set(group):
            changed |= set(group)
    for name, value in wanted.items():
        want = toml_literal(value)
        new_launcher[name] = want
        launcher_changed = name in changed
        if name not in found and existed and not launcher_changed:
            defaulted.append(name)  # removed from the toml since the last sync (at its default in the debug menu)
            continue
        if name not in found or found[name][1] is None:
            if name in found:
                lines[found[name][0]] = f"{name} = {want}"
            else:
                added.append(f"{name} = {want}")
            new_file[name] = want
            continue
        index, current = found[name]
        have = toml_literal(current)
        if launcher_changed or have == want:
            if have != want:
                lines[index] = f"{name} = {want}"
            new_file[name] = want
        else:
            new_file[name] = have  # changed in the toml (now or before), not in the launcher since: keep it
            kept.append(name)
    if added:
        head = lines[:table]
        if not head:
            head = ["# Runtime settings. The launcher writes its own settings here; a setting changed here (or from",
                    "# the game's debug menu) is kept until it's changed again in the launcher."]
        lines = head + added + lines[table:]
    if write:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"launcher": new_launcher, "file": new_file}, kept, defaulted


def game_tomls(info):
    """The runtime settings file the launcher writes: wwof.toml beside wwof.exe."""
    return [Path(info["exe"]).parent / "wwof.toml"]


def game_env(s):
    """The native renderer's settings, read from the environment: render resolution, FXAA, texture filtering.
    (wwof.exe sets BOTS_GFX_NESTED_DRAWS itself, src/wwof_app.h; it's here too.)"""
    env = {"BOTS_GFX_NESTED_DRAWS": "1"}
    # A hair over the exact scale, so 1600 / 720 gives 1600 lines rather than 1599.
    k = scale_factor(s.get("render_scale"))
    env["BOTS_GFX_RENDER_SCALE"] = f"{k:g}" if k in (1, 1.5, 2, 3) else f"{k + 1e-6:.6f}"
    if s.get("aa") in FXAA_MODE:
        env["BOTS_GFX_FXAA"] = FXAA_MODE[s["aa"]]
    env["BOTS_GFX_SMAA"] = "1" if s.get("aa") == "SMAA" else "0"
    # The renderer's status lines (native-plugin/patches/0122): every 600 frames (10 s at 60 FPS) with Detailed logs,
    # else every 3600 (a minute). They were most of a long session's log.
    env["BOTS_GFX_STATS_FRAMES"] = "600" if s.get("detailed_logs") else "3600"
    aniso = ANISOTROPY.get(s.get("texture_filtering"), 0)
    if aniso:
        env["BOTS_GFX_FORCE_ANISO"] = str(aniso)
    threads = render_thread_count(s.get("render_threads"))
    env["BOTS_GFX_RECORD_THREAD"] = "1" if threads >= 2 else "0"
    env["BOTS_GFX_WORKER"] = "1" if threads >= 3 else "0"
    env["BOTS_GFX_UPLOAD_WORKER"] = "1" if threads >= 4 else "0"
    return env


def shader_cache_dir(info) -> Path:
    """The native renderer's pipeline cache (built at the first start from the game's files, native patch 0027)."""
    return user_data_dir(info) / "cache" / "native"


# --------------------------------------------------------------------------
# UI
# --------------------------------------------------------------------------

def link_button(parent, text, cmd):
    """A small brass button: the launcher's secondary actions (Open logs, ...)."""
    return tk.Button(parent, text=text, command=cmd, font=("Segoe UI", 9), fg=ON_ACCENT, bg=ACCENT,
                     activebackground=ACCENT_HOVER, activeforeground=ON_ACCENT, bd=0, padx=10, pady=3, cursor="hand2")


def text_link(parent, text, cmd, bg=PANEL, font=("Segoe UI", 9, "underline")):
    """A link in the text (007's, 6 Dec): light gold, underlined, the hand cursor."""
    label = tk.Label(parent, text=text, font=font, fg=ACCENT_HOVER, bg=bg, cursor="hand2")
    label.bind("<Button-1>", lambda _e: cmd())
    return label


class RoundedTab(tk.Canvas):
    """A tab in the row above the page (007's layout, user 6 Dec; a list on the left until then): its name on a shape
    with the top corners rounded and the bottom square, so the open tab joins the page under it. Drawn on a canvas
    (a tk.Button can't round its corners); redrawn when it's opened or closed. As wide as its name. Names in capitals,
    in Bahnschrift; the open one in gold."""

    RADIUS = 8

    def __init__(self, parent, text, command, font=(HEAD_FONT, 12), padx=14, pady=6):
        self.font = tkfont.Font(parent, font=font)
        text = text.upper()
        height = self.font.metrics("linespace") + 2 * pady
        width = self.font.measure(text) + 2 * padx
        super().__init__(parent, height=height, width=width, bg=BG, highlightthickness=0, bd=0, cursor="hand2")
        self.text, self.padx, self.command = text, padx, command
        self.on, self.hover = False, False
        self.bind("<Configure>", lambda _e: self.draw())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<Button-1>", lambda _e: self.command())

    def _set_hover(self, hover):
        self.hover = hover
        self.draw()

    def set_open(self, on):
        self.on = on
        self.draw()

    def draw(self):
        self.delete("all")
        w, h, r = self.winfo_width(), int(self["height"]), self.RADIUS
        if w <= 1:
            return
        # Every tab a shape: the open one in the card's colour, joined to it; the others a shade off the
        # background, stopping short of the card.
        fill = PANEL if self.on else (TAB_OFF_HOVER if self.hover else TAB_OFF)
        bottom = h if self.on else h - 4
        d = 2 * r
        self.create_oval(0, 0, d, d, fill=fill, outline=fill)
        self.create_oval(w - d - 1, 0, w - 1, d, fill=fill, outline=fill)
        self.create_rectangle(r, 0, w - r - 1, r, fill=fill, outline=fill)
        self.create_rectangle(0, r, w, bottom, fill=fill, outline=fill)
        if self.on:  # the logo's gold rule along the open tab's top
            self.create_rectangle(r, 0, w - r - 1, 1, fill=ACCENT, outline=ACCENT)
        colour = ACCENT if self.on else (FG if self.hover else DIM)
        self.create_text(w // 2, bottom // 2 + (0 if self.on else 2), text=self.text, anchor="center",
                         font=self.font, fill=colour)


def two_columns(box):
    """A settings page's grid: names and notes in the left two thirds, the controls in the right third, left-aligned
    so they line up (user, 27 Nov)."""
    box.columnconfigure(0, weight=2, uniform="settings")
    box.columnconfigure(1, weight=1, uniform="settings")


def wrapping(label):
    """Wrap the label's text at whatever width its grid cell gives it (the left column), so long lines go on to the
    next line instead of widening the column."""
    label.configure(anchor="w", justify="left", wraplength=470)
    label.bind("<Configure>", lambda e: label.configure(wraplength=max(120, e.width - 2)))
    return label


# The settings tabs in two columns of groups (007's layout, user 6 Dec; from a mockup after Rocket League's settings):
# each column a grid of name (right-aligned, capitals) and control; the descriptions in one line at the bottom of the
# page, for the setting the mouse is over or that has the keyboard (compact boxes, made by SettingsView._page).
LABEL_WIDTH = 150


def compact(box):
    return getattr(box, "compact", False)


def make_compact(box, hint):
    """box laid out as one column of a compact page: hint(name, text) shows a description at the bottom."""
    box.compact = True
    box.hint = hint
    box.columnconfigure(0, minsize=LABEL_WIDTH + 14, weight=0)
    box.columnconfigure(1, weight=1)
    return box


def bind_hint(widget, show):
    """show() when the mouse goes over widget or anything in it, or one of them gets the keyboard."""
    widget.bind("<Enter>", lambda _e: show(), add="+")
    widget.bind("<FocusIn>", lambda _e: show(), add="+")
    for child in widget.winfo_children():
        bind_hint(child, show)


def note(box, row, text):
    """A small grey explanation of a setting. Right after a setting (row - 1 is its row) it goes in the setting's own
    cell under its name, so the name and the note share one grid row and the control sits centred beside both (user,
    27 Nov); anywhere else it gets a row of its own in the left column.
    In a compact box (6 Dec) the explanation of the row above becomes that row's description in the page's bottom
    line; one with no row above (a page's opening remark) stays on the page, in light gold across the column."""
    if compact(box):
        targets = box.grid_slaves(row=row - 1) if row > 0 else []
        if targets:
            names = getattr(box, "setting_names", {})
            above = [r for r in names if r <= row - 1]
            name = names[max(above)] if above else ""  # a row of buttons takes the setting above's name
            for widget in targets:
                bind_hint(widget, lambda n=name, t=tr(text): box.hint(n, t))
            return
        label = wrapping(tk.Label(box, text=tr(text), font=("Segoe UI", 9, "bold"), fg=ACCENT_HOVER, bg=PANEL))
        label.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        return
    cell = getattr(box, "setting_cells", {}).get(row - 1)
    label = wrapping(tk.Label(cell or box, text=tr(text), font=("Segoe UI", 8), fg=DIM, bg=PANEL))
    if cell:
        label.pack(fill="x", pady=(1, 0))
    else:
        label.grid(row=row, column=0, sticky="ew", pady=(0, 4), padx=(0, 16))


def remark(box, row, text):
    """Text on the page itself, across a compact column (not a description in the bottom line): the default keys."""
    label = wrapping(tk.Label(box, text=tr(text), font=("Segoe UI", 9), fg=DIM, bg=PANEL))
    label.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(8, 0))
    return label


def setting_name(box, row, text, pady=2):
    """A setting's name in the left column, wrapped like the notes: in a cell of its own that its note joins.
    Compact: right-aligned against its control, in capitals."""
    if not hasattr(box, "setting_cells"):
        box.setting_cells = {}
        box.setting_names = {}
    cell = tk.Frame(box, bg=PANEL)
    box.setting_cells[row] = cell
    box.setting_names[row] = tr(text)
    if compact(box):
        cell.grid(row=row, column=0, sticky="e", pady=4, padx=(0, 14))
        label = tk.Label(cell, text=tr(text).upper(), font=("Segoe UI", 8, "bold"), fg=FG, bg=PANEL,
                         wraplength=LABEL_WIDTH, justify="right", anchor="e")
        label.pack(anchor="e")
        return label
    cell.grid(row=row, column=0, sticky="ew", pady=(5, 5), padx=(0, 16))
    label = wrapping(tk.Label(cell, text=tr(text), font=("Segoe UI", 10), fg=FG, bg=PANEL))
    label.pack(fill="x")
    return label


class SettingsView(tk.Frame):
    def __init__(self, master, info, on_reinstall, on_locate, on_language=None, settings=None, saved=None):
        super().__init__(master, bg=BG)
        self.info = info
        self.s = dict(settings) if settings else load_settings()
        self.on_language = on_language
        self.vars, self.combos, self.combo_values, self.combo_labels = {}, {}, {}, {}
        self.name_cells = {}  # each setting's name cell, for the "set in wwof.toml" notes under it
        self.override_labels = {}
        # The window has a fixed size, so each tab scrolls when its settings don't fit (user, 25 Nov). The wheel
        # scrolls the tab that's showing, wherever the pointer is in it.
        self.scrollers = {}
        self.bind_all("<MouseWheel>", self._wheel)

        # 007's layout (user, 6 Dec 20:22): the artwork at the top, with the launcher language, the update notice,
        # PLAY and the launcher's version in the space at the right.
        head = self.head = PosterHeader(self, "L")
        head.pack(fill="x")
        # The game's language decides the launcher's; when it isn't English, English is offered as a backup for the
        # launcher's text only (never the game's). A game in English shows no buttons (user, 4 Dec).
        choices = launcher_choices(self.s, info)
        self.s["language"] = game_language(self.s, info)
        self.vars["launcher_language"] = tk.StringVar(value=launcher_language(self.s, info))
        self.head_top = 30
        if len(choices) > 1:
            names = [launcher_text.NATIVE_NAMES.get(c, c).upper() if c == "ja" else c.upper() for c in choices]
            group = self._buttons(head, BG, names, lambda: choices.index(self.vars["launcher_language"].get()),
                                  lambda i: self._launcher_language(choices[i]), self.vars["launcher_language"],
                                  width=5)
            head.put(group, 36, 18)
            head.update_idletasks()
            head.text_right(36 + group.winfo_reqwidth() + 10, 18 + group.winfo_reqheight() // 2,
                            text=tr("Launcher language"), font=("Segoe UI", 9), fill=DIM, anchor="e")
            self.head_top = 18 + group.winfo_reqheight() + 12
        # PLAY in the space at the right (007's layout; in the footer until then), the update notice just above it
        # (its details on the Game setup tab), the launcher's version under it.
        self.update_item = head.text_right(36, self.head_top, text="", font=("Segoe UI", 8, "bold"),
                                           fill=ACCENT_HOVER)
        head.tag_bind(self.update_item, "<Button-1>", lambda _e: self.show_tab("Game setup"))
        head.tag_bind(self.update_item, "<Enter>", lambda _e: head.configure(cursor="hand2"))
        head.tag_bind(self.update_item, "<Leave>", lambda _e: head.configure(cursor=""))
        # Sized to the text (padx), not a fixed width: the translations are longer.
        play = tk.Button(head, text=tr("Play").upper(), command=self.play, font=(HEAD_FONT, 16), bg=ACCENT, padx=40,
                         fg=ON_ACCENT, activebackground=ACCENT_HOVER, activeforeground=ON_ACCENT, bd=0, pady=4,
                         cursor="hand2")
        head.put(play, 36, self.head_top + 18)
        head.update_idletasks()
        version_y = self.head_top + 26 + play.winfo_reqheight()
        self.version_item = head.text_right(36, version_y, text=tr("Launcher {version}", version=VERSION).upper(),
                                            font=("Segoe UI", 8), fill=DIM)
        # The newest save under the version, its date on a line of its own (user, 7 Dec 18:22; a line above the
        # bottom bar until then, which the settings now have).
        self.save_item = head.text_right(36, version_y + 20, text="", font=("Segoe UI", 9, "bold"), fill=FG)
        self.save_date_item = head.text_right(36, version_y + 37, text="", font=("Segoe UI", 8), fill=DIM)
        self.needs_rebuild = version_key(built_version(info)) < version_key(GAME_VERSION)
        if self.needs_rebuild:
            self._banner(tr("Your game was built with {built}; this launcher is {version}. Reinstall to rebuild the "
                            "game with this version's changes.", built=built_version(info), version=VERSION),
                         tr("Reinstall now"), on_reinstall)
        # wwof.exe isn't the build this install made, e.g. copied in from an older install (Bourne's GitHub issue 24).
        self.exe_mismatch = None if self.needs_rebuild else exe_mismatch(info)
        if self.exe_mismatch:
            found, expected = self.exe_mismatch
            self._banner(tr("wwof.exe isn't the game this install built: it's {found}, the install is {expected}. It "
                            "may have been copied from another install. Reinstall to rebuild it.",
                            found=found or tr("an older build"), expected=expected),
                         tr("Reinstall now"), on_reinstall)
        self._update_shown = False
        self.check_updates(manual=False)
        self.check_achievements()

        body = tk.Frame(self, bg=BG)
        # The tabs in a row above the page (007's layout, user 6 Dec; a list on the left until then).
        nav = tk.Frame(body, bg=BG)
        nav.pack(side="top", fill="x")
        self.pages_frame = tk.Frame(body, bg=PANEL)
        self.pages_frame.pack(side="top", fill="both", expand=True)
        self.pages, self.tab_buttons = {}, {}
        # All in one row at the window's width (904 px inside the margins): the longer translations get less space
        # around the names, then a smaller size.
        room = 900
        for size, padx in ((12, 14), (12, 9), (11, 7), (10, 6)):
            font = tkfont.Font(self, font=(HEAD_FONT, size))
            if sum(font.measure(tr(n).upper()) + 2 * padx + 2 for n in TABS) <= room:
                break
        for name in TABS:
            b = RoundedTab(nav, tr(name), lambda n=name: self.show_tab(n), font=(HEAD_FONT, size), padx=padx)
            b.pack(side="left", anchor="s", padx=(0, 2))
            self.tab_buttons[name] = b

        # The tabs in two columns of groups (007's layout, user 6 Dec): each page's box is its left column, box.right
        # its right one; a note describes the row above it in the page's bottom line (compact boxes, note()).
        box = self._page("Game setup")  # "Game files" until 12 Dec (user renamed it)
        right = box.right
        self._subheading(box, 0, "Install")
        setting_name(box, 1, "Install location")
        tk.Label(box, text=str(info['game']) + install_summary(self.s, info), font=("Segoe UI", 9), fg=DIM, bg=PANEL,
                 wraplength=230, justify="left", anchor="w").grid(row=1, column=1, sticky="ew", pady=4)
        # Short names, as 007's (user, 7 Dec: "Reinstall from a disc image..." and "Use a different install..." were
        # too long for the column).
        self._button_stack(box, 2, [(tr("Install again..."), on_reinstall), (tr("Locate install..."), on_locate)])
        note(box, 3, "Install again builds the game again from your disc image or extracted folder, after a problem "
                     "or for another disc. Locate install uses a game already installed somewhere else, such as after "
                     "moving it. Your saves and settings stay either way.")
        self._subheading(box, 4, "Help")
        self._button_stack(box, 5, [(tr("Open logs"), self.open_logs), (tr("Save crash report"), self.crash_report)])
        note(box, 6, "If the game crashes or misbehaves: the logs show what happened, and a crash report gathers them "
                     "into one file to send with a bug report.")
        self._toggle(box, 7, "detailed_logs", "Detailed logs")
        note(box, 8, "The renderer's status lines every 10 seconds instead of every minute. Turn on when a developer "
                     "asks for logs. Each start begins a new log; the one before is kept as game.previous.log.")
        self._subheading(right, 0, "Game")
        setting_name(right, 1, "Shader cache")
        self._button_stack(right, 1, [(tr("Clear and rebuild"), self.clear_shader_cache)])
        note(right, 2, "The renderer's pipelines, kept so later starts are quicker. Clearing makes the next start "
                       "build them again (a little slower at first).")
        # Skip intro videos here since 12 Dec (was Display > Start-up), where 007's launcher has it.
        self._choice(right, 3, "skip_intro", "Skip intro videos", OFF_ON, ["Disabled", "Enabled"])
        note(right, 4, "Skips the Universal, Warner Bros., Top Cow and GRIN logos when the game starts. The short "
                       "legal screen still shows while the game loads.")
        # Achievement pop-ups here since 12 Dec (user; was Display > Overlays).
        self._choice(right, 5, "hide_achievements", "Achievement pop-ups", ["on", "off"], ["Disabled", "Enabled"])
        setting_name(right, 6, "Game settings file (wwof.toml)")
        self._button_stack(right, 6, [(tr("Use the launcher's settings"), self.use_launcher_settings)])
        note(right, 7, "A setting changed in wwof.toml or in the game's debug menu is kept until you change it here; "
                       "the setting shows a note while it is. This puts all of the launcher's settings back into it "
                       "at the next Play.")
        # Check for updates in a section of its own, under Game, with the version it would replace.
        self._subheading(right, 8, "Updates")
        tk.Label(right, text=tr("Launcher {version}", version=VERSION).upper(), font=("Segoe UI", 8, "bold"), fg=FG,
                 bg=PANEL).grid(row=9, column=0, sticky="e", padx=(0, 14), pady=4)
        self._button_stack(right, 9, [(tr("Check for updates"), lambda: self.check_updates(manual=True))])
        # An update's details: the new version, Download and update, What's new; the header's notice opens this tab.
        self.update_row = tk.Frame(right, bg=PANEL)
        self.update_row.grid(row=10, column=1, sticky="ew", pady=(2, 0))

        box = self._page("Display")
        right = box.right
        self._subheading(box, 0, "Window")
        # One selector for the display mode (user, 7 Dec 18:01), and the screen (the SDK's monitor).
        self._choice(box, 1, "display_mode", "Display mode", DISPLAY_MODES)
        note(box, 2, "Fullscreen switches your screen to the output resolution: the screen may go black for a moment "
                     "at the start and on Alt+Tab. Borderless covers the screen and keeps your desktop's resolution: "
                     "quick to Alt+Tab out of. Windowed plays in a window the size of the output resolution.")
        row = 3
        screens = monitor_count()
        saved_screen = int(self.s.get("monitor", "0"))
        if screens > 1 or saved_screen > 1:
            values = ["0"] + [str(n) for n in range(2, max(screens, saved_screen) + 1)]
            labels = [tr("Main")] + [tr("Screen {n}", n=n) for n in values[1:]]
            self._choice(box, row, "monitor", "Screen", values, labels)
            note(box, row + 1, "The screen the game opens on, in Windows' order (Settings > System > Display "
                               "numbers them).")
            row += 2
        # Screen ratio, then the output resolutions of that shape (Bourne's layout, user 11 Dec).
        self._choice(box, row, "screen_ratio", "Screen ratio", RATIOS)
        note(box, row + 1, "Your screen's shape. 21:9 (ultrawide) is experimental: the game draws a wider picture "
                           "with a wider view, and the menus and HUD spread to the edges.")
        outputs = ratio_resolutions(self.s["screen_ratio"])
        self._choice(box, row + 2, "resolution", "Output resolution", outputs, resolution_labels(outputs))
        self._choice(box, row + 3, "vsync", "V-sync", VSYNC, ["Disabled", "Enabled"])
        note(box, row + 4, "Off can smooth heavy scenes, with some tearing.")
        row += 5
        # Overlays here and Picture in the right column (user, 11 Dec 20:47: swapped).
        self._subheading(box, row, "Overlays")
        self._choice(box, row + 1, "fps_counter", "FPS counter", FPS_COUNTER, ["Off", "FPS", "Detailed"])
        # Picture at the top of the right column, then Frame rate (user, 11 Dec 20:49).
        self._subheading(right, 0, "Picture")
        scales = render_scales(self.s["resolution"])
        self._choice(right, 1, "render_scale", "Render resolution (sharper, slower)", scales, render_labels(scales))
        note(right, 2, "The game draws at 720p; the render resolution is what the native renderer draws it at. "
                       "Output resolution is the size of the picture on your screen. Higher render resolutions are "
                       "new in this game: report anything that looks wrong at them.")
        self._choice(right, 3, "aa", "Anti-aliasing", AA, ["Off", "SMAA", "FXAA"])
        if IS_WINDOWS:  # the Linux SDK is built without FidelityFX (tools/build_sdk.sh)
            self._choice(right, 4, "upscaling", "Upscaling", UPSCALING, ["Bilinear", "FSR 1", "CAS"])
            note(right, 5, "How the picture is scaled to your screen. FSR 1 upscales with sharper edges than "
                           "bilinear: best with a render resolution below the output (e.g. 1440p on a 4K screen).")
        # Field of view (11 Dec; src/fov.cpp), after anti-aliasing and upscaling.
        self._choice(right, 6, "fov", "Field of view", FOV_SCALES, [tr("Original"), "+10%", "+20%", "+30%", "+40%"])
        note(right, 7, "Widens every camera's view: more of the scene on screen, things a little smaller. Aiming "
                       "and cutscenes widen too, in proportion.")
        # Aiming zoom (12 Dec; src/fov.cpp --aim_zoom).
        self._choice(right, 8, "aim_zoom", "Aiming zoom", AIM_ZOOMS,
                     [tr("None"), "50%", "75%", tr("Original"), "125%", "150%"])
        note(right, 9, "How far the view zooms in while you aim: Original is the game's, None keeps the normal view, "
                       "150% zooms in further.")
        self.vars["resolution"].trace_add("write", lambda *_: self._display_changed())
        self.vars["screen_ratio"].trace_add("write", lambda *_: self._display_changed())
        self._subheading(right, 10, "Frame rate")
        self._choice(right, 11, "fps", "Frame rate", FPS, ["30", "60", "90", "120", "∞"])  # ∞: uncapped (user, 4 Dec)
        note(right, 12, "60 is the original. 90, 120 and ∞ (uncapped) are new: report anything that runs too fast "
                        "or too slow. With V-sync on, the frame rate stays at or below your screen's refresh rate.")

        box = self._page("Graphics")
        right = box.right
        self._subheading(box, 0, "Picture")
        self._slider(box, 1, "brightness", "Brightness (%)", 50, 200, 5)
        note(box, 2, "On top of the game's own brightness setting (Options in the game). Black and white stay as they "
                     "are.")
        self._choice(box, 3, "texture_filtering", "Texture filtering", TEXTURE_FILTERING, ["Original", "4x", "8x", "16x"])
        note(box, 4, "Keeps floors and walls sharp at an angle. The HUD and text keep the game's own filtering.")
        self._toggle(box, 5, "full_res_lighting", "Full-resolution lighting")
        note(box, 6, "The game draws its 3D scene and lighting at 1120x640 and stretches it to 720p. On: the full "
                     "1280x720 (sharper, a little slower), multiplied by the render resolution as before.")
        self._toggle(box, 7, "motion_blur", "Motion blur")
        note(box, 8, "The game's blur on fast movement. Off for a sharper picture while things move. Depth of "
                     "field isn't adjustable yet.")
        self._subheading(right, 0, "Performance")
        self._choice(right, 1, "render_threads", "Render threads", RENDER_THREADS, ["Auto", "1", "2", "3", "4"])
        note(right, 2, tr("2 records the drawing on a second thread: faster in busy scenes. 3 also copies textures on "
                          "a third thread, for fewer hitches when areas load. 4 also copies the game's changing data "
                          "on a fourth. Auto picks {n} on this PC. Go back to 1 if the picture flickers or objects go "
                          "missing.", n=auto_render_threads()))
        # The graphics card (user, 7 Dec; the SDK's vulkan_device), saved by name. Shown whenever Vulkan lists a card
        # (user 18:14: hidden with one card, it looked missing), or a card was picked before.
        gpus = vulkan_gpus()
        if gpus or self.s.get("gpu", "Auto") != "Auto":
            values = ["Auto"] + [g for g in gpus if g]
            if self.s.get("gpu") not in values:
                values.append(self.s["gpu"])  # a card that isn't there now: kept, and Auto is used
            short = [tr("Auto")] + [g if len(g) <= 30 else g[:29] + "\u2026" for g in values[1:]]
            self._choice(right, 3, "gpu", "Graphics card", values, short)
            note(right, 4, "Auto uses a dedicated graphics card before a built-in one. Pick one if the game starts on "
                           "the wrong card (laptops with two).")

        box = self._page("Audio")
        right = box.right
        # No game language setting: the disc decides it, or on the English/French disc the choice made in the
        # installer (a reinstall changes it). User, 4 Dec. Laid out as 007's (user, 11 Dec).
        self._subheading(box, 0, "Output")
        self._choice(box, 1, "speakers", "Speaker setup", SPEAKERS)
        note(box, 2, "Auto follows Windows: 5.1 when your sound device is set up for surround, otherwise stereo. "
                     "Stereo always mixes down to two speakers. Headphones does the same with the sounds from "
                     "behind you quieter.")
        self._choice(box, 3, "audio_buffer", "Audio buffer", AUDIO_BUFFER)
        note(box, 4, "Raise if the sound crackles or cuts out: the game gets more time to prepare its sound. Each "
                     "step adds a little delay (Normal about 40 ms, Large 85 ms, Largest 170 ms).")
        self._subheading(right, 0, "Mix")
        self._toggle(right, 1, "dialogue_boost", "Dialogue boost")
        note(right, 2, "Speech clearer over gunfire and music: voices stay as loud, everything else goes a little "
                       "quieter.")
        self._toggle(right, 3, "background_mute", "Mute in the background")
        note(right, 4, "No sound while you're in another window (Alt+Tab); it comes back when you return to the game.")

        box = self._page("Controls")
        right = box.right
        self._subheading(box, 0, "Input")
        # The selector shows one name at a time, so the full names fit (KBM / XBOX / PS in the button group).
        self._choice(box, 1, "input_device", "Input device", INPUT_DEVICES)
        note(box, 2, "Auto plays with a controller, with Xbox or PlayStation buttons to match the one connected.")
        # Only the chosen device's settings are shown, in the right column: controller ones for Auto, Xbox and
        # PlayStation, keyboard ones for keyboard and mouse (user 6 Dec).
        pad = self.pad_settings = make_compact(tk.Frame(right, bg=PANEL), right.hint)
        pad.grid(row=0, column=0, columnspan=2, sticky="ew")
        self._subheading(pad, 0, "Controller")
        self._slider(pad, 1, "deadzone", "Extra stick dead zone (%)", 0, 40, 1)
        note(pad, 2, "On top of the game's own; raise it if the camera or Wesley drifts on his own. 0: the game's "
                     "alone.")
        self._toggle(pad, 3, "vibration", "Controller vibration")
        kbm = self.kbm_settings = make_compact(tk.Frame(right, bg=PANEL), right.hint)
        kbm.grid(row=0, column=0, columnspan=2, sticky="ew")
        self._subheading(kbm, 0, "Keyboard and mouse")
        self._slider(kbm, 1, "mouse_sensitivity", "Mouse sensitivity (%)", 10, 300, 5)
        note(kbm, 2, "How fast the camera turns with the mouse. 100 is the default.")
        self._toggle(kbm, 3, "mouse_invert", "Invert mouse up/down")
        # Curving a bullet with the mouse (user, 12 Dec): keyboard and mouse only, like the rest of this group.
        self._slider(kbm, 4, "curve_sensitivity", "Curve sensitivity (%)", 25, 300, 5)
        note(kbm, 5, "How far the mouse bends a curved bullet while you hold Shift: higher bends it with less "
                     "movement. 100 is the default.")
        remark(kbm, 6, KBM_KEYS)
        remark(kbm, 7, "The prompts show your keys, or a controller's buttons while you use one. Hold the back key "
                       "(E) on the title menu to quit.")
        self.vars["input_device"].trace_add("write", lambda *_: self._input_device_changed())
        self._input_device_changed()

        # Laid out as 007's (user, 6 Dec): a gold heading, the summary on the left with the four buttons beside it on
        # the right, then the saves as a plain striped table with gold column headings.
        box = self._page("Saves", scroll=False)
        box.columnconfigure(0, weight=1)
        tk.Label(box, text=tr("Saves").upper(), font=(HEAD_FONT, 15), fg=ACCENT, bg=PANEL).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        self.saves_label = wrapping(tk.Label(box, text="", font=("Segoe UI", 9), fg=DIM, bg=PANEL))
        self.saves_label.grid(row=1, column=0, sticky="ew", padx=(0, 16))
        row = tk.Frame(box, bg=PANEL)
        row.grid(row=1, column=1, sticky="e")
        for i, (text, cmd) in enumerate(((tr("Open saves folder"), self.open_saves),
                                         (tr("Back up saves"), self.backup_saves),
                                         (tr("Restore saves..."), self.restore_saves),
                                         (tr("Refresh"), self.refresh_saves))):
            button = self._button(row, PANEL, text, cmd)
            button.winfo_children()[0].config(width=0, padx=12, pady=3)
            button.pack(side="left", padx=(0 if i == 0 else 8, 0))
        style = ttk.Style(self)
        style.configure("Saves.Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG, rowheight=30,
                        borderwidth=0, relief="flat", font=("Segoe UI", 9))
        style.layout("Saves.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])  # no border
        style.configure("Saves.Treeview.Heading", font=("Segoe UI", 8, "bold"), background=PANEL,
                        foreground=ACCENT_HOVER, relief="flat", borderwidth=0, padding=(6, 6))
        style.map("Saves.Treeview.Heading", background=[("active", PANEL)], relief=[("active", "flat")])
        style.map("Saves.Treeview", background=[("selected", UNLIT_HOVER)], foreground=[("selected", FG)])
        tree_box = tk.Frame(self.pages["Saves"], bg=PANEL)
        tree_box.pack(fill="both", expand=True, pady=(12, 0))
        self.saves_tree = ttk.Treeview(tree_box, style="Saves.Treeview", show="headings",
                                       columns=("name", "modified", "size"))
        self.saves_tree.tag_configure("odd", background="#241b10")  # every other row a shade lighter
        for col, text, width in (("name", "Save", 300), ("modified", "Last saved", 150), ("size", "Size", 70)):
            anchor = "e" if col == "size" else "w"
            self.saves_tree.heading(col, text=tr(text, "column").upper(), anchor=anchor)
            self.saves_tree.column(col, width=width, anchor=anchor, stretch=col != "size")
        bar = SlimScrollbar(tree_box, self.saves_tree.yview, PANEL)
        self.saves_tree.configure(yscrollcommand=bar.set)
        self.saves_tree.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        self.saves_tree.bind("<Double-1>", lambda e: self.open_save_folder())

        self._page("Achievements", scroll=False)
        self.achievements_box = tk.Frame(self.pages["Achievements"], bg=PANEL)
        self.achievements_box.pack(fill="both", expand=True)

        # Credits in two columns (007's layout, user 6 Dec): each name in gold, what it gave the port, its website.
        box = self._page("Credits", hints=False)
        for i, (title, text, url) in enumerate(CREDITS):
            col, r = (box, box.right)[i % 2], (i // 2) * 3
            tk.Label(col, text=title, font=(HEAD_FONT, 13), fg=ACCENT, bg=PANEL).grid(
                row=r, column=0, columnspan=2, sticky="w", pady=(12 if r else 0, 0))
            wrapping(tk.Label(col, text=tr(text), font=("Segoe UI", 9), fg=FG, bg=PANEL)).grid(
                row=r + 1, column=0, columnspan=2, sticky="ew")
            if url:
                link_button(col, url.split("://", 1)[-1], lambda u=url: webbrowser.open(u)).grid(
                    row=r + 2, column=0, columnspan=2, sticky="w")
        wrapping(tk.Label(box.master, text=tr("Wanted: Weapons of Fate is a trademark of its owners. This project is "
                                              "not affiliated with or endorsed by Warner Bros. Interactive "
                                              "Entertainment, GRIN, Universal Pictures or Microsoft."),
                          font=("Segoe UI", 8), fg=DIM, bg=PANEL)).grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(16, 0))
        self.show_tab("Game setup")  # always opens here, whichever tab was open last time

        # The ground (007's layout, user 6 Dec): one row since Play moved to the header. Save settings and Quit on
        # the left, the status line, then "Close launcher when the game starts" and Defaults on the right.
        foot = self.foot = GroundBar(self, height=62, rows=(31,))
        foot.pack(side="bottom", fill="x")
        on = foot.bg_at(0)
        # Footer buttons sized to their text (user, 29 Nov: "Save settings" and "Defaults" were cut off in the
        # translations), not to a fixed width.
        save_button = tk.Button(foot, text=tr("Save settings"), padx=14, command=self.save, font=("Segoe UI", 10),
                                bd=0, pady=5, fg=ON_GROUND, bg=on, activebackground=GROUND_TOP,
                                activeforeground=ON_GROUND, highlightthickness=1, highlightbackground=ON_GROUND_DIM,
                                cursor="hand2")
        foot.add(save_button, gap=4)
        quit_button = tk.Button(foot, text=tr("Quit"), padx=10, command=self.quit_launcher, font=("Segoe UI", 10),
                                bd=0, pady=5, fg=ON_GROUND, bg=on, activebackground=GROUND_TOP,
                                activeforeground=ON_GROUND, cursor="hand2")
        foot.add(quit_button, gap=14)
        foot.add(tk.Button(foot, text=tr("Defaults"), padx=4, command=self.reset, font=("Segoe UI", 9, "underline"),
                           bd=0, pady=4, fg=ON_GROUND_DIM, bg=on, activebackground=on,
                           activeforeground=ON_GROUND, cursor="hand2"), side="right", gap=14)
        # "Close launcher when the game starts" (user, 29 Nov): a switch without the Enabled/Disabled word.
        v = self.vars["close_on_play"] = tk.BooleanVar(value=self.s["close_on_play"])
        foot.add(self._slide_switch(foot, v, on), side="right", gap=6)
        foot.add_text(side="right", row=0, text=tr("Close launcher when the game starts"), font=("Segoe UI", 9),
                      fill=ON_GROUND_DIM)
        self.status = tk.StringVar(value=tr("Settings are saved with Save settings, or when you press Play."))
        status_item = foot.add_text(side="left", row=0, text=self.status.get(), font=("Segoe UI", 9),
                                    fill=ON_GROUND_DIM, width=300)
        self.status.trace_add("write", lambda *_: foot.itemconfigure(status_item, text=self.status.get()))

        def fit_status(e):
            # The status line wraps in the room between Quit and "Close launcher...".
            used = save_button.winfo_reqwidth() + 4 + quit_button.winfo_reqwidth() + 14 + foot.row_width("right", 0)
            foot.itemconfigure(status_item, width=max(160, e.width - 2 * foot.PAD - used - 16))
        foot.bind("<Configure>", fit_status, add="+")
        # The AI translation note above the ground, in a translated launcher only (the newest save is in the header).
        if launcher_text.language() != "en":
            line = tk.Frame(self, bg=BG)
            line.pack(side="bottom", fill="x", padx=(40, 36), pady=(0, 4))
            tk.Label(line, text=tr("Translated by AI, not yet checked by native speakers."), font=("Segoe UI", 8),
                     fg=DIM, bg=BG).pack(side="right")
        self.refresh_last_save()
        # Again when the launcher comes back to the front, e.g. after a play session with it left open.
        top = self.winfo_toplevel()
        top.bind("<FocusIn>", lambda e: (self.refresh_last_save(), self.refresh_overrides()) if e.widget is top
                 else None, add="+")
        body.pack(fill="both", expand=True, padx=(40, 36), pady=(10, 8))
        # A launcher setting clicked is written at the next Play, even if set back to the same value (TOUCHED). Added
        # after the window is built, so only the player's own changes (and what they cause) count.
        for key, var in self.vars.items():
            if key in LAUNCHER_CVARS:
                var.trace_add("write", lambda *_, k=key: self._touched(k))
        self._override_pending = False
        self.refresh_overrides()
        self.saved = saved if saved is not None else self._snapshot()

    def _banner(self, text, button=None, cmd=None):
        """A red box under the header for something the player should fix (rebuild, the wrong wwof.exe)."""
        box = tk.Frame(self, bg=ACCENT)
        box.pack(fill="x", padx=28, pady=(6, 2))
        tk.Label(box, text=text, font=("Segoe UI", 10, "bold"), fg=ON_ACCENT, bg=ACCENT, wraplength=700,
                 justify="left").pack(side="left", padx=10, pady=8)
        if button:
            tk.Button(box, text=button, command=cmd, font=("Segoe UI", 10, "bold"), bd=0, padx=10, pady=4
                      ).pack(side="right", padx=10)

    def _touched(self, key):
        TOUCHED.add(key)
        if not self._override_pending:  # once per burst of changes (one click can set several settings)
            self._override_pending = True
            self.after_idle(self.refresh_overrides)

    def _toml_preview(self):
        """What Play would do to wwof.toml now: (kept names, the file's values)."""
        s = dict(self.collect())
        screen = (self.winfo_screenwidth(), self.winfo_screenheight())
        wanted = game_cvars(s, screen)
        force = set(wanted) if FORCE_ALL["on"] else touched_cvars(TOUCHED)
        toml = game_tomls(self.info)[0]
        state, kept, _ = sync_game_toml(toml, wanted, (s.get("toml_written") or {}).get(toml.name) or {}, force,
                                        write=False)
        return kept, state["file"]

    def refresh_overrides(self):
        """Under each launcher setting that wwof.toml overrides (a value kept from there), a note with the value the
        game will use (Bourne's GitHub issue 24: Frame rate showed 30 but the toml's frame_rate = 60 was used)."""
        self._override_pending = False
        if not self.winfo_exists():  # redrawn in another language since this was scheduled
            return
        try:
            kept, values = self._toml_preview()
        except (OSError, KeyError, ValueError, IndexError):
            kept, values = [], {}
        for key, cell in self.name_cells.items():
            names = [n for n in LAUNCHER_CVARS.get(key, ()) if n in kept]
            label = self.override_labels.get(key)
            if not names:
                if label:
                    label.pack_forget()
                continue
            text = tr("Set in wwof.toml, which the game uses: {values}. Click this setting to use the launcher's value "
                      "again.", values=", ".join(f"{n} = {values.get(n, '?')}" for n in names))
            if label is None:
                label = tk.Label(cell, font=("Segoe UI", 8, "bold"), fg=ACCENT, bg=PANEL)
                if compact(cell.master):  # the narrow name column: a fixed wrap, right-aligned like the name
                    label.configure(wraplength=LABEL_WIDTH, justify="right", anchor="e")
                else:
                    wrapping(label)
                self.override_labels[key] = label
            label.configure(text=text)
            label.pack(fill="x", pady=(1, 0))

    def use_launcher_settings(self):
        FORCE_ALL["on"] = True
        self.refresh_overrides()
        self.status.set(tr("At the next Play, all of the launcher's settings go into wwof.toml, replacing settings "
                           "changed there or in the game's debug menu."))

    # widgets ------------------------------------------------------------
    def _page(self, title, scroll=True, hints=True):
        """A tab's page. With scroll, its settings sit in a canvas with a scroll bar that shows when they don't fit;
        without (Saves, Achievements), the page lays out its own scrolling list."""
        if not scroll:
            page = tk.Frame(self.pages_frame, bg=PANEL, padx=22, pady=18)
            page.place(relx=0, rely=0, relwidth=1, relheight=1)
            box = tk.Frame(page, bg=PANEL)
            box.pack(fill="x")
            box.columnconfigure(1, weight=1)
            self.pages[title] = page
            return box
        page = tk.Frame(self.pages_frame, bg=PANEL)
        page.place(relx=0, rely=0, relwidth=1, relheight=1)
        # The description line at the bottom (007's layout, user 6 Dec): the setting under the mouse or with the
        # keyboard.
        hint_bar = tk.Frame(page, bg=PANEL, padx=22)
        if hints:
            hint_bar.pack(side="bottom", fill="x", pady=(0, 2))  # 12 until 7 Dec (user: less under it)
        tk.Frame(hint_bar, bg=EDGE, height=1).pack(fill="x", pady=(0, 6))
        hint_name = tk.Label(hint_bar, text="", font=("Segoe UI", 8, "bold"), fg=ACCENT, bg=PANEL, anchor="nw")
        hint_name.pack(side="left", anchor="n", padx=(0, 10))
        hint_text = tk.Label(hint_bar, text=tr("Point to a setting to see what it does."), font=("Segoe UI", 9),
                             fg=DIM, bg=PANEL, anchor="nw", justify="left", height=3)
        hint_text.pack(side="left", fill="x", expand=True, anchor="n")
        hint_text.bind("<Configure>", lambda e: hint_text.configure(wraplength=max(200, e.width - 4)))

        def hint(name, text):
            hint_name.configure(text=name.upper())
            hint_text.configure(text=text)
        canvas = tk.Canvas(page, bg=PANEL, highlightthickness=0, bd=0)
        bar = SlimScrollbar(page, canvas.yview, PANEL)
        inner = tk.Frame(canvas, bg=PANEL, padx=22, pady=14)
        window = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side="left", fill="both", expand=True)

        def fit(_=None):
            canvas.configure(scrollregion=(0, 0, inner.winfo_reqwidth(), inner.winfo_reqheight()))
            if inner.winfo_reqheight() > canvas.winfo_height() > 1:
                if not bar.winfo_ismapped():
                    bar.pack(side="right", fill="y", before=canvas)
            else:
                if bar.winfo_ismapped():
                    bar.pack_forget()
                canvas.yview_moveto(0)

        inner.bind("<Configure>", fit)
        canvas.bind("<Configure>", lambda e: (canvas.itemconfigure(window, width=e.width), fit()))
        # Two columns of groups (user, 6 Dec): the page's box is the left one, box.right the right one.
        inner.columnconfigure(0, weight=1, uniform="half")
        inner.columnconfigure(1, weight=1, uniform="half")
        box = make_compact(tk.Frame(inner, bg=PANEL), hint)
        box.grid(row=0, column=0, sticky="new", padx=(0, 14))
        box.right = make_compact(tk.Frame(inner, bg=PANEL), hint)
        box.right.grid(row=0, column=1, sticky="new", padx=(14, 0))
        box.right.right = box.right
        box.hint = hint
        self.pages[title] = page
        self.scrollers[title] = canvas
        return box

    def _wheel(self, event):
        canvas = self.scrollers.get(self.s.get("tab"))
        try:
            if canvas is None or not canvas.winfo_exists():
                return
            first, last = canvas.yview()
            if first > 0 or last < 1:
                canvas.yview_scroll(-1 * (event.delta // 120 or (1 if event.delta > 0 else -1)), "units")
        except tk.TclError:  # a view the launcher has already swapped out
            pass

    def _subheading(self, box, row, text):
        if compact(box):  # a group's heading, in gold (007's layout, user 6 Dec)
            if not hasattr(box, "setting_cells"):
                box.setting_cells, box.setting_names = {}, {}
            box.setting_names[row] = tr(text)  # the name a row of buttons under it describes itself with
            tk.Label(box, text=tr(text).upper(), font=(HEAD_FONT, 13), fg=ACCENT, bg=PANEL
                     ).grid(row=row, column=0, columnspan=2, sticky="w", pady=(16 if row else 0, 4))
            return
        tk.Label(box, text=tr(text).upper(), font=(HEAD_FONT, 11), fg=ACCENT, bg=PANEL
                 ).grid(row=row, column=0, columnspan=2, sticky="w", pady=(14, 4))

    def show_tab(self, name):
        self.pages[name].tkraise()
        if name == "Saves":
            self.refresh_saves()
        elif name == "Achievements":
            self.refresh_achievements()
        for n, b in self.tab_buttons.items():
            b.set_open(n == name)
        self.s["tab"] = name

    def _link(self, parent, text, cmd):
        return link_button(parent, text, cmd)

    def _button(self, parent, bg, text, cmd):
        """A button in the toggle-button-group style (an unlit button of a group): dark, thin grey border, gold focus
        outline. Click, or Space/Return when it has focus."""
        holder = tk.Frame(parent, bg="#5e4628", padx=1, pady=1, highlightthickness=1, highlightbackground=bg,
                          highlightcolor=ACCENT_HOVER, takefocus=1)
        face = tk.Label(holder, text=text, font=("Segoe UI", 9), bg="#2a2015", fg=FG, width=1, pady=2,
                        cursor="hand2")
        face.pack(fill="x")
        face.bind("<Enter>", lambda _: face.config(bg="#3b2d1d"))
        face.bind("<Leave>", lambda _: face.config(bg="#2a2015"))
        face.bind("<ButtonRelease-1>", lambda _: (cmd(), "break")[1])
        for key in ("<space>", "<Return>"):
            holder.bind(key, lambda _: (cmd(), "break")[1])
        return holder

    def _button_stack(self, box, row, buttons, pady=2):
        """The right-hand column of a row: one or more buttons, one under another, as wide as the column.
        Compact (007's layout, user 6 Dec): two or more side by side, sharing the control column's full width equally.
        """
        if compact(box) and len(buttons) > 1:
            stack = tk.Frame(box, bg=PANEL)
            stack.grid(row=row, column=1, sticky="ew", pady=pady)
            for i, (text, cmd) in enumerate(buttons):
                stack.columnconfigure(i, weight=1, uniform="pair")
                self._button(stack, PANEL, text, cmd).grid(row=0, column=i, sticky="ew",
                                                           padx=(0 if i == 0 else 3, 0 if i == len(buttons) - 1 else 3))
            return stack
        stack = tk.Frame(box, bg=PANEL)
        stack.grid(row=row, column=1, sticky="ew", pady=pady)
        for i, (text, cmd) in enumerate(buttons):
            self._button(stack, PANEL, text, cmd).pack(fill="x", pady=(0 if i == 0 else 4, 0))
        return stack

    def _slide_switch(self, parent, v, bg, on="Enabled", off="Disabled", invert=False, show_state=False):
        """The 26 Nov slide switch, kept for "Close launcher when the game starts" in the bottom bar (user, 27 Nov:
        not a button group there). An on/off switch for the BooleanVar v, in a frame on background bg, with its state written beside it
        (user, 26 Nov: tick boxes weren't clear). Click the switch or its word, or Space when it has focus. invert: the
        setting is stored the other way round (hide_achievements under "Achievement pop-ups")."""
        holder = tk.Frame(parent, bg=bg)
        state = tk.Label(holder, font=("Segoe UI", 9), bg=bg, anchor="e", cursor="hand2")
        if show_state:
            state.pack(side="left", padx=(0, 8))
        switch = tk.Canvas(holder, width=44, height=22, bg=bg, highlightthickness=1, highlightbackground=bg,
                           highlightcolor=ACCENT_HOVER, cursor="hand2", takefocus=1)
        switch.pack(side="left")

        def draw(*_):
            on_now = bool(v.get()) != invert
            track = ACCENT if on_now else "#3d2f1f"
            switch.delete("all")
            switch.create_oval(1, 1, 21, 21, fill=track, outline=track)
            switch.create_oval(23, 1, 43, 21, fill=track, outline=track)
            switch.create_rectangle(11, 1, 33, 21, fill=track, outline=track)
            x = 25 if on_now else 4
            switch.create_oval(x, 4, x + 15, 19, fill=FG, outline="")
            state.config(text=tr(on if on_now else off), fg=FG if on_now else DIM)

        def flip(_=None):
            v.set(not v.get())
            return "break"

        for w in (switch, state):
            w.bind("<Button-1>", flip)
        switch.bind("<space>", flip)
        v.trace_add("write", draw)
        draw()
        return holder


    def _buttons(self, parent, bg, labels, current, choose, var, width=1):
        """A horizontal option selector (user, 6 Dec; a toggle button group from 27 Nov until then): the current
        label between a left and a right arrow, a mark per option under it with the current one long. current()
        gives the shown option's index, choose(i) picks one; redrawn whenever var changes. The arrows stop at the
        ends; a click on the label, Space or the wheel steps on, and Left/Right step when it has the keyboard.
        width: the label's width in characters where the selector sits at its own size (the settings' grid stretches
        it across the column)."""
        holder = tk.Frame(parent, bg=EDGE, padx=1, pady=1, highlightthickness=1, highlightbackground=bg,
                          highlightcolor=ACCENT_HOVER, takefocus=1)
        inner = tk.Frame(holder, bg=UNLIT)
        inner.pack(fill="both", expand=True)
        inner.columnconfigure(1, weight=1)
        arrows = []
        for col, points in ((0, (9, 5, 4, 11, 9, 17)), (2, (5, 5, 10, 11, 5, 17))):
            c = tk.Canvas(inner, width=24, height=22, bg=UNLIT, highlightthickness=0, cursor="hand2")
            c.grid(row=0, column=col, rowspan=2, sticky="ns")
            c.points = points
            arrows.append(c)
        chars = max(width, max(len(x) for x in labels)) if width > 1 else 1
        value = tk.Label(inner, font=("Segoe UI", 9, "bold"), fg=FG, bg=UNLIT, width=chars, pady=0, cursor="hand2")
        value.grid(row=0, column=1, sticky="ew", pady=(3, 0))
        n = len(labels)
        marks = tk.Canvas(inner, width=n * 7 + 8, height=5, bg=UNLIT, highlightthickness=0)
        marks.grid(row=1, column=1, pady=(1, 3))
        hovered = [None]

        def draw(*_):
            lit = max(0, min(n - 1, current()))
            value.config(text=labels[lit])
            marks.delete("all")
            x = 0
            for i in range(n):
                w = 10 if i == lit else 4
                marks.create_rectangle(x, 1, x + w, 4, fill=ACCENT if i == lit else EDGE, outline="")
                x += w + 3
            marks.config(width=x - 3)
            for side, c in enumerate(arrows):
                end = lit == 0 if side == 0 else lit == n - 1
                colour = EDGE if end else ACCENT_HOVER if hovered[0] is c else ACCENT
                c.delete("all")
                c.create_line(*c.points, fill=colour, width=2, capstyle="round", joinstyle="round")

        def pick(i, wrap=False):
            i = i % n if wrap else max(0, min(n - 1, i))
            if i != current():
                choose(i)
            holder.focus_set()
            return "break"

        def hover(c, entering):
            hovered[0] = c if entering else None
            draw()

        arrows[0].bind("<Button-1>", lambda _: pick(current() - 1))
        arrows[1].bind("<Button-1>", lambda _: pick(current() + 1))
        for c in arrows:
            c.bind("<Enter>", lambda _, c=c: hover(c, True))
            c.bind("<Leave>", lambda _, c=c: hover(c, False))
        for w in (value, marks, inner):
            w.bind("<Button-1>", lambda _: pick(current() + 1, wrap=True))
        for w in (holder, inner, value, marks, *arrows):
            w.bind("<MouseWheel>", lambda e: pick(current() + (1 if e.delta < 0 else -1)))
            w.bind("<Button-4>", lambda _: pick(current() - 1))
            w.bind("<Button-5>", lambda _: pick(current() + 1))
        holder.bind("<Left>", lambda _: pick(current() - 1))
        holder.bind("<Right>", lambda _: pick(current() + 1))
        holder.bind("<space>", lambda _: pick(current() + 1, wrap=True))
        trace = var.trace_add("write", draw)

        def forget(e):  # a selector made again (_choice_selector) stops following the variable
            if e.widget is holder:
                try:
                    var.trace_remove("write", trace)
                except (tk.TclError, ValueError):
                    pass
        holder.bind("<Destroy>", forget, add="+")
        draw()
        return holder

    def _switch(self, parent, v, bg, on="Enabled", off="Disabled", invert=False, show_state=True):
        """An on/off setting for the BooleanVar v: a two-button group, Enabled | Disabled. invert: the setting is
        stored the other way round (hide_achievements under "Achievement pop-ups"). show_state is kept for callers
        of the 26 Nov switch; both words are always shown now."""
        return self._buttons(parent, bg, [tr(on), tr(off)],
                             lambda: 0 if bool(v.get()) != invert else 1,
                             lambda i: v.set((i == 0) != invert), v)

    def _input_device_changed(self):
        if self.vars["input_device"].get() == "Keyboard and mouse":
            self.pad_settings.grid_remove()
            self.kbm_settings.grid()
        else:
            self.kbm_settings.grid_remove()
            self.pad_settings.grid()

    def _choice(self, box, row, key, text, values, labels=None):
        """A settings row choosing one of a few values with a toggle button group. labels: shorter words for the
        buttons than the saved values (which stay as they were, so existing settings keep working)."""
        values = list(values)
        labels = list(labels) if labels else values
        v = self.vars[key] = tk.StringVar(value=self.s[key] if self.s[key] in values else DEFAULTS[key])
        setting_name(box, row, text)
        self.name_cells[key] = box.setting_cells[row]
        self._choice_rows = getattr(self, "_choice_rows", {})
        self._choice_rows[key] = (box, row, values)
        self._choice_selector(key, values, labels)

    def _choice_selector(self, key, values, labels):
        """The selector of a choice row, (re)made with these values: the screen ratio changes the output and render
        resolutions offered (_display_changed)."""
        box, row, _ = self._choice_rows[key]
        for old in box.grid_slaves(row=row, column=1):
            old.destroy()
        self._choice_rows[key] = (box, row, list(values))
        v = self.vars[key]
        self._buttons(box, PANEL, [tr_label(x) for x in labels],
                      lambda: values.index(v.get()) if v.get() in values else 0,
                      lambda i: v.set(values[i]), v).grid(row=row, column=1, sticky="ew", pady=2)

    def _display_changed(self):
        """Keep the output and render resolutions consistent with the screen ratio and each other (Bourne's)."""
        rows = getattr(self, "_choice_rows", {})
        if "render_scale" not in rows or "resolution" not in rows:
            return  # still building the page
        outputs = ratio_resolutions(self.vars["screen_ratio"].get())
        if rows["resolution"][2] != outputs:
            self._choice_selector("resolution", outputs, resolution_labels(outputs))
        if self.vars["resolution"].get() not in outputs:
            # The other ratio's output was chosen: its counterpart (1440p <-> 3440x1440), else the ratio's default.
            self.vars["resolution"].set(ULTRAWIDE[1] if self.vars["screen_ratio"].get() == RATIOS[1] else "1440p")
            return  # the trace comes back here
        resolution = self.vars["resolution"].get()
        scales = render_scales(resolution)
        if self._choice_rows["render_scale"][2] != scales:
            self._choice_selector("render_scale", scales, render_labels(scales))
        wanted = matching_scale(resolution, self.vars["render_scale"].get())
        if wanted != self.vars["render_scale"].get():
            self.vars["render_scale"].set(wanted)

    def _toggle(self, box, row, key, text, invert=False):
        """A settings row: its name on the left, the switch on the right (like the drop-downs)."""
        v = self.vars[key] = tk.BooleanVar(value=self.s[key])
        setting_name(box, row, text)
        self.name_cells[key] = box.setting_cells[row]
        # A plain on/off switch (007's layout, user 6 Dec; an Enabled | Disabled button group until then).
        self._slide_switch(box, v, PANEL, invert=invert).grid(row=row, column=1, sticky="w", pady=2)

    def _combo(self, box, row, key, text, values):
        """A settings row with a drop-down, styled and sized like the toggle button groups (user, 27 Nov)."""
        values = list(values)
        v = self.vars[key] = tk.StringVar(value=self.s[key] if self.s[key] in values else DEFAULTS[key])
        label = setting_name(box, row, text)
        self.name_cells[key] = box.setting_cells[row]
        combo = dropdown(box, PANEL, [tr_label(x) for x in values],
                         lambda: values.index(v.get()) if v.get() in values else 0,
                         lambda i: v.set(values[i]))
        combo.grid(row=row, column=1, sticky="ew", pady=2)
        self.combos[key] = combo
        self.combo_labels[key] = label
        self.combo_values[key] = values
        v.trace_add("write", lambda *_: combo.refresh())

    def _slider(self, box, row, key, text, lo, hi, step):
        v = self.vars[key] = tk.IntVar(value=int(self.s[key]))
        setting_name(box, row, text, pady=0)
        self.name_cells[key] = box.setting_cells[row]
        unit = "\u00b0" if "degrees" in text else "%" if "(%)" in text else ""
        self._slide_bar(box, v, lo, hi, step, unit).grid(row=row, column=1, sticky="ew", pady=2)

    def _slide_bar(self, parent, v, lo, hi, step, unit=""):
        """A slider drawn like the mockup's (user, 6 Dec; tk.Scale's raised box and number above it until then): a
        thin trough, gold up to a round gold knob, the value on the right. Click or drag anywhere on it; Left/Right
        (and the wheel) move one step when it has the keyboard. As wide as its column, like the button groups."""
        holder = tk.Frame(parent, bg=PANEL)
        bar = tk.Canvas(holder, height=22, bg=PANEL, highlightthickness=1, highlightbackground=PANEL,
                        highlightcolor=ACCENT_HOVER, cursor="hand2", takefocus=1, width=120)
        bar.pack(side="left", fill="x", expand=True)
        value = tk.Label(holder, font=("Segoe UI", 9), fg=FG, bg=PANEL, width=5, anchor="e")
        value.pack(side="left", padx=(8, 0))
        pad = 8  # the knob's radius plus a pixel: the knob stays inside at both ends

        def clamp(x):
            x = lo + round((x - lo) / step) * step
            return max(lo, min(hi, x))

        def draw(*_):
            try:
                cur = clamp(int(v.get()))
            except (tk.TclError, ValueError):
                cur = lo
            w = max(bar.winfo_width() - 2, 40)
            x0, x1, y = pad, w - pad, 11
            x = x0 + (x1 - x0) * (cur - lo) / (hi - lo) if hi > lo else x0
            bar.delete("all")
            bar.create_rectangle(x0, y - 2, x1, y + 2, fill=TROUGH, outline="")
            bar.create_rectangle(x0, y - 2, x, y + 2, fill=ACCENT, outline="")
            bar.create_oval(x - 7, y - 7, x + 7, y + 7, fill=ACCENT, outline=KNOB, width=2)
            value.config(text=f"{cur}{unit}")

        def pick(e):
            w = max(bar.winfo_width() - 2, 40)
            frac = (e.x - pad) / max(w - 2 * pad, 1)
            v.set(clamp(lo + frac * (hi - lo)))
            bar.focus_set()
            return "break"

        def nudge(d):
            v.set(clamp(int(v.get()) + d * step))
            return "break"

        bar.bind("<Button-1>", pick)
        bar.bind("<B1-Motion>", pick)
        bar.bind("<Left>", lambda _e: nudge(-1))
        bar.bind("<Right>", lambda _e: nudge(1))
        bar.bind("<MouseWheel>", lambda e: nudge(1 if e.delta > 0 else -1))
        bar.bind("<Button-4>", lambda _e: nudge(1))
        bar.bind("<Button-5>", lambda _e: nudge(-1))
        bar.bind("<Configure>", draw)
        v.trace_add("write", draw)
        draw()
        return holder

    def _launcher_language(self, choice):
        """A launcher language picked: saved at once on its own, then the launcher is drawn again in it."""
        self.vars["launcher_language"].set(choice)
        try:
            stored = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            stored = dict(DEFAULTS)
        stored["launcher_language"] = choice
        try:
            save_settings(stored)
        except OSError:
            pass
        saved = json.loads(self.saved)
        saved["launcher_language"] = choice
        self.saved = json.dumps(saved, sort_keys=True, default=str)
        if self.on_language:
            self.after_idle(self.on_language, self.collect(), self.saved)

    # actions --------------------------------------------------------------
    def collect(self):
        for k, v in self.vars.items():
            self.s[k] = v.get()
        return self.s

    def reset(self):
        for k, v in self.vars.items():
            if k != "launcher_language":
                v.set(DEFAULTS[k])

    def check_achievements(self):
        """No achievement list yet: read it from default.xex (xex_achievements.py) in the background, so the
        Achievements tab doesn't wait for the game's first start."""
        folder = user_data_dir(self.info) / "achievements"
        try:
            lists = sorted(folder.glob("*-list.json")) if folder.is_dir() else []
            current = bool(lists) and all("names" in a for a in
                                          json.loads(lists[0].read_text(encoding="utf-8")).get("achievements", []))
        except (OSError, ValueError, AttributeError):
            current = False
        xex = Path(self.info["game"]) / "default.xex"
        if current or not xex.is_file():
            return
        result = {}

        def work():
            try:
                result["path"] = xex_achievements.export(xex, user_data_dir(self.info))
            except Exception as e:
                result["error"] = e
            result["done"] = True

        threading.Thread(target=work, daemon=True).start()
        self.after(300, self._poll_achievements, result, 100)

    def _poll_achievements(self, result, tries):
        try:
            if not self.winfo_exists():
                return
            if not result.get("done"):
                if tries > 0:
                    self.after(300, self._poll_achievements, result, tries - 1)
                return
            if result.get("path"):
                self.refresh_achievements()
        except tk.TclError:
            pass

    def check_updates(self, manual):
        result = {}
        threading.Thread(target=lambda: result.update(found=latest_release(), done=True), daemon=True).start()
        if manual:
            self.status.set(tr("Checking for updates..."))
        self.after(300, self._poll_update, result, manual, 40)

    def _poll_update(self, result, manual, tries):
        try:
            if not self.winfo_exists():
                return
            if not result.get("done"):
                if tries > 0:
                    self.after(300, self._poll_update, result, manual, tries - 1)
                elif manual:
                    self.status.set(tr("Couldn't reach GitHub to check for updates."))
                return
            found = result.get("found")
            if found and version_key(found[0]) > version_key(VERSION):
                self._show_update(*found)
                if manual:
                    self.status.set(tr("Version {version} is out: \"Download and update\" on the Game setup tab.",
                                       version=found[0].lstrip('vV')))
            elif manual:
                self.status.set(tr("You have the latest version ({version}).", version=VERSION) if found
                                else tr("Couldn't reach GitHub to check for updates."))
        except tk.TclError:
            pass

    def _show_update(self, tag, url, exe_url=None):
        """An update (007's layout, user 6 Dec): a small notice in the header above PLAY, which opens the Game setup
        tab; there, under Check for updates, the new version, Download and update and What's new."""
        if self._update_shown:
            return
        self._update_shown = True
        version = tag.lstrip("vV")
        self.head.itemconfigure(self.update_item, text=tr("Update available").upper() + f": {version}")
        row = self.update_row
        for child in row.winfo_children():
            child.destroy()
        tk.Label(row, text=tr("{version} available (you have {current})", version=version, current=VERSION),
                 font=("Segoe UI", 9, "bold"), fg=ACCENT_HOVER, bg=PANEL).pack(anchor="w")
        actions = tk.Frame(row, bg=PANEL)
        actions.pack(anchor="w", pady=(4, 0))
        if exe_url:
            tk.Button(actions, text=tr("Download and update"), font=("Segoe UI", 9, "bold"), bd=0, padx=10, pady=3,
                      bg=ACCENT, fg=ON_ACCENT, activebackground=ACCENT_HOVER, activeforeground=ON_ACCENT,
                      cursor="hand2", command=lambda: self.download_update(version, exe_url)).pack(side="left")
        text_link(actions, tr("What's new"), lambda: webbrowser.open(url)).pack(side="left", padx=(10, 0))

    def download_update(self, version, exe_url):
        dest = LAUNCHER_HOME / "updates" / (f"WantedWeaponsOfFate-{version}.exe" if IS_WINDOWS else
                                            f"WantedWeaponsOfFate-{version}")
        state = {"frac": None, "done": False, "error": None}

        def work():
            try:
                download_file(exe_url, dest, lambda f: state.update(frac=f))
            except Exception as e:
                state["error"] = e
            state["done"] = True

        def poll():
            try:
                if not self.winfo_exists():
                    return
            except tk.TclError:
                return
            if not state["done"]:
                f = state["frac"]
                self.status.set(tr("Downloading {version}...", version=version) +
                                (f" {int(f * 100)}%" if f is not None else ""))
                self.after(250, poll)
                return
            if state["error"]:
                self.status.set(tr("Download failed ({error}). Use \"What's new\" to download it yourself.",
                                   error=state['error']))
                return
            self.status.set(tr("Downloaded {version} to {folder}.", version=version, folder=dest.parent))
            if messagebox.askyesno(tr("Update"), tr("{version} is downloaded.\n\nStart it now? This launcher closes, "
                                                    "and the new one asks you to reinstall the game (pick your disc "
                                                    "image) so the game is rebuilt with the update.",
                                                    version=version)):
                try:
                    if not IS_WINDOWS:
                        dest.chmod(0o755)
                    subprocess.Popen([str(dest)], cwd=str(dest.parent), env=clean_env(),
                                     start_new_session=not IS_WINDOWS)
                except OSError as e:
                    messagebox.showerror(tr("Update"), tr("Couldn't start {file}: {error}", file=dest, error=e))
                    return
                self.winfo_toplevel().destroy()

        threading.Thread(target=work, daemon=True).start()
        self.status.set(tr("Downloading {version}...", version=version))
        self.after(250, poll)

    def open_logs(self):
        folder = logs_dir(self.info)
        try:
            open_path(folder)
        except OSError as e:
            messagebox.showerror(tr("Open logs"), tr("Couldn't open {folder}: {error}", folder=folder, error=e))

    def clear_shader_cache(self):
        """Deletes the native renderer's pipeline cache: the next start builds it again."""
        import shutil
        folder = shader_cache_dir(self.info)
        title = tr("Shader cache")
        if not folder.is_dir():
            self.status.set(tr("The shader cache is already empty: it's built at the next start."))
            return
        if not messagebox.askyesno(title, tr("Delete the shader cache? The next start builds it again "
                                             "(a few seconds longer).")):
            return
        try:
            shutil.rmtree(folder)
        except OSError as e:
            messagebox.showerror(title, tr("Couldn't delete {folder}: {error}\nIs the game still "
                                           "running?", folder=folder, error=e))
            return
        self.status.set(tr("Shader cache cleared: it's built again at the next start."))

    def open_saves(self):
        folder = user_data_dir(self.info)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            open_path(folder)
        except OSError as e:
            messagebox.showerror(tr("Saves"), tr("Couldn't open {folder}: {error}", folder=folder, error=e))

    def backup_saves(self):
        try:
            out = backup_saves(self.info)
        except (OSError, zipfile.BadZipFile) as e:
            messagebox.showerror(tr("Back up saves"), tr("Couldn't back up the saves: {error}", error=e))
            return
        messagebox.showinfo(tr("Back up saves"), tr("Saved {file} to {folder}.\n\nTo put it back, use Restore saves... "
                                                    "on this tab.", file=out.name, folder=out.parent))
        try:
            open_path(out.parent)
        except OSError:
            pass

    def restore_saves(self):
        """Restore saves... (user, 4 Dec): pick a backup, confirm, and it replaces the saves; the current ones are
        backed up first, so a restore can itself be undone."""
        title = tr("Restore saves")
        if game_running(self.info):
            messagebox.showerror(title, tr("Close the game first: it's still running."))
            return
        folder = user_data_dir(self.info) / "backups"
        path = filedialog.askopenfilename(title=tr("Choose a saves backup"),
                                          initialdir=str(folder) if folder.is_dir() else None,
                                          filetypes=[(tr("Saves backups"), "*.zip"), (tr("All files"), "*.*")])
        if not path:
            return
        backup = Path(path)
        try:
            saves_backup_entries(backup)
        except (OSError, ValueError, zipfile.BadZipFile):
            messagebox.showerror(title, tr("{file} isn't a saves backup made by the launcher.", file=backup.name))
            return
        if not messagebox.askyesno(title, tr("Replace your saves with the backup {file}?\n\nYour current saves are "
                                             "backed up first, so you can go back to them.", file=backup.name)):
            return
        try:
            before = restore_saves(self.info, backup)
        except (OSError, ValueError, zipfile.BadZipFile) as e:
            messagebox.showerror(title, tr("Couldn't restore the saves: {error}", error=e))
            self.refresh_saves()
            return
        self.refresh_saves()
        messagebox.showinfo(title, tr("Restored {file}.", file=backup.name) + (
            "\n\n" + tr("Your saves from before are in {backup}.", backup=before) if before else ""))

    def refresh_saves(self):
        root = user_data_dir(self.info)
        self.saves_tree.delete(*self.saves_tree.get_children())
        self.save_paths = {}
        saves = list_saves(root)
        for i, save in enumerate(saves):
            iid = str(i)
            self.save_paths[iid] = save["path"]
            self.saves_tree.insert("", "end", iid=iid, tags=("odd",) if i % 2 else (), values=(
                save["name"], self._saved_at(save), tr("{n} KB", n=f"{save['size'] / 1024:.0f}")))
        where = tr("Saves folder: {folder}", folder=root)
        count = (tr("{n} saved game. ", n=1) if len(saves) == 1 else tr("{n} saved games. ", n=len(saves))) if saves \
            else tr("No saved games yet. ")
        self.saves_label.configure(text=count + where + "\n" + tr("Double-click a save to open its folder."))
        self.refresh_last_save(saves)

    def _saved_at(self, save):
        t = time.localtime(save["modified"])
        return self._date(t) + time.strftime("  %H:%M", t)

    def refresh_last_save(self, saves=None):
        """The header's lines under the version: the newest save, and when it was made."""
        if saves is None:
            saves = list_saves(user_data_dir(self.info))
        name, when = (tr("Last save: {mission}", mission=saves[0]["name"]), self._saved_at(saves[0])) if saves \
            else ("", "")
        self.head.itemconfigure(self.save_item, text=name)
        self.head.itemconfigure(self.save_date_item, text=when)

    @staticmethod
    def _date(t):
        months = tr("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec").split()
        return f"{t.tm_mday} {months[t.tm_mon - 1]} {t.tm_year}"

    def open_save_folder(self):
        sel = self.saves_tree.selection()
        if sel and sel[0] in self.save_paths:
            try:
                open_path(self.save_paths[sel[0]])
            except OSError as e:
                messagebox.showerror(tr("Saves"), tr("Couldn't open the folder: {error}", error=e))

    def refresh_achievements(self):
        box = self.achievements_box
        for child in box.winfo_children():
            child.destroy()
        try:
            items = load_achievements(self.info, LANGUAGES.get(game_language(self.s, self.info), 1))
        except (OSError, ValueError, KeyError) as e:
            tk.Label(box, text=tr("Couldn't read the achievements: {error}", error=e), font=("Segoe UI", 10), fg=FG,
                     bg=PANEL).pack(anchor="w")
            return
        if not items:
            tk.Label(box, text=tr("Start the game once (to the title screen) and its achievements appear here."),
                     font=("Segoe UI", 10), fg=FG, bg=PANEL).pack(anchor="w")
            return
        got = [a for a in items if a["unlocked"]]
        score = sum(int(a["gamerscore"]) for a in got)
        total = sum(int(a["gamerscore"]) for a in items)
        tk.Label(box, text=tr("{got} of {total} unlocked    {score} of {max} G", got=len(got), total=len(items),
                              score=score, max=total), font=("Segoe UI", 11, "bold"),
                 fg=FG, bg=PANEL, anchor="w").pack(fill="x", pady=(0, 8))
        outer = tk.Frame(box, bg=PANEL)
        outer.pack(fill="both", expand=True)
        canvas = tk.Canvas(outer, bg=PANEL, highlightthickness=0)
        bar = SlimScrollbar(outer, canvas.yview, PANEL)
        rows = tk.Frame(canvas, bg=PANEL)
        rows.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        window = canvas.create_window((0, 0), window=rows, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window, width=e.width))
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        self.scrollers["Achievements"] = canvas
        self.achievement_images = []
        items = sorted(got, key=lambda a: time.mktime(a["unlocked"]), reverse=True) + \
            [a for a in items if not a["unlocked"]]
        for a in items:
            bg = BG if a["unlocked"] else PANEL
            row = tk.Frame(rows, bg=bg, padx=8, pady=6)
            row.pack(fill="x", pady=2)
            icon = None
            if a.get("icon_path") and a["icon_path"].is_file():
                try:
                    icon = tk.PhotoImage(file=str(a["icon_path"]))
                    if icon.width() >= 64:
                        icon = icon.subsample(max(1, icon.width() // 48))
                    self.achievement_images.append(icon)
                except tk.TclError:
                    icon = None
            holder = tk.Frame(row, bg=bg, width=48, height=48)
            holder.grid(row=0, column=0, rowspan=2, padx=(0, 10))
            holder.grid_propagate(False)
            if icon:
                tk.Label(holder, image=icon, bg=bg).place(relx=0.5, rely=0.5, anchor="center")
            dim = not a["unlocked"]
            tk.Label(row, text=a["name"], font=("Segoe UI", 10, "bold"), fg=DIM if dim else FG, bg=bg,
                     anchor="w").grid(row=0, column=1, sticky="w")
            desc = a["description"] if a["unlocked"] or not a.get("locked_description") else a["locked_description"]
            tk.Label(row, text=desc, font=("Segoe UI", 9), fg=DIM, bg=bg, anchor="w", justify="left",
                     wraplength=420).grid(row=1, column=1, sticky="w")
            when = tr("Unlocked {date}", date=self._date(a["unlocked"])) if a["unlocked"] else tr("Locked")
            tk.Label(row, text=f"{a['gamerscore']} G", font=("Segoe UI", 10, "bold"),
                     fg=ACCENT_HOVER if a["unlocked"] else DIM, bg=bg).grid(row=0, column=2, sticky="e", padx=(10, 0))
            tk.Label(row, text=when, font=("Segoe UI", 8), fg=DIM, bg=bg).grid(row=1, column=2, sticky="e", padx=(10, 0))
            row.columnconfigure(1, weight=1)

    def crash_report(self):
        try:
            out = save_crash_report(self.info)
        except OSError as e:
            messagebox.showerror(tr("Crash report"), tr("Couldn't save the report: {error}", error=e))
            return
        messagebox.showinfo(tr("Crash report"), tr("Saved {file} to {folder}.\n\nAttach it when you report a problem. "
                                                   "It contains the game log, your launcher settings and any crash "
                                                   "dump (no game files).", file=out.name, folder=out.parent))

    def save(self):
        """Saves the settings without starting the game (Play saves them too)."""
        save_settings(self.collect())
        self.saved = self._snapshot()
        self.status.set(tr("Settings saved."))

    def _snapshot(self) -> str:
        return json.dumps({k: v for k, v in self.collect().items() if k != "tab"}, sort_keys=True, default=str)

    def unsaved(self) -> bool:
        return self._snapshot() != getattr(self, "saved", None)

    def confirm_close(self) -> bool:
        if not self.unsaved():
            return True
        answer = messagebox.askyesnocancel(tr("Quit"), tr("Save your changed settings before quitting?"))
        if answer is None:
            return False
        if answer:
            self.save()
        return True

    def quit_launcher(self):
        if self.confirm_close():
            self.winfo_toplevel().destroy()

    def play(self):
        if self.needs_rebuild and not messagebox.askyesno(
                tr("Play"), tr("The game hasn't been rebuilt for {version} yet, so this version's changes aren't "
                               "in it, and its new settings may not work.\n\nPlay anyway? (Reinstall now to rebuild "
                               "it.)", version=VERSION)):
            return
        if self.exe_mismatch and not messagebox.askyesno(
                tr("Play"), tr("wwof.exe isn't the game this install built, so settings and fixes may not match.\n\n"
                               "Play anyway? (Reinstall now to rebuild it.)")):
            return
        s = self.collect()
        save_settings(s)
        self.saved = self._snapshot()
        exe, game = Path(self.info["exe"]), Path(self.info["game"])
        if not any(exe.parent.glob(plugin_glob("native"))):
            messagebox.showerror(tr("Play"), tr("The native renderer (rexgpu-native) isn't next to wwof.exe. "
                                                "Reinstall to rebuild the game."))
            return
        log = logs_dir(self.info) / "game.log"
        screen = (self.winfo_screenwidth(), self.winfo_screenheight())
        rotate_game_log(log)
        summary = tr("Game started.")
        written = s.get("toml_written") or {}
        cvars = game_cvars(s, screen)
        force = set(cvars) if FORCE_ALL["on"] else touched_cvars(TOUCHED)
        kept_all, defaulted_all = [], []
        for toml in game_tomls(self.info):
            try:
                written[toml.name], kept, defaulted = sync_game_toml(toml, cvars, written.get(toml.name) or {}, force)
            except OSError as e:
                messagebox.showerror(tr("Play"), tr("Couldn't write the game's settings file, {name} ({error}). Is "
                                                    "the game already running?", name=toml.name, error=e))
                return
            kept_all += [k for k in kept if k not in kept_all]
            defaulted_all += [k for k in defaulted if k not in defaulted_all]
        TOUCHED.clear()
        FORCE_ALL["on"] = False
        s["toml_written"] = written
        save_settings(s)
        self.saved = self._snapshot()
        self.refresh_overrides()
        if kept_all:
            summary += " " + tr("Kept from the game's settings file: {names}", names=", ".join(kept_all))
        if defaulted_all:
            summary += " " + tr("{count} at the game's defaults (left out of the game's settings file).",
                                count=len(defaulted_all))
        args = [str(exe), "--game_data_root", str(game)] + game_args(s, screen) + ["--log_file", str(log)]
        try:
            # The working folder is the exe's: the renderer finds its files there.
            start_game(args, exe.parent, game_env(s))
        except OSError as e:
            messagebox.showerror(tr("Play"), tr("Couldn't start the game: {error}", error=e))
            return
        self.status.set(summary)
        if s["close_on_play"]:
            self.after(800, self.winfo_toplevel().destroy)


class Launcher:
    def __init__(self):
        self.root = make_root(APP_NAME)
        # A fixed size: the settings tabs scroll instead (user, 25 Nov). 800 tall since 12 Dec (was 720; user: the
        # Display tab shouldn't scroll now that it has field of view, aiming zoom and skip intro).
        height = min(800, self.root.winfo_screenheight() - 80)
        self.root.geometry(f"980x{height}")
        self.root.resizable(False, False)
        self.view = None
        s = load_settings()
        info = load_install()
        launcher_text.set_language(launcher_language(s, info) if info else installer_start_language(s, None))
        if info:
            self.show_settings(info)
        else:
            self.show_install(first_time=True)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _swap(self, view):
        if self.view:
            self.view.destroy()
        self.view = view
        view.pack(fill="both", expand=True)

    def show_settings(self, info, settings=None, saved=None):
        self._swap(SettingsView(self.root, info, on_reinstall=lambda: self.show_install(), on_locate=self.locate,
                                on_language=lambda s, done: self._relabel(info, s, done), settings=settings,
                                saved=saved))

    def _relabel(self, info, s, saved):
        launcher_text.set_language(launcher_language(s, info))
        self.show_settings(info, settings=s, saved=saved)

    def show_install(self, first_time=False, iso="", folder=None, language=None, game_language=None):
        info = load_install()
        default = Path(info["root"]) if info and info.get("root") else None
        back = None if first_time else (lambda: self.show_settings(load_install()))
        language = language or installer_start_language(load_settings(), info)
        iso = iso or (load_settings().get("last_source", "") if info else "")  # a reinstall: the disc used last
        launcher_text.set_language(language)
        view = InstallView(self.root, on_installed=self.installed, on_back=back, default_dir=default,
                           on_language=lambda code, iso, folder, game: self.show_install(
                               first_time, iso=iso, folder=folder, language=code, game_language=game),
                           language_choice=language, iso=iso, game_language=game_language)
        if folder:
            view.dir_var.set(folder)
        if first_time:
            link_button(view, tr("Already installed? Locate wwof.exe..."), self.locate
                        ).pack(anchor="w", padx=28, pady=(8, 0))
        self._swap(view)

    def installed(self, exe, game, root, edition_id=None, game_language_=None):
        """After an install: the game's language is the one chosen (or the disc's), and the launcher starts in it,
        unless the same disc and language were installed before (a reinstall keeps the launcher's language)."""
        before = load_install()
        same = before and before.get("edition") == edition_id
        source = self.view.iso_var.get() if isinstance(self.view, InstallView) else ""
        info = save_install(exe, game, root, edition_id)
        s = load_settings()
        if game_language_:
            same = same and s.get("language") == game_language_
            s["language"] = game_language_
        if not same:
            s["launcher_language"] = editions.language_code(game_language(s, info))
        if source:
            s["last_source"] = source
        try:
            save_settings(s)
        except OSError:
            pass
        launcher_text.set_language(launcher_language(s, info))
        self.show_settings(info)

    def locate(self):
        exe = filedialog.askopenfilename(title=tr("Locate wwof.exe"),
                                         filetypes=[("wwof.exe", "wwof.exe"), (tr("Programs"), "*.exe")] if IS_WINDOWS
                                         else [("wwof", "wwof"), (tr("All files"), "*")])
        if not exe:
            return
        game = filedialog.askdirectory(title=tr("Choose the extracted game folder (the one with default.xex)"))
        if not game:
            return
        if not (Path(game) / "default.xex").is_file():
            messagebox.showerror(tr("Locate"), tr("That folder doesn't contain default.xex."))
            return
        self.show_settings(save_install(exe, game))

    def on_close(self):
        if isinstance(self.view, SettingsView) and not self.view.confirm_close():
            return
        if isinstance(self.view, InstallView) and self.view.busy():
            if not messagebox.askyesno(tr("Install running"), tr("An install is still running. Quit anyway?\nRunning "
                                                                 "the launcher again will pick up where it left off.")):
                return
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    Launcher().run()
