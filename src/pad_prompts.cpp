// wwof - PlayStation button pictures with a PlayStation pad (from the 007: Quantum of Solace port, 4 Dec).
//
// Every button picture the game shows (menus, HUD hints, tutorial boxes) comes from one 1024x512 DXT5 texture, the
// button sheet 187246D05987AB94, plus seven 256x256 tutorial pictures with an A or B bead drawn in. With a DualShock
// or DualSense connected, the native renderer paints our own PlayStation pictures over them as it loads them
// (native-plugin/patches/0014, 0021, 0022), as listed in prompts/playstation.txt by the hash of the game's texture
// (found with a BOTS_GFX_DUMP_TEXTURES run, patch 0020); the pictures are drawn by tools/make_ps_buttons.py. Which
// pad is connected comes from the SDK (rex::input::ConnectedPadStyle, SDK patches 0010/0027); this passes the choice
// on through --pad_prompts_active, read by the renderer each frame.
//
// --pad_prompts=auto         PlayStation pictures while a PlayStation pad is the one connected (default)
// --pad_prompts=xbox         always the game's own
// --pad_prompts=playstation  always PlayStation's
// With no pad connected (one unplugged before the next is plugged in) the last pad's pictures stay.
//
// Keyboard and mouse: not done yet. The renderer would show prompts/keyboard.txt in mode 2 (native patch 0098), but
// WWOF has no keyboard pictures, so mode 2 is never set and keyboard play keeps the pad's pictures.
//
// Called once a frame from the D3D Swap hook (frame_rate.cpp).
#include "generated/default/wwof_pch.h"

#include <cstdint>
#include <string>

#include <rex/cvar.h>
#include <rex/input/pad_style.h>
#include <rex/logging.h>

REXCVAR_DEFINE_STRING(pad_prompts, "auto", "Input",
                      "Button prompts: auto (PlayStation buttons with a PlayStation pad), xbox, playstation");
REXCVAR_DEFINE_INT32(pad_prompts_active, 0, "Input",
                     "The buttons the prompts show now, 0 Xbox, 1 PlayStation; set by the game for the renderer");

namespace wwof::pad_prompts {

void Update() {
  static rex::input::PadStyle last_pad = rex::input::PadStyle::kXbox;
  if (const auto style = rex::input::ConnectedPadStyle(); style != rex::input::PadStyle::kNone) last_pad = style;
  const std::string mode = REXCVAR_GET(pad_prompts);
  const bool ps = mode == "playstation" || (mode == "auto" && last_pad == rex::input::PadStyle::kPlayStation);
  const int32_t active = ps ? 1 : 0;
  if (REXCVAR_GET(pad_prompts_active) != active) {
    REXCVAR_SET(pad_prompts_active, active);
    REXLOG_INFO("pad_prompts: {}", ps ? "PlayStation buttons" : "Xbox buttons");
  }
}

}  // namespace wwof::pad_prompts
