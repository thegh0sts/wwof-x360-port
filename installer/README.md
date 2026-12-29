# Launcher and installer

`WantedWeaponsOfFate.exe` is a single program for players (the 007: Quantum of Solace port's 0.2.8
launcher, its look and logic, cut to one program):

- **Not installed yet:** shows the installer, one screen in three steps (007's): the disc, the install location,
  Install. The player picks their own Xbox 360 disc image (or a folder they already extracted it into); the installer
  reads its `default.xex` and accepts it only if it's a supported disc (`editions/<disc>/disc.json` + `xex.sha256`:
  media ID and the executable's SHA-256, `editions.py`). A disc with several languages gets a choice of the game's
  language there (the installer's own language follows it). Then it builds the game on the PC: reads the ISO (or
  copies the folder), finds or installs the C++ build tools,
  unpacks the ReXGlue SDK packed into it (with the native renderer), recompiles and builds `wwof.exe`, and creates a
  desktop shortcut to the launcher ("Wanted - Weapons of Fate", no colon in the file name).
- **Installed:** the settings screen, **Save settings** and **Play**.

Nothing from the game ships with it. Running the installer again resumes where it stopped.

## Settings

Every setting except the renderer's environment variables is written into `wwof.toml` beside `wwof.exe` before each
Play (`game_cvars`, `sync_game_toml`): a value changed in the toml by hand (or from the debug menu) is kept until that
setting is changed in the launcher, and the setting shows a note while it is. **Use the launcher's settings** (Game
files) writes all of them again at the next Play.

| Tab | Setting | How it's applied |
|---|---|---|
| Game files | Detailed logs | `BOTS_GFX_STATS_FRAMES` 600 / 3600 |
| Game files | Shader cache, Clear and rebuild | deletes `Documents\wwof\cache\native` |
| Display | Fullscreen, output resolution | `fullscreen`, `resolution` (or `video_mode_*` and `window_*` windowed) |
| Display | Render resolution | `BOTS_GFX_RENDER_SCALE` 1 / 1.5 / 2 / 3 (the game draws 1280×720; untested above 1) |
| Display | Anti-aliasing | `BOTS_GFX_SMAA`, `BOTS_GFX_FXAA` |
| Display | Upscaling: bilinear, AMD FSR 1, AMD CAS | `present_effect` |
| Display | Frame rate 30 / 60 / 90 / 120 / Uncapped | `frame_rate` 30 / 60 / 90 / 120 / 0 (`src/frame_rate.cpp`: the game's vsync_interval 2 / 1 for 30 / 60, else 0 with the host frame limiter `frame_pacing.cpp`; `vsync_interval = -1`) |
| (install) | Game language | `user_language` 1 / 3 / 4 / 5 / 6 (English, German, French, Spanish, Italian: chosen in the installer; a reinstall changes it) |
| Display | V-sync | `vsync` |
| Display | FPS counter | `show_fps`, `show_fps_detail` |
| Display | Achievement pop-ups | `achievement_popups` |
| Graphics | Brightness | `brightness` (the native renderer's last pass, on top of the game's own slider) |
| Graphics | Texture filtering | `BOTS_GFX_FORCE_ANISO` |
| Graphics | Render threads | `BOTS_GFX_RECORD_THREAD`, `BOTS_GFX_WORKER`, `BOTS_GFX_UPLOAD_WORKER` |
| Audio | Audio buffer | `audio_maxqframes` 8 / 16 / 32 |
| Controls | Extra stick dead zone, vibration | `left/right_stick_deadzone_percentage`, `vibration` |

Not offered yet: keyboard and mouse (needs this game's binds and mouse look), PlayStation button prompts. The game
language changes the text only: the voices are English on every disc. Settings live in `%LOCALAPPDATA%\WantedWeaponsOfFatePC\settings.json`, the
install location in `launcher.json` beside it.

## Building

Needs Python 3 on PATH, and the SDK built with `..\tools\build_native.bat` (into this port's own
`C:\rexglue-src-wwof`). From this folder:

```
build_installer.bat
```

It gathers the project files into `payload\`, zips the SDK into it, installs PyInstaller and writes
`dist\WantedWeaponsOfFate.exe`. Change `SDK_BUNDLE` in the script when the SDK or the renderer patches change, and
`VERSION` / `GAME_VERSION` in `wwof_launcher.py` (with `WWOF_RELEASE` in `CMakeLists.txt`) for a release: the launcher
warns when `wwof.exe`'s version marker (`src/version_log.cpp`) isn't the release the install built.

To run without packaging: `python wwof_launcher.py` (after `build_installer.bat` once, so `payload\` exists).

### On GitHub

`.github/workflows/launcher.yml` builds the same exe on GitHub's Windows machines once the repository exists (its name
in `RELEASES_API` / `RELEASES_URL` in `wwof_launcher.py` is a placeholder until then). Pushing a version tag builds it
and makes a **draft** release with `docs/releases/<version>.md` as the notes. The SDK bundle named by `SDK_BUNDLE` is
taken from the **`sdk`** release: upload each new bundle there once
(`gh release upload sdk payload\sdk\<name>.zip`; the first time `gh release create sdk ... --prerelease`).

### The zip for RecompLauncher

`python build_zip.py`, after `build_installer.bat`, writes `dist\WantedWeaponsOfFate-<version>-windows-x64.zip`: the
same program as a folder, with `recomplauncher.json` (in the repository's root) at the top and Clang, CMake and Ninja
in it. RecompLauncher starts it with:

- `--prepare --game=<.iso or game folder>`: the install without its window, into the folder `RECOMPLAUNCHER_DATA` names.
  The build tools stay in that folder: nothing is installed on the PC, and Microsoft's headers and libraries are
  downloaded from Microsoft only with `--accept-msvc-license` and `--accept-windows-sdk-license`. Without `--game` it
  builds from the game files it kept.
- `--play`: starts the game, waits for it and returns its exit code. `--render-height`, `--aa`, `--anisotropy` and
  `--render-threads` are the renderer's settings; the rest are read from `wwof.toml`.

With `RECOMPLAUNCHER=1` the window has no updater, makes no shortcut and doesn't install Visual Studio. The links to
Microsoft's files are pinned in `launcher_setup.py`: renew them when the SDK bundle is built with a newer MSVC.

## Files

- `wwof_launcher.py`: entry point, settings screen, starts the game.
- `wwof_installer.py`: install logic and install screen.
- `launcher_setup.py`: the install without a window, for RecompLauncher.
- `build_zip.py`: packs the zip for it.
- `launcher_text.py`: the launcher's text in German, French, Spanish and Italian (from the earlier ports; strings new
  here show in English until translated).
- `ps3_save.py`: Saves > Import PS3 save...: reads the PS3 game's save from RPCS3 (docs/PS3-SAVES.md) and writes it as
  the port's.
- `xex_achievements.py`: reads the achievement list from default.xex for the Achievements tab before the first start.
- `icon.ico`, `icon.png`: our own icon (no game art).
