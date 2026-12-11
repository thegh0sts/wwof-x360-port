// wwof - skip the logo videos at start-up (--skip_intro, off by default; the launcher's "Skip intro videos").
//
// The start-up videos are played by a Lua script, data\lib\setups\loading\BootupEnvironment.lua (compiled: in the
// boot bundle as BootupEnvironment.luc, big-endian Lua 5.1 bytecode). Its main chunk builds
//
//     intro_list = { "UniversalLogo_1280_720.bik", "WBIELogo_1280_720.bik", "TopcowLogo_1280_720.bik",
//                    "grin_logo.bik", "legal_screen.bik" }
//
// and its update() plays them one after another from data/movies/ (A or START skips one after half a second; the
// last waits for the start-up loading, NewLoadingEnvironment's "load_done", then sets "intro_finished"). An empty
// list would never set "intro_finished" (update only finishes from a playing video), so the list keeps the legal
// screen: the four logos go, the short legal notice stays (it also covers the start-up loading, as the logos did).
//
// How: when luaU_undump (sub_826AC888; f_parser sub_826B40B8 picks it for a binary chunk, see menu_quit.cpp) is
// handed that chunk, the seven instructions that build the list are changed in the chunk's buffer, in place (same
// size): the first LOADK loads the legal screen's constant instead of Universal's, and SETLIST stores 1 value
// instead of 5. Matched by the exact instruction words and the script's name in the chunk, so a different build of
// the script is left alone (logged). Found 11 Dec 2026 (BootupEnvironment.luc disassembled: main 18-25).

#include "generated/default/wwof_pch.h"

#include <cstdint>
#include <cstring>

#include <rex/cvar.h>
#include <rex/hook.h>
#include <rex/logging.h>
#include <rex/system/kernel_state.h>
#include <rex/system/xmemory.h>

REXCVAR_DEFINE_BOOL(skip_intro, false, "UI",
                    "Skip the logo videos at start-up (Universal, WBIE, Top Cow, GRIN); the legal screen stays");

REX_EXTERN(__imp__sub_826AC888);

namespace {

rex::memory::Memory* Mem() { return rex::system::kernel_state()->memory(); }

uint32_t Load32(uint32_t guest) { return __builtin_bswap32(*Mem()->TranslateVirtual<const uint32_t*>(guest)); }

// main 18-24 of BootupEnvironment.luc, as stored (big-endian words):
//   NEWTABLE 0 5 0; LOADK 1..5 K10..K14 (the five file names); SETLIST 0 5 1
constexpr uint32_t kListCode[] = {0x0280000a, 0x00028041, 0x0002c081, 0x000300c1,
                                  0x00034101, 0x00038141, 0x02804022};
constexpr uint32_t kLoadLegal = 0x00038041;  // LOADK 1 K14 ("legal_screen.bik")
constexpr uint32_t kSetListOne = 0x00804022; // SETLIST 0 1 1
constexpr char kScriptName[] = "BootupEnvironment.lua";

uint32_t ReadBE(const uint8_t* p) { return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | p[3]; }
void WriteBE(uint8_t* p, uint32_t v) {
  p[0] = uint8_t(v >> 24);
  p[1] = uint8_t(v >> 16);
  p[2] = uint8_t(v >> 8);
  p[3] = uint8_t(v);
}

bool Contains(const uint8_t* data, uint32_t n, const char* text) {
  const size_t len = std::strlen(text);
  if (n < len) return false;
  for (uint32_t i = 0; i + len <= n; ++i)
    if (std::memcmp(data + i, text, len) == 0) return true;
  return false;
}

void PatchChunk(uint32_t zio) {
  const uint32_t n = Load32(zio), p = Load32(zio + 4);
  if (!n || !p || n > 1u << 20) return;
  uint8_t* data = Mem()->TranslateVirtual<uint8_t*>(p);
  if (!Contains(data, n, kScriptName)) return;
  constexpr uint32_t kWords = sizeof(kListCode) / sizeof(kListCode[0]);
  for (uint32_t i = 0; i + kWords * 4 <= n; ++i) {
    bool match = true;
    for (uint32_t w = 0; w < kWords && match; ++w) match = ReadBE(data + i + w * 4) == kListCode[w];
    if (!match) continue;
    WriteBE(data + i + 4, kLoadLegal);
    WriteBE(data + i + (kWords - 1) * 4, kSetListOne);
    REXLOG_INFO("skip_intro: start-up logo videos skipped (the legal screen stays)");
    return;
  }
  REXLOG_WARN("skip_intro: {} doesn't have the expected intro list; the logo videos play", kScriptName);
}

}  // namespace

// luaU_undump(lua_State* r3, ZIO* r4, Mbuffer* r5, const char* name r6): loads a compiled chunk.
REX_HOOK_RAW(sub_826AC888) {
  if (REXCVAR_GET(skip_intro)) PatchChunk(ctx.r4.u32);
  __imp__sub_826AC888(ctx, base);
}
