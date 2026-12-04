// wwof - renderer switches this game needs, set before the SDK and the native renderer start.
//
// The SDK and native renderer patches are shared with the other ports and read BOTS_GFX_* environment switches.
// A few defaults are wrong for Wanted; this sets them before main() (a static initializer), unless the switch is
// already set by hand, so a test can still change each one.
//
// BOTS_GFX_INVALIDATION_PAGES=16 (SDK own 0031, from 007): menu flicker. The pause and main menus' background is a
// Bink video: each video frame is converted on the GPU into a 1280x720 image at 15254000 (resolve), then drawn. The
// video's frame buffers sit right after that image (e.g. 155EC000). When the CPU writes them, the SDK widens the
// write to its whole 256 KB block (64 pages) so neighbouring data is re-uploaded at once, skipping only pages marked
// GPU-written, and the native renderer never marks its resolve images that way. So the widened write covered the end
// of the video image, the renderer dropped its resolve image there (ProcessInvalidations: "a resolve destination the
// CPU wrote over") and the draw read stale guest memory instead: black or old menu frames, every 2-3 frames, after a
// few pause presses (the buffers are reallocated each time). Trace 4 Dec 23:18: the background draw sampled
// 15254000 as "tex" on the bad frames, "rt" on the good ones. 16 pages (64 KB) keeps the widening off the image;
// 007 measured no cost for 16 (1 was unusable there: ~1,000 write faults a frame). Tested 4 Dec 23:26 (=1) and
// 23:28 (=16): no flicker. The proper fix, for later and for all ports: the renderer marks resolve destinations
// GPU-written so the SDK never widens over them.
#include <cstdlib>

namespace {

void DefaultSwitch(const char* name, const char* value) {
  if (std::getenv(name)) return;  // set by hand: keep it
#ifdef _WIN32
  _putenv_s(name, value);  // also sets the process environment, which the renderer DLL reads
#else
  setenv(name, value, 0);
#endif
}

[[maybe_unused]] const bool kDefaults = [] {
  DefaultSwitch("BOTS_GFX_INVALIDATION_PAGES", "16");
  return true;
}();

}  // namespace
