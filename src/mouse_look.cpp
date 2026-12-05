// wwof - mouse look for keyboard and mouse play (--mnk_mode --mnk_mouse), 5 Dec.
//
// Direct mouse look (user 15:40: "the mouse shouldn't go through controller, should be direct"). The SDK keeps the
// mouse's raw counts for us (rex::input::mnk::SetMouseDirect) instead of turning them into a right-stick push, and
// they go straight into the player camera's angles:
//   The stick reaches the camera as Camera_Modes.luc update_focus_points -> director:input(x, -y, 0); the director's
//   camera controllers ("c" and "t", Camera_GetSet.luc) turn by it at rotation_speed. Their class (vtable
//   0x820113A0) is the only one with rotation_speed: set_parameter sub_8222BF78 stores rotation_speed +0x2C,
//   tilt_speed +0x30, rotation_angle +0x3C and tilt_angle +0x40 (both in radians: x 0.0174533 at 0x820052E0),
//   absolute +0x44, min_rotation +0x48, max_rotation +0x4C, min_tilt +0x50, max_tilt +0x54. Its update, vtable slot
//   2, sub_82227CA8(r3 = ?, r4 = the controller), reads +0x3C/+0x40, adds the turn and clamps, and stores them back
//   (0x82227F70, 0x82228158/0x82228160).
//   So before each controller's update the mouse's movement since the last frame is added to +0x3C/+0x40: once per
//   controller per frame (a controller seen twice starts the next frame's batch), yaw only where rotation_speed is
//   set and tilt only where tilt_speed is (two of the four in play have tilt_speed 0, and their tilt ran off to -3.6
//   when it was added anyway, log 15:51); the controller's own update clamps. Mouse right is a smaller rotation angle
//   (tested 15:45). Turn per count: mouse_look_scale degrees x mnk_sensitivity (the launcher's slider);
//   mouse_look_flip_x / mouse_invert flip the directions. Movement from while no camera ran (100 ms or more: menus,
//   loading, cutscenes) is dropped: it came all at once as a 100-degree snap on the first frame of play (log 15:51).
// Where the direct turn doesn't take, the mouse moves the right stick instead (the SDK's old way, by the mouse's
// speed: mouse_look_deadzone up to full at mouse_look_full_speed counts a second): the turret (user 16:01: "mouse
// stuck on turret section"; its camera follows the gun, which only the stick aims, so the added angle is thrown
// away), and wherever no camera controller runs. Whether it took is measured after each update: how far the angles
// moved against how far they were pushed, over the last half second of movement; below a third, the stick (and no
// more push, or the two would add up). Back to direct when the cameras change: another set of controllers, or other
// speeds or limits (the turret sets its own).
// Curving a bullet: while RB is held (Shift, or a pad's RB) the mouse steers the arc instead: it moves the right
// stick to a place and it stays there (full at mouse_curve_range counts), and the camera doesn't turn. The game's
// curve script (PlayerCurveWeapon.luc, check_end, line 222) shoots when RB (alternate_fire) is let go only if the
// right stick (curve_aim) or the left (move) is still pushed at that moment, else it cancels, so the arc's stick stays
// mouse_curve_release ms after RB is let go (user 15:39: curving good). The stick is written in the game's only pad
// read, the XInputGetState wrapper sub_829C7F70 (a `b` to the XamInputGetState thunk 0x82BFECBC).
// Only player 1 (user 0), where the SDK puts the keyboard and mouse. A pad's own right stick still turns the camera.
#include "generated/default/wwof_pch.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <mutex>
#include <unordered_set>

#include <rex/cvar.h>
#include <rex/hook.h>
#include <rex/input/mnk/mnk_input_driver.h>
#include <rex/logging.h>
#include <rex/system/kernel_state.h>
#include <rex/system/xmemory.h>

REXCVAR_DEFINE_BOOL(mouse_look, true, "Input",
                    "Mouse look: turn the camera directly (off: the SDK's mouse moves the right stick instead)");
REXCVAR_DEFINE_INT32(mouse_look_test, 0, "Input",
                     "Mouse look, for finding a fault: 1 never turns on the SDK's direct mouse, 2 never writes the "
                     "pad's sticks, 4 never writes the camera's angles (add them up)");
REXCVAR_DEFINE_DOUBLE(mouse_look_scale, 0.03, "Input",
                      "Mouse look: degrees the camera turns per mouse count at mnk_sensitivity 1");
