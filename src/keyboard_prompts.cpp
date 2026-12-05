// wwof - keyboard and mouse button prompts that follow the key binds (5 Dec).
//
// The native renderer paints prompts/keyboard.txt's pictures over the game's Xbox button textures while
// --pad_prompts_active is 2 (native patch 0098; pad_prompts.cpp sets 2 while the keyboard or mouse is in use). That
// list isn't shipped: each time the game starts, this writes it from prompts/keyboard_layout.txt (where each pad
// button sits on each texture) and the keys bound to those buttons (keybind_a = "Space,Return" ...), so a rebound key
// shows on the next start. The key pictures are prompts/kb/<Key>.png, and <Key>_wide.png for keys with a long name
// (SPACE, SHIFT), drawn by tools/make_kb_keys.py; LMB/RMB/MMB are mice, an unbound button or unknown key shows "?".
//
// Where a key goes:
// - The first key of a bind ("Space,Return" -> Space). "Shift+W" shows both keys side by side.
// - In a rect wider than 1.5:1 (the bumper cells) or on a whole picture (layout's "picture": tutorials), the wide
//   picture is used. On a picture a wide key keeps the rect's height and grows sideways, away from the texture's other
//   buttons, staying on the texture; anywhere else it is fitted into the rect (the game crops those cells).
// - @dpad / @lstick (the D-pad or stick on its own): the four keys as an inverted T.
// - "glow": a red glow (kb/glow_red) over the rect, the key a little smaller inside it.
// - mode "stretch": each key is stretched over the rect (keeps the pad button's shape, e.g. an animated bead).
// - "clear": the rect is cleared first (a clear-only line), then the keys are drawn.
// - "erase <x0> <y0> <x1> <y1>" lines: the ellipse inside the rect is cleared (a round bead and its glow on a
//   tutorial picture, so its rim doesn't show around the key; renderer patch 0310). Put them before the draws.
// keyboard.txt is rewritten only when it changes; the renderer reads it once, when the first prompt texture loads,
// so a rebind from the settings screen shows after a restart.
#ifndef WWOF_KEYBOARD_PROMPTS_TEST
#include "generated/default/wwof_pch.h"
#endif

#include "keyboard_prompts.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

#ifndef WWOF_KEYBOARD_PROMPTS_TEST
#include <filesystem>
#include <iterator>

#include <rex/cvar.h>
#include <rex/logging.h>
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif
#endif

namespace wwof::keyboard_prompts {

namespace {

struct Rect {
  double x0, y0, x1, y1;
  double w() const { return x1 - x0; }
  double h() const { return y1 - y0; }
};

struct Draw {
  Rect rect;
  std::string button;
  std::string mode;
  bool clear = false, glow = false;
  bool erase = false;  // "erase" line: the ellipse in the rect is cleared (renderer patch 0310's clear_round)
};

std::string Trim(std::string s) {
  const auto a = s.find_first_not_of(" \t\r\n");
  if (a == std::string::npos) return {};
  return s.substr(a, s.find_last_not_of(" \t\r\n") - a + 1);
}

// The keys of a bind's first entry: "Space,Return" -> {Space}; "Shift+W" -> {Shift, W}; "" -> {}.
std::vector<std::string> FirstKeys(const std::string& bind) {
  std::string first = bind;
  if (const auto comma = first.find(','); comma != std::string::npos) first = first.substr(0, comma);
  std::vector<std::string> keys;
  std::stringstream in(first);
  std::string key;
  while (std::getline(in, key, '+'))
    if (!(key = Trim(key)).empty()) keys.push_back(key);
  return keys;
}

struct Builder {
  const KeyOf& key_of;
  const SizeOf& size_of;
  std::ostringstream out;

  bool Has(const std::string& image) {
    const auto [w, h] = size_of(image);
    return w > 0 && h > 0;
  }
  double Aspect(const std::string& image) {
    const auto [w, h] = size_of(image);
    return w > 0 && h > 0 ? double(w) / h : 1.0;
  }
  std::string Picture(const std::string& key, bool wide) {
    if (wide && Has("kb/" + key + "_wide")) return "kb/" + key + "_wide";
    if (Has("kb/" + key)) return "kb/" + key;
    return "kb/unknown";
  }
  std::string SinglePicture(const std::string& button) {
    const auto keys = FirstKeys(key_of(button));
    return Picture(keys.empty() ? "unknown" : keys.back(), false);
  }
  void Line(const Rect& r, const std::string& image, const char* mode, bool clear) {
    out << "draw " << std::lround(r.x0) << ' ' << std::lround(r.y0) << ' ' << std::lround(r.x1) << ' '
        << std::lround(r.y1) << ' ' << image << ' ' << mode << (clear ? " clear" : "") << '\n';
  }

