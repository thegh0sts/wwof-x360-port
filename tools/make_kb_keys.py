# tools/make_kb_keys.py: draws keyboard and mouse prompt pictures for Wanted: Weapons of Fate, in the style of the
# game's white RB/LB/RT/LT buttons (texture 187246D05987AB94): a glossy white cap with a dark rim, a grey skirt below
# and a heavy black label. Our own art, no game assets (Pillow + an OFL font, Archivo Black).
#
#   keycap(label, wide=False)   a key: square, or as wide as the label needs
#   symbol_key(kind)            square keys with a symbol: space, shift, enter, up, down, left, right
#   mouse(button)               a mouse with one button lit: lmb, rmb, mmb
#   cluster(keys)               four keys as an inverted T (WASD, the arrows)
#
# Drawn at 4x and scaled down; the renderer crops each picture to its opaque part and fits it into the rect.
import os

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

S = 4
FONTS = ["ArchivoBlack-Regular.ttf", os.path.join(os.path.dirname(__file__), "ArchivoBlack-Regular.ttf"),
         "/usr/share/fonts/truetype/google-fonts/ofl/archivoblack/ArchivoBlack-Regular.ttf",
         "C:/Windows/Fonts/ariblk.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]

RIM = (22, 22, 24)
SKIRT_TOP, SKIRT_BOT = (178, 180, 184), (104, 106, 112)
FACE_TOP, FACE_BOT = (255, 255, 255), (214, 216, 220)
INK = (38, 38, 42)
LIT_TOP, LIT_BOT = (255, 214, 92), (232, 140, 20)


def font(px):
    for f in FONTS:
        try:
            return ImageFont.truetype(f, px)
        except OSError:
            pass
    raise SystemExit("no font found")


def vgrad(w, h, top, bot):
    g = Image.linear_gradient("L").resize((w, h))
    return Image.composite(Image.new("RGB", (w, h), bot), Image.new("RGB", (w, h), top), g)


def layer(rgb, mask):
    if isinstance(rgb, tuple):
        rgb = Image.new("RGB", mask.size, rgb)
    return Image.merge("RGBA", (*rgb.split(), mask))


def rr_mask(size, box, r):
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rounded_rectangle(box, r, fill=255)
    return m


def cap(w, h, face_rgb=None):
    """An empty key, w x h at 1x: returns (4x image, face box at 4x)."""
    W, H = w * S, h * S
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    t = int(min(W, H) * 0.045)  # rim
    r = int(min(W, H) * 0.2)
    # soft drop shadow
    sh = rr_mask((W, H), (t, t * 2, W - t, H - 1), r).filter(ImageFilter.GaussianBlur(t))
    img.alpha_composite(layer((0, 0, 0), sh.point(lambda v: v * 120 // 255)))
    img.alpha_composite(layer(RIM, rr_mask((W, H), (0, 0, W - 1, H - 1), r)))
    inner = (t, t, W - 1 - t, H - 1 - t)
    img.alpha_composite(layer(vgrad(W, H, SKIRT_TOP, SKIRT_BOT), rr_mask((W, H), inner, r - t)))
    # the top face: inset, taller margin below (the skirt shows more at the bottom)
    side, top, bot = int(min(W, H) * 0.09), int(min(W, H) * 0.07), int(min(W, H) * 0.17)
    fb = (t + side, t + top, W - 1 - t - side, H - 1 - t - bot)
    fm = rr_mask((W, H), fb, int(r * 0.75))
    img.alpha_composite(layer(face_rgb or vgrad(W, H, FACE_TOP, FACE_BOT), fm))
    # gloss on the upper half of the face
    gl = rr_mask((W, H), (fb[0] + 2 * S, fb[1] + 2 * S, fb[2] - 2 * S, (fb[1] + fb[3]) // 2), int(r * 0.6))
    img.alpha_composite(layer((255, 255, 255), ImageChops.multiply(gl.filter(ImageFilter.GaussianBlur(3 * S)), fm)
                              .point(lambda v: v * 150 // 255)))
    return img, fb


def ink_text(img, box, text, max_frac=0.62):
    """Centre text in box, as large as fits (height at most max_frac of the face)."""
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    px = int(bh * max_frac)
    while px > 8:
        f = font(px)
        l, t, r, b = f.getbbox(text)
        if r - l <= bw * 0.86:
            break
        px -= 2
    l, t, r, b = f.getbbox(text)
    x = x0 + (bw - (r - l)) / 2 - l
    y = y0 + (bh - (b - t)) / 2 - t
    ImageDraw.Draw(img).text((x, y), text, font=f, fill=INK)


def keycap(label, wide=False, out_h=96):
    """A key with a text label. wide: as wide as the label wants (Space, Shift), else square."""
    if wide:
        f = font(int(out_h * 0.36))
        l, _, r, _ = f.getbbox(label)
        w = max(out_h, int((r - l) * 1.0 + out_h * 0.62))
    else:
        w = out_h
    img, fb = cap(w, out_h)
    ink_text(img, fb, label, 0.5 if len(label) > 1 else 0.66)
    return img.resize((w, out_h), Image.LANCZOS)


def symbol_key(kind, out=96):
    img, (x0, y0, x1, y1) = cap(out, out)
    d = ImageDraw.Draw(img)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    a = (x1 - x0) * 0.3
    lw = int(a * 0.28)
    if kind in ("up", "down", "left", "right"):
        tri = {"up": [(cx, cy - a), (cx + a, cy + a * 0.7), (cx - a, cy + a * 0.7)],
               "down": [(cx, cy + a), (cx + a, cy - a * 0.7), (cx - a, cy - a * 0.7)],
               "left": [(cx - a, cy), (cx + a * 0.7, cy - a), (cx + a * 0.7, cy + a)],
               "right": [(cx + a, cy), (cx - a * 0.7, cy - a), (cx - a * 0.7, cy + a)]}[kind]
        d.polygon(tri, fill=INK)
    elif kind == "space":  # the open box of a space bar
        d.line([(cx - a * 1.1, cy - a * 0.35), (cx - a * 1.1, cy + a * 0.45), (cx + a * 1.1, cy + a * 0.45),
                (cx + a * 1.1, cy - a * 0.35)], fill=INK, width=lw, joint="curve")
    elif kind == "shift":  # outlined up arrow
        p = [(cx, cy - a * 1.05), (cx + a * 0.95, cy - a * 0.05), (cx + a * 0.42, cy - a * 0.05),
             (cx + a * 0.42, cy + a * 0.95), (cx - a * 0.42, cy + a * 0.95), (cx - a * 0.42, cy - a * 0.05),
             (cx - a * 0.95, cy - a * 0.05)]
        d.line(p + [p[0]], fill=INK, width=int(lw * 0.8), joint="curve")
    elif kind == "enter":
        d.line([(cx + a * 0.8, cy - a * 0.9), (cx + a * 0.8, cy + a * 0.2), (cx - a * 0.6, cy + a * 0.2)], fill=INK,
               width=lw, joint="curve")
        d.polygon([(cx - a * 1.05, cy + a * 0.2), (cx - a * 0.45, cy - a * 0.3), (cx - a * 0.45, cy + a * 0.7)],
                  fill=INK)
    return img.resize((out, out), Image.LANCZOS)


def mouse(button, out=96):
    """A mouse, the given button (lmb/rmb/mmb) lit orange. Taller than wide, like the RT/LT pictures."""
    w, h = int(out * 0.74), out
    W, H = w * S, h * S
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    t = int(W * 0.055)
    body = (0, 0, W - 1, H - 1)
    rad = int(W * 0.48)
    sh = rr_mask((W, H), (t, t * 2, W - t, H - 1), rad).filter(ImageFilter.GaussianBlur(t))
    img.alpha_composite(layer((0, 0, 0), sh.point(lambda v: v * 120 // 255)))
    img.alpha_composite(layer(RIM, rr_mask((W, H), body, rad)))
    inner = rr_mask((W, H), (t, t, W - 1 - t, H - 1 - t), rad - t)
    img.alpha_composite(layer(vgrad(W, H, FACE_TOP, SKIRT_BOT), inner))
    split = int(H * 0.44)
    gap = max(2, int(t * 0.7))
    cx = W // 2
    halves = {"lmb": (t, t, cx - gap, split), "rmb": (cx + gap, t, W - 1 - t, split)}
    if button in halves:
        m = Image.new("L", (W, H), 0)
        ImageDraw.Draw(m).rectangle(halves[button], fill=255)
        img.alpha_composite(layer(vgrad(W, H, LIT_TOP, LIT_BOT), ImageChops.multiply(m, inner)))
    d = ImageDraw.Draw(img)
    d.line([(t, split), (W - t, split)], fill=RIM, width=gap * 2)
    d.line([(cx, t), (cx, split)], fill=RIM, width=gap * 2)
    ww, wh = int(W * 0.13), int(H * 0.17)
    wb = (cx - ww // 2, int(split * 0.42), cx + ww // 2, int(split * 0.42) + wh)
    d.rounded_rectangle(wb, ww // 2, fill=LIT_BOT if button == "mmb" else (90, 92, 98), outline=RIM, width=gap)
    return img.resize((w, h), Image.LANCZOS)


def cluster(keys, out=96):
    """Four keys as an inverted T: keys = (up, left, down, right) pictures (square)."""
    k = out // 2 - 2
    img = Image.new("RGBA", (k * 3 + 4, k * 2 + 2), (0, 0, 0, 0))
    up, left, down, right = [p.resize((k, k), Image.LANCZOS) for p in keys]
    img.alpha_composite(up, (k + 2, 0))
    for i, p in enumerate((left, down, right)):
        img.alpha_composite(p, (i * (k + 2), k + 2))
    return img


# --- the full set: prompts/kb/<Key>.png (square) and <Key>_wide.png, one per key name the SDK's binds accept ----------
# (rex::ui keybinds.cpp's table). src/keyboard_prompts.cpp picks them by the binds when the game starts.

SYMBOLS = {"Space": "space", "Shift": "shift", "Return": "enter", "NumpadEnter": "enter", "Up": "up", "Down": "down",
           "Left": "left", "Right": "right"}
SQUARE = {"Escape": "ESC", "Tab": "TAB", "Backspace": "BKSP", "Control": "CTRL", "Alt": "ALT", "CapsLock": "CAPS",
          "Delete": "DEL", "Insert": "INS", "Home": "HOME", "End": "END", "PageUp": "PGUP", "PageDown": "PGDN",
          "PrintScreen": "PRSC", "Pause": "PAUS", "NumLock": "NMLK", "ScrollLock": "SCLK", "NumpadPlus": "N+",
          "NumpadMinus": "N-", "NumpadStar": "N*", "NumpadSlash": "N/", "Backtick": "`", "Minus": "-", "Plus": "=",
          "Comma": ",", "Period": ".", "Semicolon": ";", "Slash": "/", "Backslash": "\\", "LBracket": "[",
          "RBracket": "]", "Quote": "'"}
SQUARE.update({f"Numpad{i}": f"N{i}" for i in range(10)})
WIDE = {"Space": "SPACE", "Shift": "SHIFT", "Return": "ENTER", "NumpadEnter": "ENTER", "Tab": "TAB", "Escape": "ESC",
        "Backspace": "BACKSPACE", "Control": "CTRL", "Alt": "ALT", "CapsLock": "CAPS LOCK", "Delete": "DELETE",
        "Insert": "INSERT", "Home": "HOME", "End": "END", "PageUp": "PAGE UP", "PageDown": "PAGE DN",
        "PrintScreen": "PRT SC", "Pause": "PAUSE", "NumLock": "NUM LOCK", "ScrollLock": "SCR LOCK",
        "NumpadPlus": "NUM +", "NumpadMinus": "NUM -", "NumpadStar": "NUM *", "NumpadSlash": "NUM /"}
WIDE.update({f"Numpad{i}": f"NUM {i}" for i in range(10)})
KEYS = ([f"F{i}" for i in range(1, 25)] + [chr(c) for c in range(ord("A"), ord("Z") + 1)] +
        [str(i) for i in range(10)] + list(SQUARE) + list(SYMBOLS))


def trimmed(img):
    """Cropped to its visible part: the renderer fits the whole picture into a rect."""
    return img.crop(img.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox())


def glow_red(out=128):
    n = out * S
    m = Image.new("L", (n, n), 0)
    ImageDraw.Draw(m).rounded_rectangle((n * 0.18, n * 0.18, n * 0.82, n * 0.82), n // 10, fill=255)
    m = m.filter(ImageFilter.GaussianBlur(n * 0.09))
    return layer((235, 40, 30), m).resize((out, out), Image.LANCZOS)


def main(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    pics = {}
    for k in dict.fromkeys(KEYS):
        pics[k] = symbol_key(SYMBOLS[k]) if k in SYMBOLS else keycap(SQUARE.get(k, k))
        if k in WIDE:
            pics[k + "_wide"] = keycap(WIDE[k], wide=True)
    for b in ("LMB", "RMB", "MMB"):
        pics[b] = mouse(b.lower())
    pics["unknown"] = keycap("?")
    for name, img in pics.items():
        trimmed(img).save(os.path.join(out_dir, name + ".png"), optimize=True)
    glow_red().save(os.path.join(out_dir, "glow_red.png"), optimize=True)
    print(f"{len(pics) + 1} pictures in {out_dir}")


if __name__ == "__main__":
    import sys
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "prompts", "kb"))