REXCVAR_DEFINE_BOOL(mouse_look_flip_x, false, "Input", "Mouse look: turn the other way left and right");
REXCVAR_DEFINE_BOOL(mouse_invert, false, "Input", "Mouse look: moving the mouse up looks down");
REXCVAR_DEFINE_DOUBLE(mouse_look_deadzone, 0.25, "Input",
                      "Mouse on the right stick (turret): the smallest push for any movement (past the game's dead zone)");
REXCVAR_DEFINE_DOUBLE(mouse_look_full_speed, 2500.0, "Input",
                      "Mouse on the right stick (turret): counts a second for a full push at mnk_sensitivity 1");
REXCVAR_DEFINE_DOUBLE(mouse_curve_range, 400.0, "Input",
                      "Curving a bullet (RB held): mouse counts for the arc's full bend at mnk_sensitivity 1");
REXCVAR_DEFINE_DOUBLE(mouse_curve_release, 300.0, "Input",
                      "Curving a bullet: ms the arc's stick stays after RB is let go (the game reads it to shoot)");

REX_EXTERN(__imp__sub_829C7F70);
REX_EXTERN(__imp__sub_82227CA8);

namespace {

using Clock = std::chrono::steady_clock;

constexpr uint16_t kRightShoulder = 0x0200;
constexpr double kFull = 32767.0;
constexpr double kDegToRad = 0.017453292519943295;
constexpr double kStickTau = 0.025;  // s, smoothing of the mouse's speed for the stick

rex::memory::Memory* Mem() { return rex::system::kernel_state()->memory(); }

uint16_t LoadU16(uint32_t a) { return __builtin_bswap16(*Mem()->TranslateVirtual<const uint16_t*>(a)); }
int16_t LoadS16(uint32_t a) { return int16_t(LoadU16(a)); }
bool Test(int bit);
void StoreS16(uint32_t a, int16_t v) {
  if (Test(2)) return;
  *Mem()->TranslateVirtual<uint16_t*>(a) = __builtin_bswap16(uint16_t(v));
}
float LoadF32(uint32_t a) {
  uint32_t u = __builtin_bswap32(*Mem()->TranslateVirtual<const uint32_t*>(a));
  float f;
  std::memcpy(&f, &u, 4);
  return f;
}
void StoreF32(uint32_t a, float f) {
  if (Test(4)) return;
  uint32_t u;
  std::memcpy(&u, &f, 4);
  *Mem()->TranslateVirtual<uint32_t*>(a) = __builtin_bswap32(u);
}
double Seconds(Clock::time_point a, Clock::time_point b) { return std::chrono::duration<double>(b - a).count(); }

bool Active() {
  return REXCVAR_GET(mouse_look) && REXCVAR_QUERY(bool, mnk_mode) && REXCVAR_QUERY(bool, mnk_mouse);
}
double Sensitivity() { return std::max(0.01, REXCVAR_QUERY(double, mnk_sensitivity)); }

std::mutex g_mutex;
bool g_direct_on = false;

// Curving.
bool g_curving = false;
double g_px = 0.0, g_py = 0.0;  // the held stick, -1..1 (y down)
Clock::time_point g_released{};

// Direct: this frame's turn, and the controllers that have had it.
double g_frame_dx = 0.0, g_frame_dy = 0.0;
std::unordered_set<uint32_t> g_turned;
Clock::time_point g_last_turn{};
// Whether the direct turn takes: pushed vs moved (dot products), fading over ~0.5 s of movement.
double g_pushed = 0.0, g_moved = 0.0;
bool g_use_stick = false;
uint64_t g_sig = 0, g_last_sig = 0, g_stick_sig = 0;  // the cameras: building this frame's, last frame's, at the switch

// Stick: counts waiting for the pad read, and the smoothed speed (counts a second, y down).
double g_stick_dx = 0.0, g_stick_dy = 0.0;
double g_vx = 0.0, g_vy = 0.0;
Clock::time_point g_last_read{};

bool Test(int bit) { return (REXCVAR_GET(mouse_look_test) & bit) != 0; }

void EnsureDirect() {
  if (g_direct_on || Test(1)) return;
  rex::input::mnk::SetMouseDirect(true);
  g_direct_on = true;
  REXLOG_INFO("mouse look: direct (camera angles from the mouse's counts; curving: held stick while RB is down)");
}

void SetUseStick(bool on, const char* why) {
  if (g_use_stick == on) return;
  g_use_stick = on;
  REXLOG_INFO("mouse look: {} ({})", on ? "on the right stick" : "direct", why);
}

// The stick's push for the mouse's speed, x right / y up, stick units.
void StickPush(double dt, double& out_x, double& out_y) {
  const double fade = std::exp(-dt / kStickTau);
  g_vx = g_vx * fade + g_stick_dx / kStickTau;
  g_vy = g_vy * fade + g_stick_dy / kStickTau;
  g_stick_dx = g_stick_dy = 0.0;
  out_x = out_y = 0.0;
  const double speed = std::hypot(g_vx, g_vy);
  const double full = std::max(1.0, REXCVAR_GET(mouse_look_full_speed)) / Sensitivity();
  if (speed < 0.02 * full) return;
  const double dz = std::clamp(REXCVAR_GET(mouse_look_deadzone), 0.0, 0.95);
  const double shaped = dz + (1.0 - dz) * std::min(speed / full, 1.0);
  const double flip = REXCVAR_GET(mouse_look_flip_x) ? -1.0 : 1.0;
  out_x = flip * g_vx / speed * shaped * kFull;
  out_y = (REXCVAR_GET(mouse_invert) ? 1.0 : -1.0) * g_vy / speed * shaped * kFull;
}

}  // namespace

