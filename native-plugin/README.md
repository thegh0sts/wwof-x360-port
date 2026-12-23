# Native renderer patches for Wanted: Weapons of Fate

Copied unchanged from the Blood Stone port (`007bloodstone\native-plugin`) on 3 Dec 2026: 0001-0029, 0090-0100,
0102-0107, 0109-0122 (007 Quantum of Solace's set) and Blood Stone's 0200-0203. `tools\build_native.bat` builds
WWOF's own SDK in `C:\rexglue-src-wwof` with these applied to Skullburglar's renderer (commit 67aacb28).

QoS-specific patches ride along inert: they act only when their files or switches are present (0021/0022/0098
texture replacement lists in `prompts\`, 0027 fastfile shader refs in `pipelines\`, 0013/0096 menu hints in `hints\`).
Blood Stone's: 0200 small resolve write-back (on; `BOTS_GFX_SMALL_WRITEBACK=0` off), 0201 resolve dump hotkey
(`BOTS_DUMP_RESOLVES_AT`), 0202 tiled resolve into a taller texture only at its tail (`BOTS_GFX_TILED_ATLAS_FIT=1`
old rule), 0203 MSAA off (opt-in, `BOTS_GFX_MSAA_OFF=1`; broke Blood Stone's picture).
Patch-by-patch notes: project docs `007/HANDOFF.md`, `bloodstone/HANDOFF.md` and `claude/patches.md`.

WWOF's own renderer patches, when needed, start at 0300 so the copied numbers stay as they are.

- 0315 the menu hint image in its own storage buffer (007's 0123); 0316 the FPS overlay and the achievement pop-up with
  a real font (007's 0126): `overlay_panels.h` here draws them on the CPU (font: `overlay_font.h`, Inter, SIL Open Font
  License, made by `tools/make_overlay_font.py`) and the present pass lays them over the frame. `--overlay_opacity`,
  `--popup_position`.
