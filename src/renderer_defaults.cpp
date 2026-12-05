// wwof - renderer switches this game needs, set before the SDK and the native renderer start.
//
// The SDK and native renderer patches are shared with the other ports and read BOTS_GFX_* environment switches.
// A few defaults may be wrong for Wanted; this sets them before main() (a static initializer), unless the switch is
// already set by hand, so a test can still change each one.
//
// BOTS_GFX_RESOLVE_GPU_WRITTEN=0: native patch 0303 (resolve destinations marked GPU-written, meant to stop the menu
// and light flicker) also stops the splash and menu videos (user 5 Dec 16:54: "splash and menu videos didn't play").
// The menu's video path resolves to 1E291000 and then the CPU writes that range too (log: "texture 1E291000 written
// by the CPU"); with the pages watched as valid, that write drops the resolve image and the draw falls back to guest
// memory. Off until that is understood; the flicker stays meanwhile (it is rare at the SDK's 64 pages).
//
// BOTS_GFX_RESOLVE_KEEP_FRAMES=1000000000: native patch 0304 drops a resolve image on a widened CPU write only when it
// was resolved more than this many frames ago (its default, 4, was a safety margin for memory reused by the CPU).
// The pause menu's background is the game frame copied once at the pause and then drawn for as long as the menu is
// open, so after 4 frames any nearby CPU write dropped it and the menu drew raw guest memory: coloured garbage
// (user 5 Dec 18:21, rare: it needs a CPU write in the image's 256 KB blocks while paused). A resolve image is now
// dropped only when the CPU writes its own pages (or a new resolve replaces it).
//
// History, so it isn't tried again:
// BOTS_GFX_INVALIDATION_PAGES=16 (SDK own 0031, from 007) was the default from 4 Dec 23:45 to 5 Dec 16:30, for the
// menu flicker. It stopped the flicker but broke every Bink video: the main and pause menus' backgrounds and the
// cutscenes stayed black, with the decoder's frame buffers showing as grey dashes along the bottom (user 5 Dec 15:50
// to 16:24; =1 was the same; =64, the SDK's own default, plays them again, 16:30). The video frame textures are only
// reloaded because a CPU write nearby is widened over them (the decoder's own writes evidently aren't seen page by
// page), so narrowing the widening left them on their first, black frame. The flicker is fixed instead by
// native-plugin/patches/0303-resolve-gpu-written.patch (resolve destinations marked GPU-written, which the widening
// never covers), but see above: it's off for now.
#include <cstdlib>

namespace {

[[maybe_unused]] void DefaultSwitch(const char* name, const char* value) {
  if (std::getenv(name)) return;  // set by hand: keep it
#ifdef _WIN32
  _putenv_s(name, value);  // also sets the process environment, which the renderer DLL reads
#else
  setenv(name, value, 0);
#endif
}

[[maybe_unused]] const bool kDefaults = [] {
  DefaultSwitch("BOTS_GFX_RESOLVE_GPU_WRITTEN", "0");
  DefaultSwitch("BOTS_GFX_RESOLVE_KEEP_FRAMES", "1000000000");
  return true;
}();

}  // namespace
