// wwof - Bink video fix (--bink_rewatch, on by default) and frame-buffer trace (diagnostic, --bink_trace=true).
//
// FIX: for every video the game frees its six Bink plane buffers (XPhysicalFree) and allocates them again at the same
// addresses (Create_Bink_textures, sub_8254B390). After that the renderer's write watch on frame-buffer set B was lost
// for good (the free / re-allocate reset the pages' protection while the watch flag stayed set; xmemory.h warns that
// this disables a watch "forever"), so the renderer kept drawing set B from its old copy: from the second video on,
// every other frame showed a previous video (the legal screen) or black. Bink did write both sets (trace, 3 Dec 17:50).
// Right after each plane is created we fire any watch left on its range (TriggerPhysicalMemoryCallbacks) and arm a new
// one (EnablePhysicalMemoryAccessCallbacks), so Bink's next write to it tells the renderer to reload the plane.
// (First try, trigger only: nothing was watched any more, so nothing fired: 3 Dec 17:57.)
//
// TRACE:
// The menu background and the splash videos flash on every other frame: Bink decodes into two frame-buffer sets
// (A, B) and the game draws them alternately, but set B keeps an old video's picture (the legal screen) while set A
// gets the new frames (resolve dumps, 3 Dec 2026). This logs, for every video:
//   - each plane the game's Create_Bink_textures makes (sub_8254B390, RAD's binktextures sample): size, the CPU
//     address from XPhysicalAlloc (what Bink writes), its physical address, and the texture's base address (what the
//     GPU reads);
//   - the BINKFRAMEBUFFERS struct handed to BinkRegisterFrameBuffers (sub_82C00160);
// and then, from a watcher thread, every 500 ms for 20 s: a hash of each plane read through the CPU's virtual view
// and through the physical view the GPU uses, plus Bink's FrameNum. A plane whose two hashes differ is an aliasing
// problem; a plane whose hashes never change is one Bink isn't writing.

#include "generated/default/wwof_pch.h"

#include <atomic>
#include <chrono>
#include <cstdint>
#include <mutex>
#include <thread>
#include <vector>

#include <rex/cvar.h>
#include <rex/hook.h>
#include <rex/logging.h>
#include <rex/system/kernel_state.h>
#include <rex/system/xmemory.h>
#include <rex/thread/mutex.h>

REXCVAR_DEFINE_BOOL(bink_trace, false, "Debug", "Log Bink frame buffers and watch their contents (video flicker)");
REXCVAR_DEFINE_BOOL(bink_rewatch, true, "GPU",
                    "Re-arm the renderer's write watch on Bink frame buffers when a video opens (fixes flashing videos)");

REX_EXTERN(__imp__sub_8254B390);
REX_EXTERN(__imp__sub_82C00160);

namespace {

struct Plane {
  uint32_t width, height, format;
  uint32_t texture;  // guest D3D texture object
  uint32_t cpu;      // XPhysicalAlloc result: where Bink writes
  uint32_t phys;     // its physical address
  uint32_t gpu;      // texture fetch constant base: where the GPU reads
  uint32_t size;
};

std::mutex g_lock;
std::vector<Plane> g_planes;   // the current video's planes (watched)
std::vector<Plane> g_pending;  // planes made since the last BinkRegisterFrameBuffers
uint32_t g_framebuffers = 0;
std::atomic<uint32_t> g_generation{0};

rex::memory::Memory* Mem() { return rex::system::kernel_state()->memory(); }

uint32_t Load32(uint32_t guest) {
  return __builtin_bswap32(*Mem()->TranslateVirtual<const uint32_t*>(guest));
}

uint64_t Hash(const uint8_t* p, uint32_t n) {
  uint64_t h = 1469598103934665603ull;
  for (uint32_t i = 0; i < n; ++i) h = (h ^ p[i]) * 1099511628211ull;
  return h;
}

void Watch(uint32_t generation) {
  for (int tick = 0; tick < 40 && g_generation.load() == generation; ++tick) {
    std::this_thread::sleep_for(std::chrono::milliseconds(500));
    std::vector<Plane> planes;
    uint32_t fb;
    {
      std::lock_guard<std::mutex> guard(g_lock);
      planes = g_planes;
      fb = g_framebuffers;
    }
    if (g_generation.load() != generation) return;
    std::string line;
    for (size_t i = 0; i < planes.size(); ++i) {
      const Plane& p = planes[i];
      const uint32_t n = p.size < 0x10000 ? p.size : 0x10000;
      // Skip the first and last quarter: the middle of the picture changes in every video frame.
      const uint32_t off = p.size > 4 * n ? (p.size / 2) & ~0xFFFu : 0;
      const uint64_t hv = Hash(Mem()->TranslateVirtual<const uint8_t*>(p.cpu + off), n);
      const uint64_t hg = Hash(Mem()->TranslatePhysical<const uint8_t*>(p.phys + off), n);
      line += fmt::format(" [{} {:08X}{} {:04X}]", i, p.gpu, hv == hg ? "" : " DIFF", hv & 0xFFFF);
    }
    REXLOG_INFO("bink watch {} t={:.1f}s FrameNum {}:{}", generation, (tick + 1) * 0.5,
                fb ? Load32(fb + 20) : 0, line);
  }
}

}  // namespace

