// wwof - frame rate (--frame_rate): 30, 60 (the console's), 90, 120 or uncapped.
//
// 1. The game's own wait. The engine reads `vsync_interval` from dieselx.cfg ([xbox] section, 1 on the disc) through
//    its config's integer getter sub_82550208 (r3 = config, r4 = std::string* key, r5 = default; returns the value),
//    called from the render device setup at 0x8229C5F8 (stored at +4 of its settings; `vsync_threshold` follows at
//    +8). It is the number of display refreshes per game frame: 1 = 60 FPS, 2 = 30 FPS, 0 = don't wait (tested 3 Dec:
//    runs uncapped, nothing misbehaving seen yet). This sets it without touching the game's files.
// 2. A host frame limiter for the other rates (frame_pacing.cpp, from the Bourne port): the D3D Swap function
//    sub_827D8390 (the only caller of the VdSwap import thunk 0x82BFEFCC, at 0x827D85F4; called from 0x827317C8 and
//    0x827E196C) waits for each frame's deadline first.
//
//   frame_rate = 30   vsync_interval 2, no limiter
//   frame_rate = 60   vsync_interval 1, no limiter (default: the console's rate)
//   frame_rate = N    any other N > 0: vsync_interval 0, limiter at N (90, 120 in the launcher)
//   frame_rate = 0    vsync_interval 0, no limiter (uncapped)
//   frame_rate = -1   the game's own dieselx.cfg value, no limiter
// --vsync_interval (0, 1, 2) still overrides the game's value by hand when set (-1 = from frame_rate); then the
// limiter only runs when frame_rate asks for one.
//
// 3. Full-resolution lighting (--full_res_lighting, 11 Dec): the same getter reads `max_lighting_resolution_width` /
//    `_height` (dieselx.cfg: 1120 x 640) at 0x8229C258 / 0x8229C2FC, with the screen's size as the default; the
//    game draws its 3D image and lighting at min(that, screen) and stretches it to the screen. With the switch on
//    the getter returns the default (the screen's size, 1280 x 720), so they're drawn at the full 720p (and the
//    renderer's render scale multiplies that, as before).
#include "generated/default/wwof_pch.h"

#include <algorithm>
#include <cstdint>
#include <string>

#include <rex/cvar.h>
#include <rex/hook.h>
#include <rex/logging.h>
#include <rex/system/kernel_state.h>
#include <rex/system/xmemory.h>

#include "frame_pacing.h"

REXCVAR_DEFINE_INT32(frame_rate, 60, "GPU",
                     "Frame rate: 30, 60 (original), another limit such as 90 or 120, 0 = uncapped, -1 = the game's "
                     "dieselx.cfg");
REXCVAR_DEFINE_INT32(vsync_interval, -1, "GPU",
                     "By hand: display refreshes per game frame (0 = don't wait, 1 = 60 FPS, 2 = 30 FPS); -1 = from "
                     "frame_rate");
REXCVAR_DEFINE_BOOL(full_res_lighting, false, "GPU",
                    "Draw the 3D image and lighting at the full 1280x720 instead of the game's 1120x640 (sharper)");

REX_EXTERN(__imp__sub_82550208);
uint32_t WwofPictureWidth();  // ultrawide.cpp
REX_EXTERN(__imp__sub_827D8390);

namespace wwof::pad_prompts {
void Update();  // pad_prompts.cpp: which button pictures the renderer shows
}  // namespace wwof::pad_prompts

namespace {

rex::memory::Memory* Mem() { return rex::system::kernel_state()->memory(); }

uint32_t Load32(uint32_t guest) { return __builtin_bswap32(*Mem()->TranslateVirtual<const uint32_t*>(guest)); }

// The 360 CRT's std::string: +4 the text (inline while capacity < 16, else a pointer to it), +20 size, +24 capacity
// (the caller at 0x8229C5F8 builds it so: capacity 15 at +24, size 0 at +20, terminator at +4).
std::string GuestString(uint32_t s) {
  if (!s) return {};
  const uint32_t size = Load32(s + 20), capacity = Load32(s + 24);
  if (size > 256) return {};
  const uint32_t text = capacity >= 16 ? Load32(s + 4) : s + 4;
  if (!text) return {};
  return std::string(Mem()->TranslateVirtual<const char*>(text), size);
}

// The game's vsync_interval for --frame_rate (-1: leave the game's own).
int32_t IntervalFor(int32_t fps) {
  if (fps < 0) return -1;
  if (fps == 30) return 2;
  if (fps == 60) return 1;
  return 0;
}

// The host limiter's rate: only for rates the game's own wait can't give.
int32_t LimitFor(int32_t fps) { return (fps > 0 && fps != 30 && fps != 60) ? fps : 0; }

}  // namespace

REX_HOOK_RAW(sub_82550208) {
  const uint32_t key = ctx.r4.u32, fallback = ctx.r5.u32;
  __imp__sub_82550208(ctx, base);
  // The lighting width must be whole 80-pixel tiles: the game's lighting passes work in 80-pixel EDRAM tiles (1120 =
  // 14), and at 1470 the last 30 pixels went unlit, a strip down the right of a 21:9 picture (user 11 Dec 20:04).
  const uint32_t picture = WwofPictureWidth();
  const uint32_t max_tiles = picture / 80 * 80;
  if (REXCVAR_GET(full_res_lighting)) {
    const std::string name = GuestString(key);
    if (picture && name == "max_lighting_resolution_width") {
      REXLOG_INFO("wwof: full_res_lighting: {} {} (ultrawide picture {})", name, max_tiles, picture);
      ctx.r3.u64 = max_tiles;
      return;
    }
    if (name == "max_lighting_resolution_width" || name == "max_lighting_resolution_height") {
      REXLOG_INFO("wwof: full_res_lighting: {} {} (dieselx.cfg has {})", name, int32_t(fallback),
                  int32_t(ctx.r3.u32));
      ctx.r3.u64 = uint64_t(fallback);
      return;
    }
  }
  // Ultrawide (ultrawide.cpp): the lighting width grows with the picture (1120 of 1280 -> 1440 of 1680: 1470 to the
  // nearest whole tile), so the 3D image keeps about the game's shape instead of being stretched sideways; never past
  // the picture's whole tiles.
  if (const uint32_t width = picture) {
    if (GuestString(key) == "max_lighting_resolution_width") {
      const uint32_t game = ctx.r3.u32;
      const uint32_t wide = std::clamp((game * width / 1280 + 40) / 80 * 80, 80u, std::max(max_tiles, 80u));
      REXLOG_INFO("wwof: ultrawide: max_lighting_resolution_width {} (the game's {})", wide, game);
      ctx.r3.u64 = wide;
      return;
    }
  }
  const int32_t by_hand = REXCVAR_GET(vsync_interval);
  const int32_t wanted = by_hand >= 0 ? by_hand : IntervalFor(REXCVAR_GET(frame_rate));
  if (wanted < 0) return;
  if (GuestString(key) != "vsync_interval") return;
  REXLOG_INFO("wwof: frame_rate {}: vsync_interval {} (dieselx.cfg has {}), limiter {}", REXCVAR_GET(frame_rate),
              wanted, int32_t(ctx.r3.u32), LimitFor(REXCVAR_GET(frame_rate)));
  ctx.r3.u64 = uint64_t(uint32_t(wanted));
}

// D3D Swap (calls VdSwap): the frame limiter first.
REX_HOOK_RAW(sub_827D8390) {
  wwof::pad_prompts::Update();
  wwof::pacing::BeforeSwap(LimitFor(REXCVAR_GET(frame_rate)));
  __imp__sub_827D8390(ctx, base);
}
