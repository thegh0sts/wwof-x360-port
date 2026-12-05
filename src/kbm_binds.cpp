// wwof - default keyboard and mouse binds for the SDK's keyboard/mouse pad (--mnk_mode, --mnk_mouse), from 007's
// src/kbm_binds.cpp (5 Dec).
//
// The 360 pad layout (StrategyWiki "Controls"): left stick move, right stick camera/aim, A cover (and cover to cover),
// B melee, X reload, Y acrobatic move, LT aim, RT fire, LB switch weapons, RB curve bullet (hold, steer, release to
// fire), START pause, BACK objective.
// The PC version's own keys (compiled/x360/settings/default_controls1.xmb, its <pc> section, read 5 Dec): WASD move,
// mouse look, left mouse fire, right mouse aim, Space cover / evade / confirm / skip cutscene, Shift curve bullet,
// R reload, E melee (and kill shield, cancel fire), Q acrobatic move (start free movement, turn corner), F enhanced
// quick move, Tab switch weapon, T objectives (hud), Esc pause, Backspace back in menus, arrows in menus.
// On the pad E's human shield is Y, so it's on Q/F here. Return is also A for menus.
// The right stick and its click have no keys: the mouse moves the stick (mnk_mouse, sensitivity mnk_sensitivity).
// Only binds still at the SDK's compiled-in default are set, so the command line, the config file and the Rebind
// screen win.
#include "generated/default/wwof_pch.h"

#include <iterator>
#include <string_view>
#include <utility>

#include <rex/cvar.h>
#include <rex/logging.h>

namespace wwof::kbm_binds {

void SetDefaults() {
  static constexpr std::pair<std::string_view, std::string_view> kBinds[] = {
      {"keybind_lstick_up", "W"},          {"keybind_lstick_down", "S"},
      {"keybind_lstick_left", "A"},        {"keybind_lstick_right", "D"},
      {"keybind_lstick_press", ""},        {"keybind_rstick_press", ""},
      {"keybind_rstick_up", ""},           {"keybind_rstick_down", ""},
      {"keybind_rstick_left", ""},         {"keybind_rstick_right", ""},
      {"keybind_right_trigger", "LMB"},    {"keybind_left_trigger", "RMB"},
      {"keybind_right_shoulder", "Shift"}, {"keybind_left_shoulder", "Tab"},
      {"keybind_a", "Space,Return"},       {"keybind_b", "E,Backspace"},
      {"keybind_x", "R"},                  {"keybind_y", "Q,F"},
      {"keybind_dpad_up", "Up"},           {"keybind_dpad_down", "Down"},
      {"keybind_dpad_left", "Left"},       {"keybind_dpad_right", "Right"},
      {"keybind_back", "T"},               {"keybind_start", "Escape"},
  };
  int set = 0;
  for (const auto& [name, keys] : kBinds) {
    if (rex::cvar::GetFlagSource(name) != rex::cvar::Source::kDefault) continue;
    if (rex::cvar::SetFlagByName(name, keys)) ++set;
  }
  REXLOG_INFO("keyboard binds: {} of {} set to Wanted's defaults (the rest came from the config or command line)", set,
              std::size(kBinds));
}

}  // namespace wwof::kbm_binds