// XInputGetState(user, flags, X_INPUT_STATE*): +4 buttons, +12 right stick x, +14 y (big-endian).
REX_HOOK_RAW(sub_829C7F70) {
  const uint32_t user = ctx.r3.u32;
  const uint32_t state = ctx.r5.u32;
  __imp__sub_829C7F70(ctx, base);
  if (user != 0 || ctx.r3.u32 != 0 || !state || !Active()) return;

  std::lock_guard lock(g_mutex);
  EnsureDirect();
  const auto now = Clock::now();
  const double dt = g_last_read.time_since_epoch().count() ? std::clamp(Seconds(g_last_read, now), 0.0, 0.25) : 0.0;
  g_last_read = now;
  const bool rb = (LoadU16(state + 4) & kRightShoulder) != 0;

  // Curving: the arc's held stick.
  if (rb) {
    if (!g_curving) {
      g_px = g_py = 0.0;
      g_curving = true;
      rex::input::mnk::ConsumeMouseDelta(nullptr, nullptr);  // the camera's, not the arc's
      g_stick_dx = g_stick_dy = g_vx = g_vy = 0.0;
    }
    float dx = 0.0f, dy = 0.0f;
    rex::input::mnk::ConsumeMouseDelta(&dx, &dy);
    const double range = std::max(1.0, REXCVAR_GET(mouse_curve_range)) / Sensitivity();
    g_px += dx / range;
    g_py += dy / range;
    const double m = std::hypot(g_px, g_py);
    if (m > 1.0) g_px /= m, g_py /= m;
  } else if (g_curving) {
    g_curving = false;
    g_released = now;
  }
  if (g_px != 0.0 || g_py != 0.0) {
    const bool holding = rb || Seconds(g_released, now) * 1000.0 < std::max(0.0, REXCVAR_GET(mouse_curve_release));
    if (holding) {
      StoreS16(state + 12, int16_t(std::clamp(g_px * kFull, -kFull, kFull)));
      StoreS16(state + 14, int16_t(std::clamp(-g_py * kFull, -kFull, kFull)));
      return;
    }
    g_px = g_py = 0.0;
  }

  // No camera controller running: the pad read takes the mouse itself, for the stick.
  const bool no_camera = Seconds(g_last_turn, now) > 0.1;
  if (no_camera) {
    float dx = 0.0f, dy = 0.0f;
    rex::input::mnk::ConsumeMouseDelta(&dx, &dy);
    g_stick_dx += dx;
    g_stick_dy += dy;
  }
  if (!g_use_stick && !no_camera) {
    g_stick_dx = g_stick_dy = g_vx = g_vy = 0.0;
    return;
  }
  double mx = 0.0, my = 0.0;
  StickPush(dt, mx, my);
  const double px = LoadS16(state + 12), py = LoadS16(state + 14);
  if (std::hypot(mx, my) > std::hypot(px, py)) {
    StoreS16(state + 12, int16_t(std::clamp(mx, -kFull, kFull)));
    StoreS16(state + 14, int16_t(std::clamp(my, -kFull, kFull)));
  }
}

