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
import argparse
import mmap
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import types
import urllib.request
import webbrowser
import zipfile
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox
from tkinter import font as tkfont

import editions
import launcher_text
import launcher_setup
import launcher_ui as ui
import problem_report
import ps3_save
import xex_achievements
from launcher_text import tr, tr_label
from wwof_installer import (APP_NAME, DATA_DIR, IS_WINDOWS, LAUNCHER_HOME, UNDER_LAUNCHER, InstallView, clean_env,
                            data_home, desktop_dir, hardware_summary,
                            install_info_path, make_root, open_path, plugin_glob, start_game, supported_editions)

VERSION = "0.2.0"
# The last launcher version that changed the game itself: installs built before it are asked to rebuild.
GAME_VERSION = "0.2.0"
RELEASES_API = "https://api.github.com/repos/thegh0sts/wwof-x360-port/releases/latest"
RELEASES_URL = "https://github.com/thegh0sts/wwof-x360-port/releases/latest"
# The release file "Download and update" fetches: the Windows launcher, or the Linux one (the GitHub workflow's
# WantedWeaponsOfFate-linux-x86_64, one program like the .exe).
UPDATE_ASSET = "WantedWeaponsOfFate.exe" if IS_WINDOWS else "WantedWeaponsOfFate-linux-x86_64"
SETTINGS_PATH = LAUNCHER_HOME / "settings.json"

