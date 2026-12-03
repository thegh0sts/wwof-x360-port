// wwof - frame rate option (--vsync_interval), read where the game reads its own dieselx.cfg.
//
// The engine reads `vsync_interval` from dieselx.cfg ([xbox] section, 1 on the disc) through its config's integer
// getter sub_82550208 (r3 = config, r4 = std::string* key, r5 = default; returns the value), called from the render
// device setup at 0x8229C5F8 (stored at +4 of its settings; `vsync_threshold` follows at +8). It is the number of
// display refreshes per game frame: 1 = 60 FPS, 2 = 30 FPS, 0 = don't wait (uncapped; tested 3 Dec: runs uncapped,
// nothing misbehaving seen yet). This overrides the value without touching the game's files:
//   vsync_interval = -1  the game's own (dieselx.cfg), default
//   vsync_interval = 0   uncapped
//   vsync_interval = 1   60 FPS
//   vsync_interval = 2   30 FPS
#include "generated/default/wwof_pch.h"

#include <cstdint>
#include <string>

#include <rex/cvar.h>
#include <rex/hook.h>
#include <rex/logging.h>
#include <rex/system/kernel_state.h>
#include <rex/system/xmemory.h>

REXCVAR_DEFINE_INT32(vsync_interval, -1, "GPU",
                     "Frame rate: display refreshes per game frame (0 = uncapped, 1 = 60 FPS, 2 = 30 FPS, -1 = the "
                     "game's dieselx.cfg)");

REX_EXTERN(__imp__sub_82550208);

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

}  // namespace

REX_HOOK_RAW(sub_82550208) {
  const uint32_t key = ctx.r4.u32;
  __imp__sub_82550208(ctx, base);
  const int32_t wanted = REXCVAR_GET(vsync_interval);
  if (wanted < 0) return;
  if (GuestString(key) != "vsync_interval") return;
  REXLOG_INFO("wwof: vsync_interval {} (dieselx.cfg has {})", wanted, int32_t(ctx.r3.u32));
  ctx.r3.u64 = uint64_t(uint32_t(wanted));
}
