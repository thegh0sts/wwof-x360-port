// wwof - wider field of view (--fov_scale, 1.0 = the game's own; the launcher's "Field of view").
//
// The engine's camera (Diesel; its Lua face has set_fov / fov / aspect_ratio / width_multiplier / near_range /
// far_range, bound at 0x825F4300...) keeps its field of view in radians at +372 (set_fov stores degrees * pi/180
// there, sub_825F8B20), with near +380, far +384, aspect ratio +388 and width multiplier +392. Each camera update
// (sub_825D7300's calls at 0x825D7324 / 0x825D732C) rebuilds from them:
//   sub_825B4A28  the projection matrix: tan(fov / 2) -> m00 = 1 / (width_multiplier * tan), m11 = aspect / tan
//                 (so the angle is the horizontal one);
//   sub_825B4AD0  the view frustum used for culling (perspective cameras: the same tan, aspect and near/far).
// Both are hooked: the camera's angle is multiplied by fov_scale while they run and put back after, so the picture
// and the culling widen together, and every camera keeps its own changes (aiming zoom, cutscenes) in proportion. The
// game's scripts reading fov back see their own value. Capped at 150 degrees.
// Found 11 Dec 2026 (set_fov binding -> field +372 -> the only readers in the camera class).
//
// Ultrawide (ultrawide.cpp): the cameras keep the game's own aspect ratio (+388, 16:9) on a wider picture, which
// stretched the world (user 11 Dec 19:14). While the two run, the aspect becomes the picture's (width / 720) and the
// horizontal angle grows to match (tan(angle/2) times the aspects' ratio), so the vertical view stays the game's and
// the sides open up ("Hor+").

#include "generated/default/wwof_pch.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <mutex>
#include <utility>
#include <vector>

#include <rex/logging.h>

#include <rex/cvar.h>
#include <rex/hook.h>
#include <rex/system/kernel_state.h>
#include <rex/system/xmemory.h>

REXCVAR_DEFINE_DOUBLE(fov_scale, 1.0, "Video",
                      "Field of view multiplier: 1.0 is the game's own, 1.2 a fifth wider (every camera, in proportion)");

REX_EXTERN(__imp__sub_825B4A28);
uint32_t WwofPictureWidth();  // ultrawide.cpp
REX_EXTERN(__imp__sub_825B4AD0);

namespace {

constexpr uint32_t kFovOffset = 372;
constexpr uint32_t kAspectOffset = 388;
constexpr uint32_t kMultiplierOffset = 392;
constexpr float kMaxFov = 150.0f * 3.14159265f / 180.0f;

float* FovField(uint32_t camera) {
  return rex::system::kernel_state()->memory()->TranslateVirtual<float*>(camera + kFovOffset);
}

float LoadBE(const float* p) {
  uint32_t bits;
  std::memcpy(&bits, p, 4);
  bits = __builtin_bswap32(bits);
  float v;
  std::memcpy(&v, &bits, 4);
  return v;
}

void StoreBE(float* p, float v) {
  uint32_t bits;
  std::memcpy(&bits, &v, 4);
  bits = __builtin_bswap32(bits);
  std::memcpy(p, &bits, 4);
}

// Diagnostic (ultrawide, 11 Dec): each distinct camera shape once (the first 24), to see which cameras the game
// draws the world with and what aspect / width multiplier they carry.
void LogCamera(uint32_t camera, float fov, float aspect) {
  static std::mutex lock;
  static std::vector<std::pair<uint32_t, uint32_t>> seen;
  const float multiplier = LoadBE(rex::system::kernel_state()->memory()->TranslateVirtual<float*>(camera + 392));
  uint32_t a_bits, m_bits;
  std::memcpy(&a_bits, &aspect, 4);
  std::memcpy(&m_bits, &multiplier, 4);
  std::lock_guard<std::mutex> guard(lock);
  if (seen.size() >= 24) return;
  for (const auto& s : seen)
    if (s.first == a_bits && s.second == m_bits) return;
  seen.emplace_back(a_bits, m_bits);
  REXLOG_INFO("fov: camera {:08X} fov {:.1f} deg, aspect {:.4f}, width multiplier {:.4f}{}", camera,
              fov * 57.29578f, aspect, multiplier,
              (aspect * multiplier > 1.2f && aspect * multiplier < 2.0f) ? " (widened)" : "");
}

// Runs the original with the camera's angle widened (and, ultrawide, its aspect matched to the picture), then puts
// both back.
template <typename Original>
void Widened(PPCContext& ctx, uint8_t* base, Original original) {
  double scale = REXCVAR_GET(fov_scale);
  if (!(scale > 0.25 && scale < 4.0)) scale = 1.0;
  const uint32_t width = WwofPictureWidth();
  if ((scale == 1.0 && !width) || !ctx.r3.u32) {
    original(ctx, base);
    return;
  }
  float* field = FovField(ctx.r3.u32);
  float* aspect_field = rex::system::kernel_state()->memory()->TranslateVirtual<float*>(ctx.r3.u32 + kAspectOffset);
  const float fov = LoadBE(field), aspect = LoadBE(aspect_field);
  // The picture's shape for this camera is aspect x width multiplier (m11 / m00): the game's gameplay camera is
  // 4/3 x 4/3 = 16:9 (log 11 Dec 20:02).
  const float multiplier =
      LoadBE(rex::system::kernel_state()->memory()->TranslateVirtual<float*>(ctx.r3.u32 + kMultiplierOffset));
  const float shape = aspect * multiplier;
  if (!(fov > 0.0f && fov < 3.1f)) {  // not an angle we know how to widen
    original(ctx, base);
    return;
  }
  if (width) LogCamera(ctx.r3.u32, fov, aspect);
  double wanted = fov * scale;
  // Ultrawide: only cameras with a screen-like shape (the game's 16:9 or 4:3), not render-to-texture ones. tan(angle/2)
  // and the aspect both grow by k = picture / shape: the vertical scale (aspect / tan) stays the game's and the
  // picture's shape becomes the screen's. (The first version grew them by picture / aspect, ignoring the width
  // multiplier: the gameplay camera came out a third too wide.)
  const bool wide = width && shape > 1.2f && shape < 2.0f && multiplier > 0.0f;
  if (wide) {
    const double k = (width / 720.0) / shape;
    wanted = 2.0 * std::atan(std::tan(wanted / 2.0) * k);
    StoreBE(aspect_field, float(aspect * k));
  }
  StoreBE(field, std::min(float(wanted), std::max(fov, kMaxFov)));
  original(ctx, base);
  StoreBE(field, fov);
  if (wide) StoreBE(aspect_field, aspect);
}

}  // namespace

// Camera projection matrix (r3 = camera).
REX_HOOK_RAW(sub_825B4A28) { Widened(ctx, base, __imp__sub_825B4A28); }

// Camera view frustum (r3 = camera).
REX_HOOK_RAW(sub_825B4AD0) { Widened(ctx, base, __imp__sub_825B4AD0); }