# The Credits tab: (name, what it gave the port, website or None). Names aren't translated; the texts are.
CREDITS = [
    ("ReXGlue SDK", "The recompiler and runtime that turn the Xbox 360 game into a PC program, built from the Xenia "
                    "emulator.", "https://github.com/rexglue/rexglue-sdk"),
    ("Skullburglar", "The native Vulkan renderer and SDK performance patches. BSD 3-Clause licence.",
     "https://github.com/nlwstein/skullburglar"),
    ("Xenia", "The Xbox 360 emulator the SDK's runtime comes from.", "https://xenia.jp"),
    ("AMD FidelityFX", "FSR 1 upscaling and CAS sharpening.", "https://gpuopen.com"),
    ("Inter", "The typeface of the FPS overlay and the achievement pop-ups. SIL Open Font License.",
     "https://rsms.me/inter"),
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
_GPU_DETAILS = []  # per card, in Vulkan's order: (name, VkPhysicalDeviceType, video memory in bytes)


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
        vk.vkGetPhysicalDeviceMemoryProperties.restype = None
        vk.vkGetPhysicalDeviceMemoryProperties.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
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
                name = props.raw[20:276].split(b"\0", 1)[0].decode("utf-8", "replace").strip()
                _GPUS.append(name)
                # Its video memory (007's, for the Play page): the biggest device-local heap
                # (VkPhysicalDeviceMemoryProperties: 32 memory types of 8 bytes after their count, then the heap count
                # and 16 heaps of 16 bytes from offset 264).
                memory = ctypes.create_string_buffer(1024)
                vk.vkGetPhysicalDeviceMemoryProperties(devices[i], memory)
                heaps = int.from_bytes(memory.raw[260:264], "little")
                vram = max([int.from_bytes(memory.raw[264 + 16 * h:272 + 16 * h], "little") for h in range(min(heaps, 16))
                            if int.from_bytes(memory.raw[272 + 16 * h:276 + 16 * h], "little") & 1] or [0])
                _GPU_DETAILS.append((name, int.from_bytes(props.raw[16:20], "little"), vram))
        finally:
            vk.vkDestroyInstance(instance, None)
    except (OSError, AttributeError, ValueError, TypeError):
        pass
    return _GPUS


def game_gpu(choice):
    """(name, video memory in bytes) of the card the game will use: the one picked, else the SDK's Auto pick (the
    first dedicated card, else the first); None without Vulkan. (007's, for the Play page.)"""
    vulkan_gpus()
    if not _GPU_DETAILS:
        return None
    picked = next((d for d in _GPU_DETAILS if d[0] == choice), None) if choice != "Auto" else None
    picked = picked or next((d for d in _GPU_DETAILS if d[1] == 2), _GPU_DETAILS[0])  # 2: a discrete GPU
    return picked[0], picked[2]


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
# 16:10 (user, 14 Dec, as Bourne's: laptops and the Steam Deck's 1280x800), experimental: the same --aspect_ratio,
# narrower than 16:9: a 1152 x 720 picture with the cameras' view narrowed to keep their height (src/fov.cpp).
SIXTEEN_TEN = ["1280×800 Steam Deck (experimental)", "1920×1200 (experimental)", "2560×1600 (experimental)"]
RES_FLAG = {"1080p": "1080p", "1440p": "1440p", "4K": "4k"}
RES_SIZE = {"Original (720p)": (1280, 720), "1080p": (1920, 1080), "1440p": (2560, 1440), "4K": (3840, 2160),
            ULTRAWIDE[0]: (2560, 1080), ULTRAWIDE[1]: (3440, 1440), ULTRAWIDE[2]: (3840, 1600),
            SIXTEEN_TEN[0]: (1280, 800), SIXTEEN_TEN[1]: (1920, 1200), SIXTEEN_TEN[2]: (2560, 1600)}
# Screen ratio (Display tab): which list the output resolution is chosen from. 16:10 between the two (14 Dec).
RATIOS = ["16:9", "16:10", "21:9"]
RATIO_RESOLUTIONS = {RATIOS[0]: RESOLUTIONS, RATIOS[1]: SIXTEEN_TEN, RATIOS[2]: ULTRAWIDE}


def is_ultrawide(resolution):
    """An output whose picture isn't 16:9 (ultrawide or 16:10): the game draws its shape (--aspect_ratio). The name
    is from when ultrawide was the only one."""
    return resolution in ULTRAWIDE or resolution in SIXTEEN_TEN


def ratio_of(resolution):
    """The screen ratio an output resolution belongs to."""
    return next((r for r, outs in RATIO_RESOLUTIONS.items() if resolution in outs), RATIOS[0])


def ratio_resolutions(ratio):
    """The output resolutions offered for a screen ratio."""
    return list(RATIO_RESOLUTIONS.get(ratio, RESOLUTIONS))


def resolution_labels(resolutions):
    """Short names on the selector: 720p .. 4K for 16:9, the size for an ultrawide or 16:10 one."""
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
    """Short names on the selector: 720p .. 2160p, "UW 1080p" for an ultrawide one (16:10's by their height)."""
    out = []
    for s in scales:
        width, height = s.split(" ")[0].split("×")
        wide = s not in SCALES and int(width) / int(height) > 2
        out.append(("UW " if wide else "") + f"{height}p")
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
# Where the achievement pop-up shows, in the order of the game's --popup_position (1 to 6; from 007, 24 Dec).
POPUP_POSITIONS = ["Top left", "Top", "Top right", "Bottom left", "Bottom", "Bottom right"]
# Input device (Controls tab; back in the launcher 6 Dec, user, after mouse look, keyboard prompts and the title
# menu's hold-to-quit were tested). Auto: a controller and the keyboard and mouse together (since 18 Dec, user, for
# 0.1.5; controller only until then); the prompts follow the one used last, a pad's matching its kind. The SDK merges
# every device into player 1 (shared_pads, on by default), so the keyboard doesn't take a pad's place.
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
# The control maps (Settings > Control maps; user, 14 Dec, as 007's): the 360 pad's layout (StrategyWiki "Controls", as
# src/kbm_binds.cpp has it) with the PlayStation names beside the Xbox ones, and the keys src/kbm_binds.cpp gives the
# keyboard and mouse (from the PC version's own, compiled/x360/settings/default_controls1.xmb).
PAD_MAP = [
    ("Left stick", "Left stick", "Move"),
    ("Right stick", "Right stick", "Look and aim"),
    ("RT", "R2", "Fire"),
    ("LT", "L2", "Aim"),
    ("RB", "R1", "Curve a bullet (hold, steer, let go)"),
    ("LB", "L1", "Switch weapon"),
    ("A", "Cross", "Cover / evade / confirm"),
    ("B", "Circle", "Melee / back"),
    ("X", "Square", "Reload"),
    ("Y", "Triangle", "Acrobatic move / human shield"),
    ("D-pad", "D-pad", "Menus"),
    ("Back", "Touch pad", "Objectives"),
    ("Start", "Options", "Pause"),
]
KBM_MAP = [
    ("W A S D", "Move"),
    ("Mouse", "Look and aim"),
    ("Left click", "Fire"),
    ("Right click", "Aim"),
    ("Shift", "Curve a bullet (hold, steer, let go)"),
    ("Tab", "Switch weapon"),
    ("Space / Enter", "Cover / evade / confirm"),
    ("E / Backspace", "Melee / back"),
    ("R", "Reload"),
    ("Q / F", "Acrobatic move / human shield"),
    ("Arrow keys", "Menus"),
    ("T", "Objectives"),
    ("Esc", "Pause"),
]
# Gameplay Enhancements the launcher can force on (src/cheats.cpp): the five the game applies in play, which are also the
# ones that disable achievements. The game's names; its other enhancements (characters, game modes, Cinematic Mode) are
# chosen in its own menus once unlocked.
CHEATS = {
    "cheat_health_improvement": ("Health Improvement", "Wesley can take a lot more damage before he dies."),
    "cheat_super_weapons": ("Super Weapons", "Every level starts with upgraded weapons. From the next level or "
                                             "checkpoint load."),
    "cheat_unlimited_ammo": ("Unlimited Ammo", "Firing never runs out of ammo."),
    "cheat_unlimited_adrenaline": ("Unlimited Adrenaline", "Adrenaline never runs out: curve bullets and use "
                                                           "bullet time as much as you like."),
    "cheat_one_shot_one_kill": ("One Shot One Kill", "Any shot that hits an enemy kills them."),
}
# Play as (Unlocks tab since 21 Dec; player request via the user, 18 Dec; src/player_character.cpp --player_character): the player
# units quick.bundle has that the game never picks (Sloan, Arana), and Spider (cheat16 in the game). Game's choice:
# the game's own (its character enhancements included).
PLAYER_CHARACTERS = ["game", "caroline", "airplanebodyguard", "brummel", "cathy", "cross", "crossKillerSuit", "immortal", "immortalbandaged", "immortalscarred", "janice", "henchman1", "pekwarski", "russian", "sloan", "arana", "spider", "swatleader", "swatleaderalt", "wesley", "wesleyKillerBody", "wesleyKillerSuit"]
# Arana is Spider (Spanish; user, 18 Dec): the boss's model (spiderGirl, beings_player_arana, unused). The game's own
# "Spider" skin (spider, beings_player_spider, cheat16) is an unused male variant based on concept art in the games files. (user, 18 Dec 17:50)
# Arana and Cathy borrow player_spider's unit with their own models (src/player_character.cpp, 18 Dec 18:10); Pekwarski
# and Caroline borrow player_bodyguard's, and the Immortal's unmasked / scarred heads player_immortal's (20 Dec).
PLAYER_CHARACTER_LABELS = ["Game's choice", "Alyse", "Bodyguard (Airplane)", "Brummel", "Cathy", "Cross", "Cross (Killer Suit)", "The Immortal", "The Immortal (Bandaged)", "The Immortal (Scarred)", "Janice", "Nightmare (Red Hood)", "Pekwarski", "The Russian", "Sloan", "The Spider (Araña)", "The Spider (Original)", "SWAT Leader", "SWAT Leader (FEAR)", "Wesley (Civilian)", "Wesley (Unmasked)", "Wesley (Killer Suit)"]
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
    "combat_music": True,  # the levels' combat music during fights (user request, 18 Dec; src/combat_music.cpp)
    # The native renderer's own brightness curve (wwof_app.h --brightness), on top of the game's slider: 100 = as
    # the game draws it.
    "brightness": 100,
    "fps": FPS[1],
    "vsync": "off",
    "fps_counter": "Off",
    "hide_achievements": "off",
    "popup_position": "Bottom right",
    "overlay_opacity": 75,
    # The act and game mode on the player's Discord profile (user, 14 Dec; src/discord_presence.cpp).
    "discord_presence": True,
    "test_updates": "-" in VERSION,  # offer test builds as updates; on from the start in a test build
    # Gameplay Enhancements (the game's cheat codes) always on (user, 14 Dec; src/cheats.cpp). Off by default.
    "cheat_health_improvement": False,
    "cheat_super_weapons": False,
    "cheat_unlimited_ammo": False,
    "cheat_unlimited_adrenaline": False,
    "cheat_one_shot_one_kill": False,
    "cheat_unlock_all": False,  # every enhancement unlocked in the game's menus (14 Dec 21:16)
    "player_character": "game",  # src/player_character.cpp, a PLAYER_CHARACTERS value (18 Dec)
    "skip_intro": "off",  # src/skip_intro.cpp: the four logo videos at start-up (11 Dec)
    "fov": "1.0",         # src/fov.cpp: field of view multiplier, a FOV_SCALES value
    "aim_zoom": "1.0",    # src/fov.cpp: aiming zoom kept, an AIM_ZOOMS value
    "full_res_lighting": False,  # src/frame_rate.cpp: 3D image and lighting at 1280x720, not 1120x640 (11 Dec)
    "motion_blur": True,  # src/skip_intro.cpp: off keeps the level setup from switching the blur effect on (12 Dec)
    "language": "English",
    "deadzone": 0,
    "vibration": True,
    # Gyro aiming (user, 14 Dec, from the 007 port; src/mouse_look.cpp, SDK patch 0043): on, only while aiming (left
    # trigger), speed in % (100: the view turns as far as the controller), invert up/down. PlayStation pads only.
    "gyro_enabled": False,
    "gyro_ads": False,
    "gyro_sensitivity": 100,
    "gyro_invert": False,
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
    """Numbers to compare: 'v0.1.0' -> (0, 1, 0, 1, 0). A build number after it is newer ('v0.1.0-1' -> (0, 1, 0, 1, 1)), a
    test build is older than the release it's for ('v0.1.8-test2' -> (0, 1, 8, 0, 2)). Anything else counts as 0."""
    tag = tag.strip().lstrip("vV")
    main, _, build = tag.partition("-")
    nums = []
    for part in main.split("."):
        digits = "".join(c for c in part if c.isdigit())
        nums.append(int(digits) if digits else 0)
    nums += [0] * (3 - len(nums))
    digits = "".join(c for c in build if c.isdigit())
    released = 0 if any(c.isalpha() for c in build) else 1
    return tuple(nums[:3]) + (released, int(digits) if digits else 0)


def newest_release(releases):
    """The newest published release in GitHub's list, test builds included, or None. Test builds (v0.1.7-test1) are
    pre-releases, and so is "sdk" (the SDK bundles): only version tags count. Drafts don't."""
    found = [r for r in releases if not r.get("draft") and re.fullmatch(r"v\d+(\.\d+)+(-.+)?", r.get("tag_name") or "")]
    return max(found, key=lambda r: version_key(r["tag_name"]), default=None)


def latest_release(tests=False, timeout=5):
    """(tag, page URL, WantedWeaponsOfFate.exe download URL or None) of the newest GitHub release, or None.
    tests: Game setup's "Offer test builds" (user, 22 Dec): test builds count too. Without it releases/latest, which
    leaves out pre-releases and drafts."""
    url = RELEASES_API.rsplit("/", 1)[0] + "?per_page=50" if tests else RELEASES_API
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": f"WantedWeaponsOfFatePC-launcher/{VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        if tests:
            data = newest_release(data)
            if data is None:
                return None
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
    for key, values in (("resolution", RESOLUTIONS + ULTRAWIDE + SIXTEEN_TEN), ("aa", AA), ("upscaling", UPSCALING),
                        ("texture_filtering", TEXTURE_FILTERING), ("fps", FPS), ("fps_counter", FPS_COUNTER),
                        ("popup_position", POPUP_POSITIONS), ("render_threads", RENDER_THREADS),
                        ("audio_buffer", AUDIO_BUFFER), ("speakers", SPEAKERS), ("input_device", INPUT_DEVICES),
                        ("display_mode", DISPLAY_MODES), ("fov", FOV_SCALES), ("vsync", VSYNC), ("skip_intro", OFF_ON), ("hide_achievements", OFF_ON),
                        ("aim_zoom", AIM_ZOOMS)):
        if s.get(key) not in values:
            s[key] = DEFAULTS[key]
    if not isinstance(s.get("gpu"), str):
        s["gpu"] = "Auto"
    s["render_scale"] = matching_scale(s["resolution"], s.get("render_scale") or SCALES[0])
    s["screen_ratio"] = ratio_of(s["resolution"])  # follows the saved output
    for key, lo, hi in (("brightness", 50, 200), ("overlay_opacity", 50, 100), ("deadzone", 0, 40), ("mouse_sensitivity", 10, 300),
                        ("curve_sensitivity", 25, 300), ("gyro_sensitivity", 50, 300),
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
        if DATA_DIR and not Path(info["exe"]).is_file():  # RecompLauncher moved the folder
            for key in ("exe", "game", "root"):
                info[key] = str(DATA_DIR / Path(info[key]).relative_to(info["root"] if key != "root" else info[key]))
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
    return DATA_DIR / "logs" if DATA_DIR else Path(info.get("root") or Path(info["exe"]).parent)


def user_data_dir(info) -> Path:
    """Where the game keeps its saves and achievements: a user_data_root set in wwof.toml, else the
    runtime's default, Documents\\wwof (Linux: ~/.local/share/wwof)."""
    if DATA_DIR:
        return DATA_DIR / "saves"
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
    files = [p for p in logs + game_tomls(info) + [Path(info.get("root") or root) / "install.log", SETTINGS_PATH,
                                               install_info_path()]
             if p.is_file()]
    crash = sorted(exe_logs.glob("crash-*.*"), key=lambda p: p.stat().st_mtime, reverse=True) if exe_logs.is_dir() else []
    if crash:
        stem = crash[0].stem  # crash-<pid>: the newest crash's .txt and .dmp
        files += [p for p in crash if p.stem == stem]
    desktop = root if DATA_DIR else desktop_dir()
    if not desktop.is_dir():
        desktop = Path.home()
    out = desktop / f"WantedWeaponsOfFate-report-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.name)
    return out


# Kept in the settings file but not a choice of the player's.
NOT_REPORTED = ("language", "launcher_language")


def changed_settings(s) -> list:
    """"name: value" for every launcher setting that isn't at its default, by its name in settings.json."""
    out = []
    for key, default in DEFAULTS.items():
        value = s.get(key, default)
        if value == default or key in NOT_REPORTED:
            continue
        out.append(f"{key}: {value}")
    return out


def report_text(info, s, screen, kept=()) -> str:
    """What a bug report needs, short enough to paste into one (user, 24 Dec): the versions, the PC, the settings that
    were changed and the end of the last log. In English whatever the launcher's language, and without anything
    personal (problem_report.py's clean). kept: "name = value" for settings the game takes from wwof.toml instead."""
    edition = install_edition(info)
    gpus = vulkan_gpus()
    used = game_gpu(s.get("gpu", "Auto"))
    card = f"{used[0]}, {used[1] / 2 ** 30:.0f} GB" if used else "no Vulkan graphics card found"
    others = [g for g in gpus if not used or g != used[0]]
    lines = [
        "Wanted: Weapons of Fate - problem report",
        f"Launcher {VERSION}, game built with {built_version(info)}",
        f"Disc: {edition.name} (media ID {edition.media_id})" if edition else "Disc: unknown",
        f"Game language: {game_language(s, info)}",
        f"System: {problem_report.system_name()}",
        f"PC: {hardware_summary()}",
        f"Graphics: {card}" + (f" (also: {', '.join(others)})" if others else ""),
        "Screen: {} x {}".format(*screen) + (f", {monitor_count()} screens" if monitor_count() > 1 else ""),
    ]
    mismatch = exe_mismatch(info)
    if mismatch:
        lines.append(f"The game program isn't this install's: found {mismatch[0] or 'an unmarked build'}, "
                     f"expected {mismatch[1]}")
    lines += ["", "Changed settings:"] + ([f"- {x}" for x in changed_settings(s)] or ["- none"])
    if kept:
        lines += ["", "Taken from wwof.toml instead of the launcher:"] + [f"- {x}" for x in kept]

    log = logs_dir(info) / "game.log"
    log = log if log.is_file() else None
    crashes = sorted((Path(info["exe"]).parent / "logs").glob("crash-*.txt"), key=lambda p: p.stat().st_mtime)
    # Only a crash of the session the log is from, not one from weeks ago.
    if crashes and (log is None or crashes[-1].stat().st_mtime > log.stat().st_mtime - 600):
        crash = [x[:problem_report.LINE_LENGTH] for x in problem_report.read_end(crashes[-1])[:40]]
        lines += ["", "Crash:", "```"] + crash + ["```"]
    if log is None:
        lines += ["", "No log: the game hasn't been started from the launcher yet."]
    else:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(log.stat().st_mtime))
        lines += ["", f"End of {log.name}, {when}:", "```"] + problem_report.log_head(log) + ["..."] + \
            problem_report.log_end(log) + ["```"]
    folders = [info.get("root"), info.get("exe"), Path(info["exe"]).parent, info.get("game"),
               user_data_dir(info), documents_dir(), desktop_dir(), LAUNCHER_HOME, Path.home(),
               s.get("last_source")]
    return problem_report.clean("\n".join(lines), folders) + "\n"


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
    args = ["--gpu_plugin", "native"]
    if DATA_DIR:
        args += ["--user_data_root", str(DATA_DIR / "saves"), "--cache_root", str(DATA_DIR / "cache")]
    return args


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
    c["discord_presence"] = bool(s.get("discord_presence", True))
    for key in list(CHEATS) + ["cheat_unlock_all"]:
        c[key] = bool(s.get(key, False))
    c["player_character"] = s.get("player_character") if s.get("player_character") in PLAYER_CHARACTERS else "game"
    counter = s.get("fps_counter", "Off")
    c["show_fps"] = counter != "Off"
    c["show_fps_detail"] = counter.startswith("Detailed")
    c["overlay_opacity"] = int(s.get("overlay_opacity", 75))
    c["popup_position"] = POPUP_POSITIONS.index(s.get("popup_position", "Bottom right")) + 1
    c["achievement_popups"] = s.get("hide_achievements") not in ("on", True)
    c["skip_intro"] = s.get("skip_intro") in ("on", True)
    c["speakers"] = SPEAKERS_CVAR.get(s.get("speakers"), "auto")
    c["dialogue_boost"] = bool(s.get("dialogue_boost"))
    c["background_mute"] = bool(s.get("background_mute", True))
    c["combat_music"] = bool(s.get("combat_music", True))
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
    kbm = device in ("Auto", "Keyboard and mouse")  # the keyboard and mouse are on with Auto too (18 Dec)
    c["pad_prompts"] = INPUT_PROMPTS.get(device, "auto")
    c["mnk_mode"] = kbm
    c["mnk_mouse"] = kbm
    c["mnk_sensitivity"] = int(s.get("mouse_sensitivity", 100)) / 100 if kbm else 1.0
    c["mouse_invert"] = bool(s.get("mouse_invert")) and kbm
    c["mouse_curve_range"] = round(400.0 * 100 / max(25, int(s.get("curve_sensitivity", 100)))) if kbm else 400
    # Gyro aiming: with Auto or a PlayStation controller (Xbox pads have no gyro); the SDK's pad_gyro turns the
    # sensor on. 1 always, 2 while aiming (the left trigger).
    gyro = 0
    if s.get("gyro_enabled") and device in ("Auto", "PlayStation controller"):
        gyro = 2 if s.get("gyro_ads") else 1
    c["pad_gyro"] = gyro != 0
    c["gyro_aim"] = gyro
    c["gyro_sensitivity"] = int(s.get("gyro_sensitivity", 100)) / 100
    c["gyro_invert"] = bool(s.get("gyro_invert", False))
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
    "overlay_opacity": ("overlay_opacity",),
    "hide_achievements": ("achievement_popups",),
    "popup_position": ("popup_position",),
    "skip_intro": ("skip_intro",),
    "discord_presence": ("discord_presence",),
    "cheat_health_improvement": ("cheat_health_improvement",),
    "cheat_super_weapons": ("cheat_super_weapons",),
    "cheat_unlimited_ammo": ("cheat_unlimited_ammo",),
    "cheat_unlimited_adrenaline": ("cheat_unlimited_adrenaline",),
    "cheat_one_shot_one_kill": ("cheat_one_shot_one_kill",),
    "cheat_unlock_all": ("cheat_unlock_all",),
    "player_character": ("player_character",),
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
    "combat_music": ("combat_music",),
    "deadzone": ("left_stick_deadzone_percentage", "right_stick_deadzone_percentage"),
    "vibration": ("vibration",),
    "input_device": ("pad_prompts", "mnk_mode", "mnk_mouse", "mnk_sensitivity", "mouse_invert", "mouse_curve_range",
                     "pad_gyro", "gyro_aim"),
    "mouse_sensitivity": ("mnk_sensitivity",),
    "mouse_invert": ("mouse_invert",),
    "curve_sensitivity": ("mouse_curve_range",),
    "gyro_enabled": ("pad_gyro", "gyro_aim"),
    "gyro_ads": ("gyro_aim",),
    "gyro_sensitivity": ("gyro_sensitivity",),
    "gyro_invert": ("gyro_invert",),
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
    return (DATA_DIR or user_data_dir(info)) / "cache" / "native"


# --------------------------------------------------------------------------
# UI
# --------------------------------------------------------------------------

SETTINGS_TABS = ("Game setup", "Display", "Graphics", "Audio", "Controls", "Control maps", "Unlocks", "Cheats")
NAV = ("Settings", "Saves", "Achievements", "Credits")
UPSCALING_LABELS = ["Bilinear", "FSR 1", "CAS"]
# The card beside a page's rows while no row with more to say is pointed at.
ABOUT = {
    "Game setup": ("Your install", "Saves and settings stay when you install again."),
    "Graphics": ("Original look", "The defaults keep the picture as the game drew it in 2009."),
    "Audio": ("Sound", "Changes are heard the next time the game starts."),
    "Controls": ("In the game", "The prompts show your keys, or a controller's buttons while you use one. Hold the back "
                                "key (E) on the title menu to quit. Every key is on the Control maps tab."),
    "Control maps": ("In the game", "The buttons on screen change with the device you use."),
    "Unlocks": ("Not saved to your profile", "Turn them off and the game is as it was, with only what you earned "
                                             "yourself unlocked."),
    "Cheats": ("Achievements", "The game's Gameplay Enhancements (its cheat codes), without entering a code. While any "
                               "of the five is on, achievements can't be earned, as in the game."),
    "Saves": ("Backups", "Back up before you import or restore. A copy is also made on its own before every import. "
                         "Double-click a save to open its folder."),
    "Achievements": ("Unlocked as you play", "Kept on this PC. They can't be earned while a cheat is on."),
    "Credits": ("Trademarks", "Wanted: Weapons of Fate is a trademark of its owners. This project is not "
                              "affiliated with or endorsed by Warner Bros. Interactive Entertainment, GRIN, "
                              "Universal Pictures or Microsoft."),
}


def screen_size(widget):
    """The main screen's own size in pixels, asked of Windows itself."""
    if IS_WINDOWS:
        import ctypes
        mode = ctypes.create_string_buffer(220)  # DEVMODEW: dmSize at 68, dmPelsWidth at 172, dmPelsHeight at 176
        ctypes.c_uint16.from_buffer(mode, 68).value = 220
        try:
            if ctypes.windll.user32.EnumDisplaySettingsW(None, -1, mode):  # -1: ENUM_CURRENT_SETTINGS
                w, h = (ctypes.c_uint32.from_buffer(mode, at).value for at in (172, 176))
                if w and h:
                    return w, h
        except (AttributeError, OSError):
            pass
    return widget.winfo_screenwidth(), widget.winfo_screenheight()


class Group:
    """Rows of a page that show and hide together. items: its rows, headings and remarks, and the groups in it."""

    def __init__(self, parent, page):
        self.frame = tk.Frame(parent.frame if parent else page.column.inner, bg=ui.BG)
        self.frame.columnconfigure(0, weight=1)
        self.page, self.parent, self.shown, self.items, self.next = page or self, parent, True, [], 0
        self.gridded = True
        if parent:
            parent.place(self.frame)
            parent.items.append(self)

    def place(self, widget, **kw):
        widget.grid(row=self.next, column=0, sticky="ew", **kw)
        self.next += 1
        return widget

    def walk(self, shown=True):
        """(item, whether its groups are shown) for everything in it."""
        shown = shown and self.shown
        for item in self.items:
            if isinstance(item, Group):
                yield from item.walk(shown)
            else:
                yield item, shown

    def lay_out(self):
        """Shows what's on (item.on) and hides the rest; a group with nothing on is hidden itself, as an emptied
        frame would keep its height. True when anything is on."""
        any_on = False
        for item in self.items:
            on = item.lay_out() if isinstance(item, Group) else item.on
            any_on = any_on or on
            show(item, on)
        return any_on


def show(item, on):
    if on != item.gridded:
        item.gridded = on
        item.frame.grid() if on else item.frame.grid_remove()


class Page(Group):
    """A page's rows, in a column of its own (Settings' tabs share one). keys: the settings on it."""

    def __init__(self, name, column):
        self.column, self.name, self.keys, self.section = column, name, [], None
        super().__init__(None, self)
        self.page = self


class SettingsView(ui.Shell):
    """The launcher's pages, in 007's layout of 24 Dec (launcher_ui.py)."""

    def __init__(self, master, info, on_reinstall, on_locate, on_redraw=None, settings=None, saved=None):
        super().__init__(master, tabs=True)
        self.info, self.on_reinstall, self.on_locate, self.on_redraw = info, on_reinstall, on_locate, on_redraw
        self.s = dict(settings) if settings else load_settings()
        self.vars = {}
        self.values, self.controls = {}, {}  # a choice's values and its selector (_set_values changes them)
        self.rows = {}  # each setting's row, for the changed dot and the "set in wwof.toml" note under it
        self.override_labels = {}
        self.pages, self.columns = {}, {}
        self.tip = None
        self.update = None  # (version, its page, its file) once there's a newer one
        self.saves = []
        self._ready = self._layout_pending = False
        self.s["language"] = game_language(self.s, info)
        self.needs_rebuild = version_key(built_version(info)) < version_key(GAME_VERSION)
        self.exe_mismatch = None if self.needs_rebuild else exe_mismatch(info)
        # The footer's resting status: "Reinstall needed" while the game is older than this launcher or isn't this
        # install's wwof.exe, else "Ready to play".
        self.idle_status = tr("Reinstall needed") if self.needs_rebuild or self.exe_mismatch else tr("Ready to play")
        self.status = tk.StringVar(value=self.idle_status)

        self._build_header()
        self._build_footer()
        if self.needs_rebuild:
            self._banner(tr("Your game was built with {built}; this launcher is {version}. Reinstall to rebuild "
                            "the game with this version's changes.", built=built_version(info), version=VERSION))
        # wwof.exe isn't the build this install made, e.g. copied in from an older install (Bourne's GitHub issue 24).
        if self.exe_mismatch:
            found, expected = self.exe_mismatch
            self._banner(tr("wwof.exe isn't the game this install built: it's {found}, the install is "
                            "{expected}. It may have been copied from another install. Reinstall to rebuild it.",
                            found=found or tr("an older build"), expected=expected))
        self._build_aside()
        for name in NAV:
            self.columns[name] = ui.Column(self)
        self._build_settings()
        for name in ("Saves", "Achievements"):
            self.pages[name] = Page(name, self.columns[name])
            self.pages[name].frame.grid(row=0, column=0, sticky="ew")
        self.achievements_note, self.achievement_images = "", []
        self._build_credits()

        self.check_updates(manual=False)
        self.check_achievements()
        self.refresh_last_save()
        # Again when the launcher comes back to the front, e.g. after a play session with it left open.
        top_level = self.winfo_toplevel()
        top_level.bind("<FocusIn>", lambda e: self._back_in_front() if e.widget is top_level else None, add="+")
        # A launcher setting clicked is written at the next Play, even if set back to the same value (TOUCHED). Added
        # after the window is built, so only the player's own changes (and what they cause) count. Every change is
        # saved half a second later.
        self._save_pending = None
        for key, var in self.vars.items():
            if key in LAUNCHER_CVARS:
                var.trace_add("write", lambda *_, k=key: self._touched(k))
            var.trace_add("write", lambda *_: (self._autosave(), self.lay_out_soon()))
        self._override_pending = False
        self.refresh_overrides()
        self.saved = saved if saved is not None else self._snapshot()
        # Opens at Game setup (user, 21 Dec); a redraw (the launcher language) comes back to where it was.
        opening, tab = self.s.pop("open_page", None), self.s.get("tab")
        self.tab = tab if opening and tab in SETTINGS_TABS else "Game setup"
        self._ready = True
        self.show_page(opening if opening in NAV else "Settings")

    # the window -----------------------------------------------------------
    def _build_header(self):
        nav = tk.Frame(self.header, bg=ui.BG)
        nav.pack(side="left", padx=ui.px((34, 0)))
        # Longer names (Spanish, French) in a smaller size, so they stay on one line.
        px = next((n for n in (23, 21, 19) if sum(ui.Font(self, font=ui.condensed(n)).measure(tr(x)) + 38
                                                  for x in NAV) <= 800), 17)
        self.nav = {}
        for name in NAV:
            self.nav[name] = ui.NavButton(nav, tr(name), lambda n=name: self.show_page(n), px)
            self.nav[name].pack(side="left", padx=ui.px((0, 4)))
        self.search = tk.StringVar()
        find = ui.Field(self.tabs, self.search, tr("Find a setting"), width=230, height=44, icon=True, face=ui.PANEL)
        find.pack(side="right")
        find.entry.bind("<Escape>", lambda _e: self.search.set(""))
        self.only_changed = False
        self.search.trace_add("write", lambda *_: self._searched())
        tabs = tk.Frame(self.tabs, bg=ui.BG)
        tabs.pack(side="left", fill="y")
        px, gap = next(((n, g) for n, g in ((15, 24), (15, 16), (14, 13), (13, 10))
                        if sum(ui.Font(self, font=ui.text(n, True)).measure(tr(x)) + 4 + g
                               for x in SETTINGS_TABS) <= 940), (12, 8))
        self.tab_buttons = {}
        for name in SETTINGS_TABS:
            self.tab_buttons[name] = ui.TabButton(tabs, tr(name), lambda n=name: self.show_tab(n), px)
            self.tab_buttons[name].pack(side="left", padx=ui.px((0, gap)))

    def _build_footer(self):
        """The version (it checks for updates), the status with the last save under it, and Play."""
        foot = self.footer
        ui.Button(foot, tr("Play"), self.play, style="accent", font=ui.condensed(26), height=56, padx=44,
                  play=True).pack(side="right", pady=ui.px(13))
        self.version_box = ui.VersionBox(foot, f"v{VERSION}", tr("Updates come from RecompLauncher")
                                         if UNDER_LAUNCHER else tr("Check for updates"), self._version_pressed)
        self.version_box.pack(side="left")
        middle = tk.Frame(foot, bg=ui.BG)
        middle.pack(side="left", fill="both", expand=True, padx=ui.px((22, 0)))
        inner = tk.Frame(middle, bg=ui.BG)
        inner.place(relx=0, rely=0.5, anchor="w", relwidth=1)
        line = tk.Frame(inner, bg=ui.BG)
        line.pack(fill="x")
        self.status_dot = tk.Canvas(line, width=ui.px(10), height=ui.px(10), bg=ui.BG, highlightthickness=0)
        self.status_dot.pack(side="left", padx=ui.px((0, 9)))
        self.status_label = tk.Label(line, textvariable=self.status, font=ui.text(15, True), fg=ui.FG, bg=ui.BG,
                                     anchor="w", justify="left")
        self.status_label.pack(side="left")
        if self.needs_rebuild or self.exe_mismatch:
            ui.link(line, tr("Reinstall now"), self.on_reinstall, font=ui.text(14)).pack(side="left", padx=ui.px((14, 0)))
        self.summary = tk.Label(inner, font=ui.text(13), fg=ui.DIM, bg=ui.BG, anchor="w")
        self.summary.pack(fill="x", pady=ui.px((1, 0)))
        self.foot_middle, self.last_save_text = middle, ""
        self.status.trace_add("write", lambda *_: self.show_status())

    def show_status(self):
        try:
            words = self.status.get()
            self.status_dot.delete("all")
            self.status_dot.create_oval(0, 0, ui.px(9), ui.px(9), width=0, fill=ui.WARN if words == tr("Reinstall needed") else
                                        ui.GREEN if words == self.idle_status else ui.ACCENT)
            room = max(ui.px(260), self.foot_middle.winfo_width() - ui.px(24))
            resting = words == self.idle_status
            # A long message wraps, in place of the line under it.
            long = not resting and tkfont.Font(self, font=ui.text(15, True)).measure(words) > room
            self.status_label.configure(font=ui.text(13 if long else 15, True), wraplength=room if long else 0)
            if long:
                self.summary.pack_forget()
            else:
                self.summary.pack(fill="x", pady=ui.px((1, 0)))
                font = tkfont.Font(self, font=ui.text(13))
                self.summary.configure(text=ui.shorten(" ".join(x for x in (self._sizes(), self.last_save_text) if x),
                                                       font, room))
        except tk.TclError:
            pass

    def _picture(self):
        """(the render resolution, the output resolution, whether they have the same lines) as the Display tab names
        them."""
        resolution, scale = self.vars["resolution"].get(), self.vars["render_scale"].get()
        lines = int(scale.split(" ")[0].split("×")[1])
        return f"{lines}p", resolution_labels([resolution])[0], lines == RES_SIZE[resolution][1]

    def _sizes(self):
        render, output, same = self._picture()
        rate = self.vars["fps"].get()
        if rate == FPS[-1]:
            return tr("{output}, uncapped.", output=output) if same else \
                tr("{render} to {output}, uncapped.", render=render, output=output)
        fps = rate.split()[0]
        return tr("{output}, {fps} FPS.", output=output, fps=fps) if same else \
            tr("{render} to {output}, {fps} FPS.", render=render, output=output, fps=fps)

    def _banner(self, words):
        """A gold box over the page for something the player should fix (rebuild, the wrong wwof.exe)."""
        box = tk.Frame(self.banners, bg=ui.ACCENT)
        box.pack(fill="x", pady=ui.px((14, 0)))
        ui.Button(box, tr("Reinstall now"), self.on_reinstall, bg=ui.ACCENT).pack(side="right", padx=ui.px(10), pady=ui.px(8))
        ui.wrapped(box, words, ui.text(13, True), ui.ON_ACCENT, ui.ACCENT, ui.px(960)).pack(side="left", padx=ui.px(16), pady=ui.px(8))

    def _build_aside(self):
        """The cards beside the rows: an update, this PC, the last save, what the pointed row is about; under them
        Show changed and Reset."""
        self.update_card = ui.Card(self.aside, edge=ui.ACCENT)
        self.pc_card = ui.Card(self.aside, tr("This PC"))
        self.save_card = ui.Card(self.aside, tr("Last save"))
        self.tip_card = ui.Card(self.aside)
        self.tip_text = self.tip_card.paragraph("")
        self.tools = tk.Frame(self.aside, bg=ui.BG)
        self.changed_button = ui.Button(self.tools, "", self._flip_changed, style="card", font=ui.text(14, True))
        self.changed_button.pack(side="left")
        self.reset_button = ui.Button(self.tools, "", self.reset_tab, style="bare", font=ui.text(14, True), padx=12)
        self.reset_button.pack(side="left", padx=ui.px((6, 0)))
        self.saved_note = ui.wrapped(self.aside, tr("Saved as you change them. Used the next time the game starts."),
                                     ui.text(13), ui.DIM, ui.BG, ui.px(ui.ASIDE_WIDTH))
        self._tip_heights = {}

    def _pc_lines(self):
        found = game_gpu(self.vars["gpu"].get() if "gpu" in self.vars else self.s.get("gpu", "Auto"))
        card = re.sub(r"^(NVIDIA GeForce|NVIDIA|AMD Radeon(?=\(TM\))|AMD) ", "", found[0]) if found else \
            tr("No Vulkan graphics card found")
        self.pc_card.lines((
            (tr("Graphics card"), card),
            (tr("Display", "monitor"), "{} × {}".format(*screen_size(self))),
            (tr("Game build"), f"{built_version(self.info)}, {tr(game_language(self.s, self.info))}")))

    def _tip_height(self, name):
        """The tallest the page's explanation gets, so the card keeps one height while the mouse moves over rows."""
        if name not in self._tip_heights:
            page = self.pages.get(name)
            probe = ui.wrapped(self, "", ui.text(13), ui.DIM, ui.BG, self.tip_card.inside)
            tallest = 0
            texts = [self._about(name)[1]] + ([i.more for i, _ in page.walk() if getattr(i, "more", "")] if page else [])
            for words in texts:
                probe.configure(text=words)
                tallest = max(tallest, probe.winfo_reqheight())
            probe.destroy()
            self._tip_heights[name] = max(ui.px(116), tallest + ui.px(62))
        return self._tip_heights[name]

    def _about(self, name):
        if name == "Display":
            render, output, same = self._picture()
            scaling = tr_label(dict(zip(UPSCALING, UPSCALING_LABELS)).get(
                self.vars["upscaling"].get() if "upscaling" in self.vars else UPSCALING[0]))
            return tr("Playing at {render}", render=render), \
                tr("The game draws at {render} and the picture is shown at {output}, one to one.", render=render,
                   output=output) if same else \
                tr("The game draws at {render} and the picture is shown at {output}, scaled with {scaling}.",
                   render=render, output=output, scaling=scaling)
        title, words = ABOUT[name]
        return tr(title), tr(words)

    def show_aside(self):
        if not self.aside.winfo_exists():  # the mouse was on a row while the launcher was drawn again
            return
        settings = self.page_name == "Settings"
        name = self.tab if settings else self.page_name
        tip = self.tip if self.tip is not None and self.tip.on and self.tip.more else None
        title, words = (tip.title, tip.more) if tip else self._about(name)
        self.tip_card.title.configure(text=title)
        self.tip_text.configure(text=words)
        self.tip_card.at_least = self._tip_height(tip.page.name if tip else name)
        self.tip_card.fit()
        # In this order, as many as the window has the height for: the update and the explanation always, This PC
        # next, then the last save.
        self.update_idletasks()
        room = self.aside.winfo_height() - int(self.tip_card["height"])
        room -= ui.px(100 if settings and self.tab != "Control maps" else 0)
        cards = []
        if self.update:
            cards.append(self.update_card)
            room -= self.update_card.needed() + ui.px(12)
        for card, wanted in ((self.pc_card, settings and self.tab in ("Game setup", "Display", "Graphics")),
                             (self.save_card, bool(self.saves) and (name in ("Saves", "Game setup")))):
            if wanted:
                room -= card.needed() + ui.px(12)
                if room >= 0:
                    cards.append(card)
        wanted = cards + [self.tip_card] + ([self.tools] if settings else []) + \
            ([self.saved_note] if settings and self.tab != "Control maps" else [])
        if wanted != getattr(self, "_aside_now", None):
            for child in self.aside.winfo_children():
                child.pack_forget()
            for child in wanted:
                child.pack(anchor="w", pady=ui.px((0, 12)))
            self._aside_now = wanted

    def sized(self):
        """The window changed size: every row wraps in its new room."""
        for page in self.pages.values():
            for item, _ in page.walk():
                if item.row:
                    item.row.fit(self.list_width)
                elif item.remark:
                    item.frame.configure(wraplength=self.list_width)
        self.show_status()
        self.show_aside()

    # pages ----------------------------------------------------------------
    def show_page(self, name):
        """Opens a page of the header."""
        self.page_name = name
        for n, button in self.nav.items():
            button.set(on=n == name)
        if name == "Settings":
            self.tabs.master.pack(side="top", fill="x", after=self.header.master)
        else:
            self.tabs.master.pack_forget()
        if name == "Saves":
            self.refresh_saves()
        elif name == "Achievements":
            self.refresh_achievements()
        self.tip = None
        self.show_column(self.columns[name])
        self.lay_out()

    def show_tab(self, name):
        self.tab = self.s["tab"] = name
        self.only_changed = False
        self.tip = None
        if self.search.get():
            self.search.set("")
        self.columns["Settings"].top()
        if self.page_name != "Settings":
            self.show_page("Settings")
        else:
            self.lay_out()

    def _searched(self):
        self.only_changed = False
        self.columns["Settings"].top()
        self.lay_out()

    def _flip_changed(self):
        on = not self.only_changed
        if self.search.get():
            self.search.set("")
        self.only_changed = on
        self.columns["Settings"].top()
        self.lay_out()

    def lay_out_soon(self):
        """After a setting changed: once, however many changed together."""
        if not self._layout_pending:
            self._layout_pending = True
            self.after_idle(self.lay_out)

    def _is_changed(self, key):
        if key not in self.vars or key not in DEFAULTS:
            return False
        try:
            return self.vars[key].get() != DEFAULTS[key]
        except (tk.TclError, ValueError):
            return False

    def lay_out(self):
        """Which rows show: the open tab's, or on a search (or Show changed) every tab's that match; each tab's name
        goes before its headings then. Also the title, the dots, the counts and the cards."""
        self._layout_pending = False
        if not self._ready or not self.winfo_exists():
            return
        words = self.search.get().lower().split()
        finding = bool(words) or self.only_changed
        found = changed_count = 0
        for name, page in self.pages.items():
            tab = name in SETTINGS_TABS
            filtered = tab and finding
            sections = {}
            for item, shown in page.walk():
                if item.row:
                    changed = item.key is not None and self._is_changed(item.key)
                    item.row.set_changed(changed)
                    if tab and shown and changed:
                        changed_count += 1
                    item.on = shown and (not filtered or (changed if self.only_changed else
                                                          all(w in item.text for w in words)))
                    if item.on:
                        found += filtered
                        sections[id(item.section)] = True
                elif item.remark or item.other:
                    item.on = shown and not filtered
            for item, shown in page.walk():
                if item.heading:
                    item.on = shown and id(item) in sections
                    item.frame.configure(text=f"{tr(name)} · {item.title}" if filtered else item.title)
            on = page.lay_out()
            if tab:
                show(page, on and (finding or name == self.tab))
        for name, button in self.tab_buttons.items():
            button.set(on=name == self.tab and not finding)
        show(self.nothing, finding and not found)
        self.note.configure(text="")
        if self.page_name != "Settings":
            title = tr(self.page_name)
            if self.page_name == "Achievements":
                self.note.configure(text=self.achievements_note)
        elif words:
            title = tr("Results for “{query}”", query=self.search.get().strip())
        elif self.only_changed:
            title = tr("Changed settings")
        elif self.tab == "Display":
            render, output, same = self._picture()
            title = tr("{render} picture, shown at full size", render=render) if same else \
                tr("{render} picture, scaled to {output}", render=render, output=output)
        else:
            title = tr(self.tab)
        self.title.configure(text=title)
        self.changed_button.on = self.only_changed
        self.changed_button.set_text(tr("Show all") if self.only_changed else
                                     tr("Show changed ({n})", n=changed_count))
        self.reset_button.set_text(tr("Reset {tab}", tab=tr(self.tab)))
        if self.changed_button.w + 6 + self.reset_button.w > ui.ASIDE_WIDTH:  # longer in some languages
            self.reset_button.set_text(tr("Reset tab"))
        if self.tab == "Control maps" or finding:
            self.reset_button.pack_forget()
        else:
            self.reset_button.pack(side="left", padx=ui.px((6, 0)))
        self.show_status()
        self.show_aside()

    def point(self, item):
        """The mouse or the keyboard on a row: the card at the right explains it."""
        if item is not self.tip:
            self.tip = item
            self.show_aside()

    # rows -----------------------------------------------------------------
    def _item(self, group, frame, **kw):
        item = types.SimpleNamespace(frame=frame, row=None, key=None, title="", more="", text="", on=True, gridded=True,
                                     heading=False, remark=False, other=False, section=group.page.section,
                                     page=group.page)
        item.__dict__.update(kw)
        group.items.append(item)
        return item

    def _group(self, parent):
        return Group(parent, parent.page)

    def _group_when(self, parent, key, test):
        """A block of rows shown only while a setting (one that has its row already) passes the test."""
        group = self._group(parent)

        def check(*_):
            group.shown = bool(test(self.vars[key].get()))
        self.vars[key].trace_add("write", check)
        check()
        return group

    def _section(self, group, words):
        label = ui.heading(group.frame, tr(words))
        group.place(label, pady=ui.px((4 if group.next == 0 and group is group.page else 14, 2)))
        item = self._item(group, label, heading=True, title=tr(words), text=f"{tr(words)} {words}".lower())
        group.page.section = item
        return item

    def _remark(self, group, words):
        label = ui.wrapped(group.frame, words, ui.text(13), ui.DIM, ui.BG, self.list_width)
        group.place(label, pady=ui.px((10, 4)))
        self._item(group, label, remark=True)

    def _row(self, group, name, hint=None, more=None, key=None, height=ui.ROW_HEIGHT, context=None):
        """A setting's row: its name, a short line under it, its control at the right (row.ctl). more: what the card
        at the right says while the row is pointed at."""
        title = tr(name, context)
        row = ui.Row(group.frame, title, tr(hint) if hint else "", height)
        group.place(row.frame)
        words = [name, title, hint, tr(hint) if hint else "", getattr(more, "english", more), tr(more) if more else ""]
        if group.page.section is not None:  # "gyro sensitivity" finds it under Gyro aiming
            words.append(group.page.section.text)
        item = self._item(group, row.frame, row=row, key=key, title=title, more=tr(more) if more else "",
                          text=" ".join(str(getattr(w, "english", w)) + " " + str(w) for w in words if w).lower())
        row.item = item
        row.frame.bind("<Enter>", lambda _e: self.point(item))
        if key:
            self.rows[key] = row
            group.page.keys.append(key)
        return row

    def _choice(self, group, key, name, values, labels=None, hint=None, more=None, context=None):
        """A row choosing one of a few values. labels: shorter words than the saved values (which stay as they were,
        so existing settings keep working)."""
        values = self.values[key] = list(values)
        v = self.vars[key] = tk.StringVar(value=self.s[key] if self.s[key] in values else DEFAULTS[key])
        row = self._row(group, name, hint, more, key, context=context)
        control = self.controls[key] = ui.Selector(
            row.ctl, [tr_label(x) for x in (labels or values)],
            lambda: values.index(v.get()) if v.get() in values else 0, lambda i: v.set(values[i]), v)
        self._put(row, control)

    def _set_values(self, key, values, labels):
        """Another list for a choice (the resolutions, which follow the screen ratio)."""
        if values != self.values[key]:
            self.values[key][:] = values
            self.controls[key].set_labels([tr_label(x) for x in labels])

    def _toggle(self, group, key, name, hint=None, more=None, invert=False):
        """On or off, as a choice of the two . invert: stored the other way round."""
        v = self.vars[key] = tk.BooleanVar(value=self.s[key])
        row = self._row(group, name, hint, more, key)
        self._put(row, ui.Selector(row.ctl, [tr("Off"), tr("On")], lambda: int(bool(v.get()) != invert),
                                   lambda i: v.set(bool(i) != invert), v))

    def _slider(self, group, key, name, lo, hi, step, unit, hint=None, more=None):
        v = self.vars[key] = tk.IntVar(value=int(self.s[key]))
        row = self._row(group, name, hint, more, key)
        self._put(row, ui.Slider(row.ctl, v, lo, hi, step, unit))

    def _put(self, row, control):
        control.pack()
        for widget in (control, *control.winfo_children()):
            widget.bind("<FocusIn>", lambda _e: self.point(row.item), add="+")

    def _settings_page(self, name):
        page = self.pages[name] = Page(name, self.columns["Settings"])
        page.frame.grid(row=len(self.pages), column=0, sticky="ew")
        return page

    def _build_settings(self):
        info = self.info
        nothing = ui.wrapped(self.columns["Settings"].inner, tr("Nothing found. Try another word."), ui.text(15), ui.DIM,
                             ui.BG, ui.px(700))
        nothing.grid(row=0, column=0, sticky="ew", pady=ui.px(16))
        self.nothing = types.SimpleNamespace(frame=nothing, gridded=True)

        # Game setup ----------------------------------------------------------
        page = self._settings_page("Game setup")
        self._section(page, "Install")
        row = self._row(page, "Install location", more="Install again builds the game again from your disc image or "
                        "extracted folder, after a problem or for another disc. Locate install uses a game already "
                        "installed somewhere else, such as after moving it.")
        row.buttons((tr("Install again"), self.on_reinstall), (tr("Locate install"), self.on_locate))
        row.set_hint(str(info["game"]) + install_summary(self.s, info), ui.DIM)
        row.hint.configure(cursor="hand2")
        row.hint.bind("<Button-1>", lambda _e: self._open_folder(Path(self.info["game"])))
        self._section(page, "Game")
        self._choice(page, "skip_intro", "Skip intro videos", OFF_ON, ["Off", "On"], hint="The logo videos at start-up.",
                     more="Skips the Universal, Warner Bros., Top Cow and GRIN logos when the game starts. The short "
                          "legal screen still shows while the game loads.")
        self._choice(page, "hide_achievements", "Achievement pop-ups", ["on", "off"], ["Off", "On"],
                     hint="Shown when you unlock one.")
        self._choice(self._group_when(page, "hide_achievements", lambda hidden: hidden != "on"), "popup_position",
                     "Pop-up position", POPUP_POSITIONS, hint="Where on the screen it shows.",
                     more="At the bottom it can cover subtitles for a moment.")
        self._toggle(page, "discord_presence", "Discord activity", "Your profile shows what you're playing.",
                     "While Discord is running, your profile shows the act you're playing and the game mode.")
        row = self._row(page, "Shader cache", "Kept so later starts are quicker.",
                        "Clearing makes the next start build it again, a few seconds longer.")
        row.buttons((tr("Clear"), self.clear_shader_cache))
        row = self._row(page, "Game settings file", "Settings changed in the game are kept.",
                        "A setting changed in wwof.toml or in the game's debug menu is kept until you change it here. "
                        "This puts all of the launcher's settings back at the next start.")
        row.buttons((tr("Use the launcher's"), self.use_launcher_settings))
        self._section(page, "Launcher")
        choices = launcher_choices(self.s, info)
        if len(choices) > 1:  # the game's language, or English when the game isn't in English
            row = self._row(page, "Launcher language", "This window only. The game keeps its own.")
            self._put(row, ui.Selector(row.ctl, [launcher_text.NATIVE_NAMES.get(c, c) for c in choices],
                                       lambda: choices.index(launcher_language(self.s, info)),
                                       lambda i: self._launcher_language(choices[i])))
        self._toggle(page, "close_on_play", "Close launcher when the game starts")
        if not UNDER_LAUNCHER:
            self._toggle(page, "test_updates", "Offer test builds", "Early versions with new fixes to try.",
                         "Also offers test builds as updates: early versions with new fixes to try before everyone gets "
                         "them. They can have new problems. Full releases are still offered.")
            self.vars["test_updates"].trace_add("write", lambda *_: self._test_updates_changed())
        if launcher_text.language() != "en":
            self._remark(page, tr("Translated by AI, not yet checked by native speakers."))
        self._section(page, "Help")
        row = self._row(page, "Logs", "What happened, if the game misbehaves.")
        row.buttons((tr("Open logs"), self.open_logs))
        row = self._row(page, "Report a problem", "Copy the report into your message, or attach the crash report.",
                        "Copy report has your version, PC, changed settings and the end of the last log. Folders, "
                        "names and network addresses are taken out. Save crash report puts the full logs and any crash "
                        "dump in one file on your desktop; that one isn't cleaned.")
        row.buttons((tr("Copy report"), self.copy_report), (tr("Save crash report"), self.crash_report))
        self._toggle(page, "detailed_logs", "Detailed logs", "Only when a developer asks for them.",
                     "The renderer's status lines every 10 seconds instead of every minute. Turn on when a developer "
                     "asks for logs. Each start begins a new log; the one before is kept as game.previous.log.")

        # Display -------------------------------------------------------------
        page = self._settings_page("Display")
        self._section(page, "Window")
        self._choice(page, "display_mode", "Display mode", DISPLAY_MODES, hint="Borderless is quick to Alt+Tab out of.",
                     more="Fullscreen switches your screen to the output resolution: the screen may go black for a "
                          "moment at the start and on Alt+Tab. Borderless covers the screen and keeps your desktop's "
                          "resolution: quick to Alt+Tab out of. Windowed plays in a window the size of the output "
                          "resolution.")
        # The screen (the SDK's monitor): shown when Windows has more than one, or one was picked before. 1 isn't
        # offered: the SDK's 1 is the primary screen, as 0 is.
        screens = monitor_count()
        saved_screen = int(self.s.get("monitor", "0"))
        if screens > 1 or saved_screen > 1:
            values = ["0"] + [str(n) for n in range(2, max(screens, saved_screen) + 1)]
            labels = [tr("Main")] + [tr("Display {n}", n=n) for n in values[1:]]
            self._choice(page, "monitor", "Display", values, labels, hint="The display the game opens on.",
                         context="monitor",
                         more="The display the game opens on, in Windows' order (Settings > System > Display numbers "
                              "them).")
        # Screen ratio, then the output resolutions of that shape (_display_changed keeps them together).
        self._choice(page, "screen_ratio", "Screen ratio", RATIOS, hint="Your screen's shape.",
                     more="16:10 and 21:9 (ultrawide) are experimental: the game draws a picture of that shape with the "
                          "view narrowed or widened to match, and the menus and HUD spread to its edges.")
        outputs = ratio_resolutions(self.s["screen_ratio"])
        self._choice(page, "resolution", "Output resolution", outputs, resolution_labels(outputs),
                     hint="The size of the picture on your screen.")
        self._choice(page, "vsync", "V-sync", VSYNC, ["Off", "On"], hint="Stops tearing.",
                     more="Off can smooth heavy scenes, with some tearing.")
        self._section(page, "Picture")
        scales = render_scales(self.s["resolution"])
        self._choice(page, "render_scale", "Render resolution", scales, render_labels(scales),
                     hint="What the renderer draws the game at.",
                     more="The game draws at 720p; the render resolution is what the native renderer draws it "
                          "at. Output resolution is the size of the picture on your screen.")
        self._choice(page, "aa", "Anti-aliasing", AA, hint="Smooths jagged edges.",
                     more="SMAA is the sharper of the two. FXAA is lighter and a little softer.")
        if IS_WINDOWS:  # the Linux SDK is built without FidelityFX (tools/build_sdk.sh)
            self._choice(page, "upscaling", "Upscaling", UPSCALING, UPSCALING_LABELS,
                         hint="How the picture is scaled to your screen.",
                         more="How the picture is scaled to your screen. FSR 1 upscales with sharper edges than "
                              "bilinear: best with a render resolution below the output (e.g. 1440p on a 4K screen).")
        # Field of view (src/fov.cpp) and aiming zoom (--aim_zoom).
        self._choice(page, "fov", "Field of view", FOV_SCALES, ["Original", "+10%", "+20%", "+30%", "+40%"],
                     hint="How much of the scene you see.",
                     more="Widens every camera's view: more of the scene on screen, things a little smaller. Aiming "
                          "and cutscenes widen too, in proportion.")
        self._choice(page, "aim_zoom", "Aiming zoom", AIM_ZOOMS, ["None", "50%", "75%", "Original", "125%", "150%"],
                     hint="How far the view zooms in while you aim.",
                     more="How far the view zooms in while you aim: Original is the game's, None keeps the normal "
                          "view, 150% zooms in further.")
        for key in ("resolution", "screen_ratio"):
            self.vars[key].trace_add("write", lambda *_: self._display_changed())
        self._section(page, "Frame rate")
        self._choice(page, "fps", "Frame rate", FPS, ["30", "60", "90", "120", "Uncapped"], hint="60 is the original.",
                     more="60 is the original. 90, 120 and uncapped are new: report anything that runs too fast or too "
                          "slow. With V-sync on, the frame rate stays at or below your screen's refresh rate.")
        self._section(page, "Overlays")
        self._choice(page, "fps_counter", "FPS counter", FPS_COUNTER, ["Off", "FPS", "Detailed"],
                     hint="Shown in the top left corner.",
                     more="Detailed adds frame times, GPU, CPU, memory, resolutions and scaling in a box.")
        self._slider(self._group_when(page, "fps_counter", lambda shown: shown == FPS_COUNTER[2]), "overlay_opacity",
                     "Box opacity", 50, 100, 5, "%", "How solid the box behind the numbers is.")

        # Graphics ------------------------------------------------------------
        page = self._settings_page("Graphics")
        self._section(page, "Picture")
        self._slider(page, "brightness", "Brightness", 50, 200, 5, "%", "Black and white stay as they are.",
                     "On top of the game's own brightness setting (Options in the game). Black and white stay as "
                     "they are.")
        self._choice(page, "texture_filtering", "Texture filtering", TEXTURE_FILTERING,
                     ["Original", "4x", "8x", "16x"], hint="Sharper floors and walls at an angle.",
                     more="Keeps floors and walls sharp at an angle. The HUD and text keep the game's own filtering.")
        self._toggle(page, "full_res_lighting", "Full-resolution lighting", "Sharper, a little slower.",
                     "The game draws its 3D scene and lighting at 1120x640 and stretches it to 720p. On: the full "
                     "1280x720 (sharper, a little slower), multiplied by the render resolution as before.")
        self._toggle(page, "motion_blur", "Motion blur", "The game's blur on fast movement.",
                     "The game's blur on fast movement. Off for a sharper picture while things move. Depth of field "
                     "isn't adjustable yet.")
        self._section(page, "Performance")
        self._choice(page, "render_threads", "Render threads", RENDER_THREADS, ["Auto", "1", "2", "3", "4"],
                     hint="Auto picks for your PC.",
                     more=tr("2 records the drawing on a second thread: faster in busy scenes. 3 also copies textures "
                             "on a third thread, for fewer hitches when areas load. 4 also copies the game's changing "
                             "data on a fourth. Auto picks {n} on this PC. Go back to 1 if the picture flickers or "
                             "objects go missing.", n=auto_render_threads()))
        # The graphics card (the SDK's vulkan_device), saved by name. Shown whenever Vulkan lists a card, or a card was
        # picked before.
        gpus = vulkan_gpus()
        if gpus or self.s.get("gpu", "Auto") != "Auto":
            values = ["Auto"] + [g for g in gpus if g]
            if self.s.get("gpu") not in values:
                values.append(self.s["gpu"])  # a card that isn't there now: kept, and Auto is used
            self._choice(page, "gpu", "Graphics card", values, [tr("Auto")] + values[1:],
                         hint="The one the game runs on.",
                         more="Auto uses a dedicated graphics card before a built-in one. Pick one if the game starts "
                              "on the wrong card (laptops with two).")
            self.vars["gpu"].trace_add("write", lambda *_: self._pc_lines())
        self._pc_lines()

        # Audio ---------------------------------------------------------------
        # No game language setting: the disc decides it, or on a multi-language disc the choice made in the
        # installer (a reinstall changes it). User, 4 Dec.
        page = self._settings_page("Audio")
        self._section(page, "Output")
        self._choice(page, "speakers", "Speaker setup", SPEAKERS, hint="Auto follows Windows.",
                     more="Auto follows Windows: 5.1 when your sound device is set up for surround, otherwise stereo. "
                          "Stereo always mixes down to two speakers. Headphones does the same with the sounds from "
                          "behind you quieter.")
        self._choice(page, "audio_buffer", "Audio buffer", AUDIO_BUFFER, hint="Raise if the sound crackles.",
                     more="Raise if the sound crackles or cuts out: the game gets more time to prepare its sound. "
                          "Each step adds a little delay (Normal about 40 ms, Large 85 ms, Largest 170 ms).")
        self._section(page, "Mix")
        self._toggle(page, "dialogue_boost", "Dialogue boost", "Speech clearer over gunfire and music.",
                     "Speech clearer over gunfire and music: voices stay as loud, everything else goes a little "
                     "quieter.")
        self._toggle(page, "background_mute", "Mute in the background", "No sound while you're in another window.",
                     "No sound while you're in another window (Alt+Tab); it comes back when you return to the game.")
        self._toggle(page, "combat_music", "Combat music", "The music that takes over during fights.",
                     "Off: the level's own music keeps playing through fights.")

        # Controls ------------------------------------------------------------
        page = self._settings_page("Controls")
        self._section(page, "Input")
        self._choice(page, "input_device", "Input device", INPUT_DEVICES, hint="The buttons on screen follow it.",
                     more="Auto plays with a controller or the keyboard and mouse: the buttons on screen follow the "
                          "one you used last, Xbox or PlayStation to match your controller.")
        # Only the chosen device's settings are shown; Auto has both (18 Dec).
        pad = self._group_when(page, "input_device", lambda device: device != "Keyboard and mouse")
        self._section(pad, "Controller")
        self._slider(pad, "deadzone", "Extra stick dead zone", 0, 40, 1, "%", "On top of the game's own.",
                     "On top of the game's own; raise it if the camera or Wesley drifts on his own. 0: the game's "
                     "alone.")
        self._toggle(pad, "vibration", "Controller vibration")
        # Gyro aiming: not with an Xbox controller picked: those have no gyro. Its other settings show only while on.
        gyro = self._group_when(pad, "input_device", lambda device: device != "Xbox controller")
        self._section(gyro, "Gyro aiming")
        self._toggle(gyro, "gyro_enabled", "Gyro aiming", "DualShock 4 and DualSense only.",
                     "Aim by turning the controller: a DualShock 4 or DualSense (Xbox controllers have no gyro). If "
                     "Steam is running, turn Steam Input off for the game, or Steam keeps the gyro.")
        more = self._group_when(gyro, "gyro_enabled", bool)
        self._toggle(more, "gyro_ads", "Only while aiming", "The gyro turns the view only while L2 is held.")
        self._slider(more, "gyro_sensitivity", "Gyro sensitivity", 50, 300, 10, "%",
                     "100 turns the view as far as the controller turns.")
        self._toggle(more, "gyro_invert", "Invert gyro up/down")
        kbm = self._group_when(page, "input_device", lambda device: device in ("Auto", "Keyboard and mouse"))
        self._section(kbm, "Keyboard and mouse")
        self._slider(kbm, "mouse_sensitivity", "Mouse sensitivity", 10, 300, 5, "%",
                     "How fast the camera turns with the mouse. 100 is the default.")
        self._toggle(kbm, "mouse_invert", "Invert mouse up/down")
        self._slider(kbm, "curve_sensitivity", "Curve sensitivity", 25, 300, 5, "%",
                     "How far the mouse bends a curved bullet.",
                     "How far the mouse bends a curved bullet while you hold Shift: higher bends it with less "
                     "movement. 100 is the default.")

        # Control maps: the controller's with both makers' names, and the keyboard's.
        page = self._settings_page("Control maps")
        maps = page.place(tk.Frame(page.frame, bg=ui.BG))
        for column in (0, 1):
            maps.columnconfigure(column, weight=1, uniform="maps")
        self._control_map(maps, 0, "Controller", [((xbox, ps), does) for xbox, ps, does in PAD_MAP],
                          ("XBOX", "PLAYSTATION"))
        self._control_map(maps, 1, "Keyboard and mouse", [((key,), does) for key, does in KBM_MAP])
        self._item(page, maps, other=True)

        # Unlocks (user, 21 Dec) ----------------------------------------------
        page = self._settings_page("Unlocks")
        self._section(page, "Enhancements")
        self._toggle(page, "cheat_unlock_all", "Unlock all enhancements", "Characters, game modes and the rest.",
                     "As if every code were entered and every enhancement earned: the characters and the special "
                     "suit, Headshot, Close Combat and Time Attack (Start New Game), Cinematic Mode (Options) and the "
                     "pause menu's Gameplay Enhancements. Not saved to your profile: off again, they're locked again.")
        self._section(page, "Play as")
        self._choice(page, "player_character", "Character", PLAYER_CHARACTERS, PLAYER_CHARACTER_LABELS,
                     hint="From the next level or checkpoint load. Click the name for the list.",
                     more="Every level starts as this character, whatever the game's own character choice. Sloan, "
                          "Spider (Araña), Cathy, Pekwarski and Alyse are characters from the game's files it "
                          "never lets you play. From the next level or checkpoint load.")

        # Cheats: the game's Gameplay Enhancements always on, without their codes (src/cheats.cpp).
        page = self._settings_page("Cheats")
        self._section(page, "Always on")
        for key, (name, desc) in CHEATS.items():
            self._toggle(page, key, name, desc)

    def _control_map(self, parent, column, title, rows, heads=()):
        """One table of the control maps: the control's names, and what it does at the right."""
        table = tk.Frame(parent, bg=ui.BG)
        table.grid(row=0, column=column, sticky="new", padx=ui.px((0, 20) if column == 0 else (20, 0)))
        names = max(1, len(heads))
        table.columnconfigure(names, weight=1)
        ui.heading(table, tr(title)).grid(row=0, column=0, columnspan=names + 1, sticky="w", pady=ui.px((4, 4)))
        # The keyboard's table keeps the line too, so the two tables' rows are level.
        for i, head in enumerate(heads or ("",)):
            tk.Label(table, text=head, font=ui.text(12, True), fg=ui.DIM, bg=ui.BG, anchor="w").grid(
                row=1, column=i, sticky="w", padx=ui.px((0, 14)))
        # What it does wraps in the room the names leave of half the list (at the smallest window).
        bold = tkfont.Font(self, font=ui.text(13, True))
        room = ui.px(385) - sum(max(bold.measure(tr(k)) for k in column) + ui.px(18)
                                for column in zip(*(keys for keys, _ in rows)))
        for r, (keys, does) in enumerate(rows, start=1):
            for i, key in enumerate(keys):
                tk.Label(table, text=tr(key), font=ui.text(13, True), fg=ui.FG, bg=ui.BG, anchor="w").grid(
                    row=2 * r, column=i, sticky="w", padx=ui.px((0, 14)), pady=ui.px(4))
            tk.Label(table, text=tr(does), font=ui.text(13), fg=ui.DIM, bg=ui.BG, anchor="e", justify="right",
                     wraplength=max(ui.px(80), room)).grid(row=2 * r, column=names, sticky="e")
            tk.Frame(table, bg=ui.EDGE, height=1).grid(row=2 * r + 1, column=0, columnspan=names + 1, sticky="ew")

    def _display_changed(self):
        """Keep the output and render resolutions consistent with the screen ratio and each other (Bourne's)."""
        outputs = ratio_resolutions(self.vars["screen_ratio"].get())
        self._set_values("resolution", outputs, resolution_labels(outputs))
        if self.vars["resolution"].get() not in outputs:
            # The other ratio's output was chosen: its counterpart (1440p <-> 3440x1440), else the ratio's default.
            fallback = {RATIOS[1]: SIXTEEN_TEN[1], RATIOS[2]: ULTRAWIDE[1]}
            self.vars["resolution"].set(fallback.get(self.vars["screen_ratio"].get(), "1440p"))
            return  # the trace comes back here
        resolution = self.vars["resolution"].get()
        scales = render_scales(resolution)
        self._set_values("render_scale", scales, render_labels(scales))
        wanted = matching_scale(resolution, self.vars["render_scale"].get())
        if wanted != self.vars["render_scale"].get():
            self.vars["render_scale"].set(wanted)

    def _build_credits(self):
        """Credits (user, 27 Nov): what the port is built on, as in the README's "Credits and licences"."""
        page = self.pages["Credits"] = Page("Credits", self.columns["Credits"])
        page.frame.grid(row=0, column=0, sticky="ew")
        self._section(page, "Built on")
        for title, words, url in CREDITS:
            row = self._row(page, title, words)
            if url:
                ui.link(row.ctl, url.split("://", 1)[-1], lambda u=url: webbrowser.open(u)).pack()

    def _empty(self, name):
        """A page about to be filled again."""
        page = self.pages[name]
        for child in page.frame.winfo_children():
            child.destroy()
        page.items, page.section, page.next = [], None, 0
        self.tip = None
        return page

    # saving ---------------------------------------------------------------
    def _autosave(self):
        if self._save_pending:
            self.after_cancel(self._save_pending)
        self._save_pending = self.after(500, self._save_now)

    def _save_now(self):
        self._save_pending = None
        try:
            save_settings(self.collect())
        except OSError as e:
            self.status.set(tr("Couldn't save the settings: {error}", error=e))
            return
        self.saved = self._snapshot()

    def reset_tab(self):
        """Reset <tab>: the open settings tab's settings back to their defaults (asked first)."""
        title = tr("Reset {tab}", tab=tr(self.tab))
        if not messagebox.askyesno(title, tr("Put the {tab} settings back to their defaults?", tab=tr(self.tab))):
            return
        for key in self.pages[self.tab].keys:
            if key in self.vars and key in DEFAULTS:
                self.vars[key].set(DEFAULTS[key])

    def _touched(self, key):
        TOUCHED.add(key)
        if not self._override_pending:  # once per burst of changes (one click can set several settings)
            self._override_pending = True
            self.after_idle(self.refresh_overrides)

    def _screen(self):
        """The main screen's size after Windows' scaling, which the window size for Windowed is worked out from."""
        return round(self.winfo_screenwidth() / ui.SCALE), round(self.winfo_screenheight() / ui.SCALE)

    def _toml_preview(self):
        """What Play would do to wwof.toml now: (kept names, the file's values)."""
        s = dict(self.collect())
        screen = self._screen()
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
        if not self.winfo_exists():  # redrawn since this was scheduled
            return
        try:
            kept, values = self._toml_preview()
        except (OSError, KeyError, ValueError, IndexError):
            kept, values = [], {}
        for key, row in self.rows.items():
            names = [n for n in LAUNCHER_CVARS.get(key, ()) if n in kept]
            label = self.override_labels.get(key)
            if not names:
                if label:
                    label.pack_forget()
                continue
            words = tr("Set in wwof.toml, which the game uses: {values}. Click this setting to use the launcher's value "
                       "again.", values=", ".join(f"{n} = {values.get(n, '?')}" for n in names))
            if label is None:
                label = self.override_labels[key] = row.note(words, ui.text(12, True), ui.ACCENT_HOVER)
            label.configure(text=words)
            label.pack(fill="x", pady=ui.px((1, 0)))

    def use_launcher_settings(self):
        FORCE_ALL["on"] = True
        self.refresh_overrides()
        self.status.set(tr("At the next Play, all of the launcher's settings go into wwof.toml, replacing "
                           "settings changed there or in the game's debug menu."))

    def _launcher_language(self, code):
        """A launcher language picked: saved with everything else at once, then the launcher is drawn again in it
        (Launcher.redraw)."""
        if code == launcher_language(self.s, self.info):
            return
        self.s["launcher_language"] = code
        self.save()
        if self.on_redraw:
            settings = dict(self.collect(), open_page=self.page_name, tab=self.tab)
            self.after(1, self.on_redraw, settings, self.saved)  # not when idle: a redraw's update_idletasks
            # would run it halfway through

    # actions --------------------------------------------------------------
    def collect(self):
        for k, v in self.vars.items():
            self.s[k] = v.get()
        return self.s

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

    def _version_pressed(self):
        if self.update:
            webbrowser.open(self.update[1])
        else:
            self.check_updates(manual=True)

    def check_updates(self, manual):
        if UNDER_LAUNCHER:
            return
        result = self._update_check = {}  # a newer check makes an older one's answer moot (_poll_update)
        tests = bool(self.vars["test_updates"].get())
        threading.Thread(target=lambda: result.update(found=latest_release(tests), done=True), daemon=True).start()
        if manual:
            self.status.set(tr("Checking for updates..."))
        self.after(300, self._poll_update, result, manual, 40)

    def _poll_update(self, result, manual, tries):
        try:
            if not self.winfo_exists() or result is not self._update_check:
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
                    self.status.set(tr("Version {version} is out.",
                                       version=found[0].lstrip('vV')))
            elif manual:
                self.status.set(tr("You have the latest version ({version}).", version=VERSION) if found
                                else tr("Couldn't reach GitHub to check for updates."))
        except tk.TclError:
            pass

    def _test_updates_changed(self):
        """Offer test builds was switched: what was offered no longer counts, so take it down and look again."""
        if self.update:
            self.update = None
            self.version_box.set(line=tr("Check for updates"), marked=False)
            self.update_card.clear()
            self.show_aside()
        self.check_updates(manual=True)

    def _show_update(self, tag, url, exe_url=None):
        """An update: a card at the top of the column at the right (Download and update, What's new), and the version
        box says so."""
        if self.update:
            return
        version = tag.lstrip("vV")
        self.update = (tag, url, exe_url)
        self.version_box.set(line=tr("{version} is available", version=version), marked=True)
        card = self.update_card
        card.title.configure(text=tr("{version} is available", version=version))
        card.paragraph(tr("You have {current}. Your saves and settings stay.", current=VERSION))
        buttons = tk.Frame(card.body, bg=ui.PANEL)
        buttons.pack(fill="x", pady=ui.px((12, 2)))
        if exe_url:
            get = ui.Button(buttons, tr("Download and update"), lambda: self.download_update(version, exe_url),
                            bg=ui.PANEL, style="accent")
            news = ui.Button(buttons, tr("What's new"), lambda: webbrowser.open(url), bg=ui.PANEL)
            get.pack(side="left")
            if get.w + news.w + 8 <= ui.ASIDE_WIDTH - 36:
                news.pack(side="left", padx=ui.px((8, 0)))
            else:  # longer words (German): one under the other
                get.pack_configure(side="top", anchor="w")
                news.pack(side="top", anchor="w", pady=ui.px((8, 0)))
        else:
            ui.Button(buttons, tr("What's new"), lambda: webbrowser.open(url), bg=ui.PANEL).pack(side="left")
        if self._ready:
            self.show_aside()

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

    def _open_folder(self, folder):
        try:
            open_path(folder)
        except OSError as e:
            messagebox.showerror(tr("Game folder"), tr("Couldn't open {folder}: {error}", folder=folder, error=e))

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

    # saves ----------------------------------------------------------------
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
        messagebox.showinfo(tr("Back up saves"), tr("Saved {file} to {folder}.\n\nTo put it back, use Restore on "
                                                    "this page.", file=out.name, folder=out.parent))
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

    # Import PS3 save... (user, 22 Dec, as 007's): a save from the PS3 game in RPCS3 replaces the game's one save, act and
    # checkpoint included (installer/ps3_save.py). No key to ask for: RPCS3 keeps this game's save unencrypted.
    PS3_ERRORS = {
        "no_save": "There's no PS3 save in {folder}: choose SAVE1.DAT in the game's save folder (in RPCS3: "
                   "dev_hdd0\\home\\00000001\\savedata\\BLES00504-LIST-0 or similar), or a .zip of that folder.",
        "several": "That folder has several saves of the game ({folders}): choose one of them.",
        "encrypted": "{file} is encrypted, as saves copied from a PS3 console are. Decrypt it first, for example with "
                     "Apollo Save Tool (free; it also runs in RPCS3): HDD Saves, your save, Decrypt save game. Then "
                     "import the decrypted SAVE1.DAT.",
        "not_wanted": "{file} isn't a PS3 save of Wanted: Weapons of Fate.",
        "damaged": "{file} is incomplete or damaged, so it wasn't imported.",
        "read": "Couldn't read the save: {error}",
    }

    def import_ps3_save(self):
        title = tr("Import PS3 save")
        if game_running(self.info):
            messagebox.showerror(title, tr("Close the game first: it's still running."))
            return
        path = filedialog.askopenfilename(title=tr("Choose the PS3 save: its SAVE1.DAT, or a .zip of it"),
                                          filetypes=[(tr("PS3 save"), "SAVE1.DAT *.zip"), (tr("All files"), "*.*")])
        if not path:
            return
        try:
            folder, data, name = ps3_save.open_save(path)
        except ps3_save.ImportError_ as e:
            messagebox.showerror(title, tr(self.PS3_ERRORS[e.reason], **e.fields))
            return
        root = user_data_dir(self.info)
        current = list_saves(root)
        if not messagebox.askyesno(title, tr("Replace your save with the PS3 save?\n\nPS3 save: {new}\nYour save: "
                                             "{current}\n\nThe game has only one save, so all of it is replaced: "
                                             "progress, rewards, challenges and the in-game options. Your achievements "
                                             "stay.\n\nYour current save is backed up first, so you can go back to it.",
                                             new=name, current=current[0]["name"] if current else tr("none"))):
            return
        before = None
        try:
            if current:
                before = backup_saves(self.info, "_before-ps3-import")
            ps3_save.install_save(data, name, root, folder)
        except OSError as e:
            messagebox.showerror(title, tr("Couldn't import the save: {error}", error=e))
            self.refresh_saves()
            return
        self.refresh_saves()
        messagebox.showinfo(title, tr("Imported {name}.", name=name) + (
            "\n\n" + tr("Your saves from before are in {backup}.", backup=before) if before else ""))

    def _back_in_front(self):
        if not self.winfo_exists():  # drawn again since
            return
        self.refresh_last_save()
        self.refresh_overrides()
        if self.page_name == "Saves":
            self.refresh_saves()

    def refresh_saves(self):
        """The Saves page: the folder and a PS3 save's import, then the saved games, newest first."""
        root = user_data_dir(self.info)
        saves = list_saves(root)
        page = self._empty("Saves")
        self._section(page, "Saves folder")
        size = sum(s["size"] for s in saves) / 1024
        count = (tr("{n} saved game. ", n=1) if len(saves) == 1 else tr("{n} saved games. ", n=len(saves))).strip() \
            if saves else tr("No saved games yet. ").strip()
        if saves:
            count += " " + (f"{size / 1024:.1f} MB" if size >= 1024 else tr("{n} KB", n=f"{size:.0f}"))
        row = self._row(page, "On this PC", more="Back up puts your saves in one zip. Restore puts a backup back, and "
                                                 "keeps a copy of what was there.")
        row.buttons((tr("Open folder"), self.open_saves), (tr("Back up"), self.backup_saves),
                    (tr("Restore"), self.restore_saves))
        row.set_hint(count)
        row = self._row(page, "PS3 save", "Bring your progress over from the PS3 version.",
                        "Choose the save's SAVE1.DAT or a zip of its folder. It replaces your save, act and checkpoint "
                        "included; your current save is backed up first. An encrypted save from a real PS3 has to be "
                        "decrypted first.")
        row.buttons((tr("Import"), self.import_ps3_save))
        if saves:
            self._section(page, "Saved games")
        for save in saves:
            row = self._row(page, save["name"])
            self._stamp(row, save)
            imported = ps3_save.imported_from(root, save["path"])
            row.set_hint((tr("From the PS3 save {save}", save=imported["save"]) + " · " if imported else "") +
                         tr("{n} KB", n=f"{save['size'] / 1024:.0f}"))
            self._opens(row, save["path"])
        for item, _ in page.walk():
            if item.row:
                item.row.fit(self.list_width)
        self.refresh_last_save(saves)
        self.lay_out()

    def _stamp(self, row, save):
        tk.Label(row.ctl, text=self._saved_at(save), font=ui.text(14, True), fg=ui.DIM, bg=ui.BG).pack()

    def _opens(self, row, folder):
        """A double click on the row opens its folder."""
        def go(_e):
            try:
                open_path(folder)
            except OSError as e:
                messagebox.showerror(tr("Saves"), tr("Couldn't open the folder: {error}", error=e))
        widgets = [row.frame]
        while widgets:
            w = widgets.pop()
            w.bind("<Double-Button-1>", go)
            widgets += w.winfo_children()

    def _saved_at(self, save):
        t = time.localtime(save["modified"])
        return self._date(t) + time.strftime("  %H:%M", t)

    def refresh_last_save(self, saves=None):
        """The newest save, in the footer and on its card."""
        if saves is None:
            saves = list_saves(user_data_dir(self.info))
        self.saves, self.last_save_text = saves[:1], ""
        if saves:
            save = saves[0]
            when = self._date(time.localtime(save["modified"]))
            self.last_save_text = tr("Last save: {mission}", mission=f"{save['name']}, {when}")
            self.save_card.lines(((tr("Save", "column"), save["name"]), (tr("Last saved"), self._saved_at(save))))
        if self._ready:
            self.show_status()
            self.show_aside()

    @staticmethod
    def _date(t):
        months = tr("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec").split()
        return f"{t.tm_mday} {months[t.tm_mon - 1]} {t.tm_year}"

    def refresh_achievements(self):
        """The Achievements page: the unlocked ones, newest first, with their date, then the locked ones in grey. The
        pictures are the game's own, read from the player's copy (xex_achievements.py)."""
        page = self._empty("Achievements")
        self.achievements_note, self.achievement_images = "", []
        try:
            items = load_achievements(self.info, LANGUAGES.get(game_language(self.s, self.info), 1))
        except (OSError, ValueError, KeyError) as e:
            self._remark(page, tr("Couldn't read the achievements: {error}", error=e))
            return self.lay_out()
        if not items:
            self._remark(page, tr("Start the game once (to the title screen) and its achievements appear here."))
            return self.lay_out()
        got = sorted((a for a in items if a["unlocked"]), key=lambda a: time.mktime(a["unlocked"]), reverse=True)
        self.achievements_note = " · ".join(
            x.strip() for x in tr("{got} of {total} unlocked    {score} of {max} G", got=len(got), total=len(items),
                                  score=sum(int(a["gamerscore"]) for a in got),
                                  max=sum(int(a["gamerscore"]) for a in items)).split("    "))
        for title, some in (("Unlocked", got), ("Locked", [a for a in items if not a["unlocked"]])):
            if some:
                self._section(page, title)
            for a in some:
                done = bool(a["unlocked"])
                row = self._row(page, a["name"], height=76)
                row.set_hint(a["description"] if done or not a.get("locked_description") else a["locked_description"])
                row.name.configure(fg=ui.FG if done else ui.DIM)
                tk.Label(row.ctl, text=f"{a['gamerscore']} G", font=ui.text(15, True), bg=ui.BG,
                         fg=ui.ACCENT_HOVER if done else ui.DIM, bd=0, pady=0).pack(anchor="e")
                tk.Label(row.ctl, text=tr("Unlocked {date}", date=self._date(a["unlocked"])) if done else tr("Locked"),
                         font=ui.text(13), fg=ui.DIM, bg=ui.BG, bd=0, pady=0).pack(anchor="e", pady=ui.px((2, 0)))
                icon = self._icon(a.get("icon_path"), done)
                box = tk.Frame(row.frame, bg=ui.PANEL, width=ui.px(66), height=ui.px(66), highlightthickness=1,
                               highlightbackground=ui.EDGE)
                box.grid(row=0, column=0, padx=ui.px((0, 16)))
                box.grid_propagate(False)
                if icon:
                    tk.Label(box, image=icon, bg=ui.PANEL, bd=0).place(relx=0.5, rely=0.5, anchor="center")
                row.fit(self.list_width)
        self.lay_out()

    def _icon(self, path, colour):
        """An achievement's picture (64 pixels), in grey while it's locked."""
        if not path or not path.is_file():
            return None
        try:
            icon = tk.PhotoImage(file=str(path))
            if icon.width() > 64:
                icon = icon.subsample(-(-icon.width() // 64))
            options = ["-format", "ppm", "-background", ui.PANEL] + ([] if colour else ["-grayscale"])
            icon = tk.PhotoImage(data=ui.enlarge(self.tk.call(str(icon), "data", *options), ui.SCALE))
        except tk.TclError:
            return None
        self.achievement_images.append(icon)
        return icon

    def copy_report(self):
        try:
            kept, values = self._toml_preview()
        except (OSError, KeyError, ValueError, IndexError):
            kept, values = [], {}
        try:
            words = report_text(self.info, dict(self.collect()), screen_size(self),
                                [f"{n} = {values.get(n, '?')}" for n in kept])
            self.clipboard_clear()
            self.clipboard_append(words)
            self.update_idletasks()
        except (OSError, tk.TclError) as e:
            messagebox.showerror(tr("Copy report"), tr("Couldn't copy the report: {error}", error=e))
            return
        self.status.set(tr("Report copied. Paste it into your bug report."))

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
        """Saves the settings now (they're saved half a second after each change anyway)."""
        if self._save_pending:
            self.after_cancel(self._save_pending)
        self._save_now()

    def _snapshot(self) -> str:
        return json.dumps({k: v for k, v in self.collect().items() if k not in ("tab", "open_page")}, sort_keys=True,
                          default=str)

    def unsaved(self) -> bool:
        return self._snapshot() != getattr(self, "saved", None)

    def confirm_close(self) -> bool:
        """Closing: a change still waiting for its save is saved first (nothing to ask since 14 Dec, 007's)."""
        if self.unsaved():
            try:
                self.save()
            except tk.TclError:
                pass
        return True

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
        screen = self._screen()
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
        # The opening size is the smallest too, or what a small screen has room for: the list scrolls and the bar at
        # the bottom stays (007's, 24 Dec).
        screen = self.root.winfo_screenwidth(), self.root.winfo_screenheight() - ui.px(80)
        width, height = min(ui.px(ui.WINDOW[0]), screen[0]), min(ui.px(ui.WINDOW[1]), screen[1])
        self.root.geometry(f"{width}x{height}+{(screen[0] - width) // 2}+{max(0, (screen[1] - height) // 2)}")
        self.root.minsize(width, height)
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

    def _settings_view(self, info, settings=None, saved=None):
        return SettingsView(self.root, info, on_reinstall=lambda: self.show_install(), on_locate=self.locate,
                            on_redraw=lambda s, done: self.redraw(info, s, done), settings=settings, saved=saved)

    def show_settings(self, info):
        self._swap(self._settings_view(info))

    def redraw(self, info, settings, saved):
        """The settings screen again in another language. It's made and laid out behind the old one, so the page changes
        in one go."""
        launcher_text.set_language(launcher_language(settings, info))
        old, new = self.view, self._settings_view(info, settings, saved)
        new.place(relx=0, rely=0, relwidth=1, relheight=1)
        new.lower()
        self.root.update()
        self.view = new
        new.lift()
        self.root.update()
        old.destroy()

    def show_install(self, first_time=False):
        info, s = load_install(), load_settings()
        default = Path(info["root"]) if info and info.get("root") else None
        back = None if first_time else self._back_from_install
        language = installer_start_language(s, info)
        launcher_text.set_language(language)
        # A reinstall starts from the disc used last and the game's language now.
        view = InstallView(self.root, on_installed=self.installed, on_back=back, default_dir=default,
                           language_choice=language, iso=s.get("last_source", "") if info else "",
                           game_language=game_language(s, info) if info else None,
                           on_locate=self.locate if first_time else None)
        self._swap(view)

    def _back_from_install(self):
        """Back from the installer (which can be in another language): the launcher in its own again."""
        info = load_install()
        launcher_text.set_language(launcher_language(load_settings(), info))
        self.show_settings(info)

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
        info = save_install(exe, game)
        launcher_text.set_language(launcher_language(load_settings(), info))
        self.show_settings(info)

    def on_close(self):
        if isinstance(self.view, SettingsView) and not self.view.confirm_close():
            return
        if isinstance(self.view, InstallView) and self.view.busy():
            if not messagebox.askyesno(tr("Install running"), tr("An install is still running. Quit anyway?\nRunning "
                                                                 "the launcher again will pick up where it left off.")):
                return
        self.root.destroy()

    def run(self):
        # Brought to the front once it's drawn: started from a console, Windows can leave it behind other windows.
        def front():
            self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)
            self.root.after(300, lambda: self.root.attributes("-topmost", False))
            self.root.focus_force()
        self.root.after(200, front)
        self.root.mainloop()


# --------------------------------------------------------------------------
# Started by RecompLauncher (recomplauncher.json): no window of its own
# --------------------------------------------------------------------------

NOT_SET_UP = 20  # --play's exit code for it, explained in recomplauncher.json (exit_codes)


def prepare(argv) -> int:
    """--prepare: the install without its window (launcher_setup.py)."""
    def installed(exe, game, root, edition_id):
        info = save_install(exe, game, root, edition_id)
        # wwof.toml gets the settings this window starts with. The ones already in it stay as they are: RecompLauncher
        # writes the player's choices there, even before the first setup.
        s = load_settings()
        written = s.get("toml_written") or {}
        for toml in game_tomls(info):
            state, cvars, there = written.get(toml.name) or {}, game_cvars(s), toml_values(toml)
            known = state.get("launcher", {})
            # The missing ones alone first, or their CVAR_GROUPS group would be written over with them.
            sync_game_toml(toml, {n: v for n, v in cvars.items() if n not in there and n not in known}, {})
            state = {"launcher": {n: toml_literal(v) for n, v in cvars.items()}, "file": state.get("file", {})}
            written[toml.name], _, _ = sync_game_toml(toml, cvars, state)
        s["toml_written"] = written
        save_settings(s)
    return launcher_setup.prepare(argv, installed)


def play(argv) -> int:
    """--play: starts the game straight away, waits for it and returns its exit code. The settings are wwof.toml's; the
    renderer's, which the game reads from the environment, are options here."""
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--play", action="store_true")
    parser.add_argument("--render-height", type=int, default=720)
    parser.add_argument("--aa", choices=[a.lower() for a in AA], default="off")
    parser.add_argument("--anisotropy", type=int, choices=[0] + sorted(ANISOTROPY.values()), default=0)
    parser.add_argument("--render-threads", choices=["auto", "1", "2", "3", "4"], default="auto")
    options = parser.parse_args(argv)
    info = load_install()
    if not info or not any(Path(info["exe"]).parent.glob(plugin_glob("native"))):
        print("The game isn't set up yet, or some of its files are missing. Set it up again.", flush=True)
        return NOT_SET_UP
    s = dict(DEFAULTS)
    s["render_scale"] = f"×{options.render_height}"
    s["aa"] = next(a for a in AA if a.lower() == options.aa)
    s["texture_filtering"] = next((name for name, n in ANISOTROPY.items() if n == options.anisotropy),
                                  DEFAULTS["texture_filtering"])
    s["render_threads"] = next(t for t in RENDER_THREADS if t.split(" ")[0].lower() == options.render_threads)
    exe, log = Path(info["exe"]), logs_dir(info) / "game.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    rotate_game_log(log)
    args = [str(exe), "--game_data_root", info["game"]] + game_args(s) + ["--log_file", str(log)] + windowed_args(info)
    code = start_game(args, exe.parent, game_env(s), detach=False).wait()
    if code < 0:
        return 128 - code  # Linux: ended by a signal, as a shell reports it
    return code - 2 ** 32 if code >= 2 ** 31 else code  # Windows' crash codes: sys.exit takes a signed number


def toml_values(path: Path) -> dict:
    """The settings in wwof.toml, or nothing without the file."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}
    found = {}
    for line in lines:
        if line.lstrip().startswith("["):
            break
        m = _TOML_LINE.match(line)
        if m and not line.lstrip().startswith("#"):
            found[m.group(1)] = _toml_value(m.group(2))
    return found


def windowed_args(info) -> list:
    """Windowed: the output size in wwof.toml, shrunk to fit the screen as this program's own Play does (window_size)."""
    if not IS_WINDOWS:
        return []
    found = toml_values(game_tomls(info)[0])
    if found.get("fullscreen") is not False or found.get("window_width"):
        return []
    size = (found.get("video_mode_width"), found.get("video_mode_height"))
    name = next((n for n, flag in RES_FLAG.items() if flag == found.get("resolution")), None) or \
        next((n for n, wh in RES_SIZE.items() if wh == size), "Original (720p)")
    import ctypes
    screen = [ctypes.windll.user32.GetSystemMetrics(i) for i in (0, 1)]  # the main screen, after Windows' scaling
    width, height = window_size({"resolution": name}, screen if all(screen) else None)
    return ["--window_width", str(width), "--window_height", str(height)]


if __name__ == "__main__":
    if {"--prepare", "--play"} & set(sys.argv[1:]):
        launcher_setup.open_console()
        sys.exit(prepare(sys.argv[1:]) if "--prepare" in sys.argv else play(sys.argv[1:]))
    Launcher().run()