// Create one plane texture: r3 width, r4 height, r5 format; out *r6 texture, *r7 memory, *r8 pitch, *r9 size.
REX_HOOK_RAW(sub_8254B390) {
  const uint32_t w = ctx.r3.u32, h = ctx.r4.u32, fmt_ = ctx.r5.u32;
  const uint32_t out_tex = ctx.r6.u32, out_mem = ctx.r7.u32, out_pitch = ctx.r8.u32, out_size = ctx.r9.u32;
  __imp__sub_8254B390(ctx, base);
  bool rewatched = false;
  if (ctx.r3.u32 != 0 && REXCVAR_GET(bink_rewatch)) {
    const uint32_t cpu = Load32(out_mem), size = Load32(out_size);
    if (cpu && size) {
      // First fire any watch still set (drops the renderer's copy), then arm a fresh one: the page may already have
      // lost its watch while the renderer still believes it is watched (then nothing fires and nothing reloads).
      rewatched = Mem()->TriggerPhysicalMemoryCallbacks(rex::thread::global_critical_region::AcquireDirect(), cpu,
                                                        size, true, false);
      const uint32_t phys = Mem()->GetPhysicalAddress(cpu);
      if (phys != UINT32_MAX) Mem()->EnablePhysicalMemoryAccessCallbacks(phys, size, true, false);
    }
  }
  if (!REXCVAR_GET(bink_trace)) return;
  if (ctx.r3.u32 == 0) {
    REXLOG_INFO("bink plane {}x{} fmt {:08X}: failed", w, h, fmt_);
    return;
  }
  Plane p{};
  p.width = w;
  p.height = h;
  p.format = fmt_;
  p.texture = Load32(out_tex);
  p.cpu = Load32(out_mem);
  p.phys = Mem()->GetPhysicalAddress(p.cpu);
  p.gpu = p.texture ? (Load32(p.texture + 32) & 0xFFFFF000u) : 0;
  p.size = Load32(out_size);
  const uint32_t pitch = Load32(out_pitch);
  {
    std::lock_guard<std::mutex> guard(g_lock);
    g_pending.push_back(p);
  }
  REXLOG_INFO(
      "bink plane {}x{} fmt {:08X}: texture {:08X} cpu {:08X} (physical {:08X}) gpu {:08X} size {:X} pitch {} "
      "fetch {:08X} {:08X} {:08X}{}",
      w, h, fmt_, p.texture, p.cpu, p.phys, p.gpu, p.size, pitch, p.texture ? Load32(p.texture + 28) : 0,
      p.texture ? Load32(p.texture + 32) : 0, p.texture ? Load32(p.texture + 36) : 0,
      rewatched ? " (was still watched: callbacks triggered)" : "");
}

// BinkRegisterFrameBuffers(bink r3, BINKFRAMEBUFFERS* r4).
REX_HOOK_RAW(sub_82C00160) {
  const uint32_t fb = ctx.r4.u32;
  __imp__sub_82C00160(ctx, base);
  if (!REXCVAR_GET(bink_trace) || !fb) return;
  const uint32_t total = Load32(fb);
  std::string dump;
  for (uint32_t i = 0; i < 6 && i * 4 < 24; ++i) dump += fmt::format(" {:08X}", Load32(fb + i * 4));
  REXLOG_INFO("bink register frame buffers {:08X}: total {} header{}", fb, total, dump);
  for (uint32_t f = 0; f < total && f < 4; ++f) {
    const uint32_t fr = fb + 24 + f * 48;
    REXLOG_INFO("bink   frame {}: Y {:08X} pitch {} | cR {:08X} pitch {} | cB {:08X} pitch {} | A {:08X}", f,
                Load32(fr + 4), Load32(fr + 8), Load32(fr + 16), Load32(fr + 20), Load32(fr + 28),
                Load32(fr + 32), Load32(fr + 40));
  }
  uint32_t generation;
  {
    std::lock_guard<std::mutex> guard(g_lock);
    g_framebuffers = fb;
    // Create_Bink_textures runs just before BinkRegisterFrameBuffers: its planes are this video's.
    g_planes.swap(g_pending);
    g_pending.clear();
    generation = ++g_generation;
  }
  std::thread(Watch, generation).detach();
}