  // Four keys as an inverted T, fitted into r.
  void Cluster(const Rect& r, const std::string& base) {
    const double k = std::min(r.w() / 3, r.h() / 2);
    const double x = r.x0 + (r.w() - 3 * k) / 2, y = r.y0 + (r.h() - 2 * k) / 2, g = k * 0.03;
    Line({x + k + g, y + g, x + 2 * k - g, y + k - g}, SinglePicture(base + "_up"), "fit", false);
    Line({x + g, y + k + g, x + k - g, y + 2 * k - g}, SinglePicture(base + "_left"), "fit", false);
    Line({x + k + g, y + k + g, x + 2 * k - g, y + 2 * k - g}, SinglePicture(base + "_down"), "fit", false);
    Line({x + 2 * k + g, y + k + g, x + 3 * k - g, y + 2 * k - g}, SinglePicture(base + "_right"), "fit", false);
  }

  void Texture(const std::string& header, bool picture, int tex_w, int tex_h, const std::vector<Draw>& draws) {
    out << '\n' << header << '\n';
    for (size_t i = 0; i < draws.size(); ++i) {
      const Draw& d = draws[i];
      Rect r = d.rect;
      if (d.erase) {
        Line(r, "-", "fit clear_round", false);
        continue;
      }
      if (d.clear) Line(r, "-", "fit", true);
      if (d.button == "dpad" || d.button == "lstick") {
        Cluster(r, d.button);
        continue;
      }
      if (d.glow) {
        Line(r, "kb/glow_red", "stretch", false);
        const double kx = r.w() * 0.15, ky = r.h() * 0.15;
        r = {r.x0 + kx, r.y0 + ky, r.x1 - kx, r.y1 - ky};
      }
      std::vector<std::string> keys = FirstKeys(key_of(d.button));
      if (keys.empty()) keys.push_back("unknown");
      if (d.mode == "stretch") {
        // Take the pad button's own shape (a squashed, tilted bead in an animation): each key stretched over its
        // share of the rect, side by side.
        const bool wide_keys = r.w() / r.h() / double(keys.size()) > 1.5;
        double x = r.x0;
        const double share = r.w() / double(keys.size());
        for (const std::string& key : keys) {
          Line({x, r.y0, x + share, r.y1}, Picture(key, wide_keys), "stretch", false);
          x += share;
        }
        continue;
      }
      const bool wide = picture || r.w() / r.h() > 1.5;
      std::vector<std::string> images;
      std::vector<double> aspects;
      const double gap = 0.06;
      double row = 0;
      for (const std::string& key : keys) {
        images.push_back(Picture(key, wide));
        aspects.push_back(Aspect(images.back()));
        row += aspects.back() + (images.size() > 1 ? gap : 0);
      }
      Rect box;
      if (picture && row > r.w() / r.h()) {
        // Keep the height, grow sideways away from the other buttons, stay on the texture.
        const double h = r.h(), w = h * row, cx = (r.x0 + r.x1) / 2;
        double x0 = cx - w / 2;
        for (size_t j = 0; j < draws.size(); ++j) {
          if (j == i) continue;
          const Rect& o = draws[j].rect;
          if (o.y0 >= r.y1 || o.y1 <= r.y0) continue;
          if ((o.x0 + o.x1) / 2 < cx)
            x0 = std::max(x0, o.x1 + 1);
          else
            x0 = std::min(x0, o.x0 - 1 - w);
        }
        // ... but always over the whole rect, so none of the pad button shows beside it.
        x0 = std::clamp(x0, std::min(r.x1 - w, r.x0), r.x0);
        x0 = std::clamp(x0, 0.0, std::max(0.0, tex_w - w));
        box = {x0, r.y0, x0 + w, r.y1};
      } else {
        const double h = std::min(r.h(), r.w() / row), w = h * row;
        box = {r.x0 + (r.w() - w) / 2, r.y0 + (r.h() - h) / 2, r.x0 + (r.w() + w) / 2, r.y0 + (r.h() + h) / 2};
      }
      (void)tex_h;
      double x = box.x0;
      for (size_t k = 0; k < images.size(); ++k) {
        const double w = box.h() * aspects[k];
        Line({x, box.y0, x + w, box.y1}, images[k], "fit", false);
        x += w + box.h() * gap;
      }
    }
  }
};

}  // namespace

std::string Build(const std::string& layout, const KeyOf& key_of, const SizeOf& size_of) {
  Builder b{key_of, size_of, {}};
  b.out << "# Written by the game from prompts/keyboard_layout.txt and the key binds (src/keyboard_prompts.cpp) each\n"
           "# time it starts: edits here are overwritten. Read by the native renderer for keyboard and mouse play.\n";
  std::istringstream in(layout);
  std::string line, header;
  bool picture = false;
  int tex_w = 0, tex_h = 0;
  std::vector<Draw> draws;
  auto flush = [&] {
    if (!header.empty()) b.Texture(header, picture, tex_w, tex_h, draws);
    header.clear();
    draws.clear();
  };
  while (std::getline(in, line)) {
    line = Trim(line);
    if (line.empty() || line[0] == '#') continue;
    std::istringstream words(line);
    std::string kind;
    words >> kind;
    if (kind == "texture") {
      flush();
      std::string name, hash, format, word;
      words >> name >> tex_w >> tex_h >> hash >> format;
      picture = false;
      while (words >> word) picture |= word == "picture";
      header = "texture " + name + ' ' + std::to_string(tex_w) + ' ' + std::to_string(tex_h) + ' ' + hash + ' ' + format;
    } else if (kind == "erase" && !header.empty()) {
      Draw d;
      d.erase = true;
      words >> d.rect.x0 >> d.rect.y0 >> d.rect.x1 >> d.rect.y1;
      draws.push_back(d);
    } else if (kind == "draw" && !header.empty()) {
      Draw d;
      std::string button, word;
      words >> d.rect.x0 >> d.rect.y0 >> d.rect.x1 >> d.rect.y1 >> button >> d.mode;
      if (button.size() < 2 || button[0] != '@') continue;
      d.button = button.substr(1);
      while (words >> word) {
        d.clear |= word == "clear";
        d.glow |= word == "glow";
      }
      draws.push_back(d);
    }
  }
  flush();
  return b.out.str();
}

#ifndef WWOF_KEYBOARD_PROMPTS_TEST

namespace {

std::vector<std::filesystem::path> PromptDirs() {  // as the renderer looks (native patch 0021)
  std::vector<std::filesystem::path> dirs{"prompts", "assets/prompts"};
#ifdef _WIN32
  wchar_t exe[MAX_PATH] = {};
  const DWORD n = GetModuleFileNameW(nullptr, exe, MAX_PATH);
  if (n && n < MAX_PATH) dirs.push_back(std::filesystem::path(exe).parent_path() / "prompts");
#endif
  return dirs;
}

// A PNG's size from its header, or 0 x 0.
std::pair<int, int> PngSize(const std::filesystem::path& path) {
  std::ifstream f(path, std::ios::binary);
  unsigned char h[24] = {};
  if (!f.read(reinterpret_cast<char*>(h), sizeof h) || h[1] != 'P' || h[2] != 'N' || h[3] != 'G') return {0, 0};
  auto be = [&](int o) { return int(h[o]) << 24 | int(h[o + 1]) << 16 | int(h[o + 2]) << 8 | int(h[o + 3]); };
  return {be(16), be(20)};
}

std::string ReadFile(const std::filesystem::path& path) {
  std::ifstream f(path, std::ios::binary);
  return std::string((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
}

}  // namespace

void Write() {
  for (const std::filesystem::path& dir : PromptDirs()) {
    std::error_code ec;
    if (!std::filesystem::exists(dir / "keyboard_layout.txt", ec)) continue;
    const std::string layout = ReadFile(dir / "keyboard_layout.txt");
    const KeyOf key_of = [](const std::string& button) { return rex::cvar::GetFlagByName("keybind_" + button); };
    const SizeOf size_of = [&dir](const std::string& image) { return PngSize(dir / (image + ".png")); };
    const std::string list = Build(layout, key_of, size_of);
    const std::filesystem::path target = dir / "keyboard.txt";
    if (ReadFile(target) != list) {
      std::ofstream f(target, std::ios::binary | std::ios::trunc);
      f << list;
      if (!f) {
        REXLOG_WARN("keyboard prompts: couldn't write {}", target.string());
        return;
      }
      REXLOG_INFO("keyboard prompts: wrote {} from the key binds", target.string());
    }
    std::string summary;
    for (const char* b : {"a", "b", "x", "y", "left_shoulder", "right_shoulder", "left_trigger", "right_trigger",
                          "start", "back"})
      summary += std::string(summary.empty() ? "" : ", ") + b + " " + rex::cvar::GetFlagByName(std::string("keybind_") + b);
    REXLOG_INFO("keyboard prompts: {}", summary);
    return;
  }
  REXLOG_INFO("keyboard prompts: no prompts/keyboard_layout.txt, keyboard play shows the pad's buttons");
}

#endif

}  // namespace wwof::keyboard_prompts
