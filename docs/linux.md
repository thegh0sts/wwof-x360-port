# Wanted: Weapons of Fate on Linux

`WantedWeaponsOfFate` is the launcher and installer in one program, as `WantedWeaponsOfFate.exe` is on Windows.
It installs the game from your own copy of the Xbox 360 disc and builds it on your PC, then starts it.

## Running it

```sh
chmod +x WantedWeaponsOfFate
./WantedWeaponsOfFate
```

The first run asks for the game's files (the folder with `default.xex`, `bundles/` and `LinearFile/` from your disc)
and where to install. Building the game takes a while the first time.

## What it needs

- A 64-bit x86 Linux with glibc 2.35 or newer (Ubuntu 22.04+, Debian 12, Fedora, Arch, SteamOS 3.5+).
- A Vulkan GPU driver (Mesa or NVIDIA).
- To build the game: `cmake`, `ninja`, `clang` (18 or newer) and `libstdc++` 13 or newer. On Ubuntu / Debian:
  `sudo apt install cmake ninja-build clang lld g++-13 pkg-config`.
- Python is not needed: it's inside the program.

## Differences from Windows

- No FSR / CAS output filters: the Linux build of the SDK has no AMD FidelityFX (its shader tool is Windows-only).
- Saves and settings are in `~/.local/share/wwof` instead of `Documents\wwof`.

## Building it yourself

```sh
tools/build_sdk.sh                      # the SDK with the native renderer, into ~/rexglue-src-wwof
installer/build_installer.sh            # the launcher, into installer/dist/WantedWeaponsOfFate
```

The GitHub workflow `.github/workflows/linux.yml` does the same on Ubuntu 22.04.