// The camera controller's update (r4 = the controller): the mouse's turn goes into its angles first.
REX_HOOK_RAW(sub_82227CA8) {
  const uint32_t cam = ctx.r4.u32;
  if (!cam || !Active()) {
    __imp__sub_82227CA8(ctx, base);
    return;
  }
  double a0 = 0.0, t0 = 0.0, dyaw = 0.0, dtilt = 0.0;
  {
    std::lock_guard lock(g_mutex);
    EnsureDirect();
    const auto now = Clock::now();
    const bool stale = Seconds(g_last_turn, now) > 0.1;
    g_last_turn = now;
    if (g_turned.count(cam) || g_turned.empty() || stale) {  // a new frame
      g_turned.clear();
      g_last_sig = g_sig;
      g_sig = 0;
      if (g_use_stick && (stale || g_last_sig != g_stick_sig)) {
        SetUseStick(false, "the cameras changed");
        g_pushed = g_moved = 0.0;
      }
      float dx = 0.0f, dy = 0.0f;
      if (!g_curving) rex::input::mnk::ConsumeMouseDelta(&dx, &dy);
      if (stale) dx = dy = 0.0f;
      g_stick_dx += dx;  // for the stick, when the direct turn doesn't take
      g_stick_dy += dy;
      const double k = REXCVAR_GET(mouse_look_scale) * kDegToRad * Sensitivity();
      g_frame_dx = -dx * k * (REXCVAR_GET(mouse_look_flip_x) ? -1.0 : 1.0);
      g_frame_dy = dy * k * (REXCVAR_GET(mouse_invert) ? -1.0 : 1.0);
    }
    g_turned.insert(cam);
    uint64_t h = cam;
    for (uint32_t off = 0x44; off <= 0x54; off += 4) {  // absolute and the limits (the speeds change every frame)
      uint32_t u;
      const float f = LoadF32(cam + off);
      std::memcpy(&u, &f, 4);
      h = h * 0x100000001B3ull ^ u;
    }
    g_sig += h * 0x9E3779B97F4A7C15ull;  // order doesn't matter
    a0 = LoadF32(cam + 0x3C);
    t0 = LoadF32(cam + 0x40);
    if (!g_use_stick && LoadF32(cam + 0x2C) != 0.0f) dyaw = g_frame_dx;
    if (!g_use_stick && LoadF32(cam + 0x30) != 0.0f) dtilt = g_frame_dy;
    if (dyaw != 0.0) StoreF32(cam + 0x3C, float(a0 + dyaw));
    if (dtilt != 0.0) StoreF32(cam + 0x40, float(t0 + dtilt));
  }

  __imp__sub_82227CA8(ctx, base);

  if (dyaw == 0.0 && dtilt == 0.0) return;
  std::lock_guard lock(g_mutex);
  // How much of the push the update kept (a turn by the stick, which is ours when the stick is in use, adds to it;
  // the clamps at the controller's limits take from it).
  const double moved_yaw = LoadF32(cam + 0x3C) - a0, moved_tilt = LoadF32(cam + 0x40) - t0;
  const double pushed = dyaw * dyaw + dtilt * dtilt;
  const double moved = std::clamp((moved_yaw * dyaw + moved_tilt * dtilt) / pushed, -1.0, 2.0) * pushed;
  constexpr double kFade = 0.97;  // per pushed update: about half a second of movement
  g_pushed = g_pushed * kFade + pushed;
  g_moved = g_moved * kFade + moved;
  if (g_pushed > 1e-6 && g_moved / g_pushed < 0.33) {
    SetUseStick(true, "the camera didn't keep the mouse's turn");
    g_stick_sig = g_last_sig;
    g_pushed = g_moved = 0.0;
  }
  static int logged = 0;
  if (logged < 8) {
    ++logged;
    REXLOG_INFO("mouse look: controller {:08X} pushed {:.4f}/{:.4f} kept {:.4f}/{:.4f} speed {:.2f}/{:.2f} limits "
                "{:.2f}..{:.2f} {:.2f}..{:.2f}",
                cam, dyaw, dtilt, moved_yaw, moved_tilt, LoadF32(cam + 0x2C), LoadF32(cam + 0x30), LoadF32(cam + 0x48),
                LoadF32(cam + 0x4C), LoadF32(cam + 0x50), LoadF32(cam + 0x54));
  }
}
