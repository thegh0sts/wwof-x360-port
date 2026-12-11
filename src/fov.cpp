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

#include "generated/default/wwof_pch.h"

#include <algorithm>
#include <cstdint>
#include <cstring>

#include <rex/cvar.h>
#include <rex/hook.h>
#include <rex/system/kernel_state.h>
#include <rex/system/xmemory.h>

REXCVAR_DEFINE_DOUBLE(fov_scale, 1.0, "Video",
                      "Field of view multiplier: 1.0 is the game's own, 1.2 a fifth wider (every camera, in proportion)");

REX_EXTERN(__imp__sub_825B4A28);
REX_EXTERN(__imp__sub_825B4AD0);

namespace {

constexpr uint32_t kFovOffset = 372;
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

// Runs the original with the camera's angle widened, then puts the angle back.
template <typename Original>
void Widened(PPCContext& ctx, uint8_t* base, Original original) {
  const double scale = REXCVAR_GET(fov_scale);
  if (scale == 1.0 || !(scale > 0.25 && scale < 4.0) || !ctx.r3.u32) {
    original(ctx, base);
    return;
  }
  float* field = FovField(ctx.r3.u32);
  const float fov = LoadBE(field);
  if (!(fov > 0.0f && fov < 3.1f)) {  // not an angle we know how to widen
    original(ctx, base);
    return;
  }
  StoreBE(field, std::min(float(fov * scale), std::max(fov, kMaxFov)));
  original(ctx, base);
  StoreBE(field, fov);
}

}  // namespace

// Camera projection matrix (r3 = camera).
REX_HOOK_RAW(sub_825B4A28) { Widened(ctx, base, __imp__sub_825B4A28); }

// Camera view frustum (r3 = camera).
REX_HOOK_RAW(sub_825B4AD0) { Widened(ctx, base, __imp__sub_825B4AD0); }
