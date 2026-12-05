// wwof - keyboard and mouse prompts from the key binds (keyboard_prompts.cpp).
#pragma once

#include <functional>
#include <string>
#include <utility>

namespace wwof::keyboard_prompts {

// keybind_<button>'s value for a pad button name ("a", "left_shoulder", "lstick_up" ...).
using KeyOf = std::function<std::string(const std::string& button)>;
// A picture's size in pixels by its name under prompts/ ("kb/Space"), 0 x 0 when there is none.
using SizeOf = std::function<std::pair<int, int>(const std::string& image)>;

// keyboard.txt's text for a keyboard_layout.txt and the binds.
std::string Build(const std::string& layout, const KeyOf& key_of, const SizeOf& size_of);

// Writes prompts/keyboard.txt from prompts/keyboard_layout.txt and the current binds (at startup, after the binds'
// defaults are set and before the renderer loads its lists).
void Write();

}  // namespace wwof::keyboard_prompts
