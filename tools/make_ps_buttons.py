# tools/make_ps_buttons.py [out dir]: draws the PlayStation button pictures that replace Wanted: Weapons of Fate's
# Xbox ones (prompts/*.png). Our own art, no game assets: drawn with Pillow in the style of the game's button sheet
# (texture 187246D05987AB94, 1024x512 DXT5): glossy beads with a dark rim and a lighter, bevelled symbol; white
# shading for the shoulder buttons and triggers; a label over a small grey button for START/BACK.
#
#   ps_cross ps_circle ps_square ps_triangle   face buttons (cross blue, circle red, square pink, triangle green)
#   ps_circle_glow                             circle with a red glow (the knife takedown tutorial picture)
#   ps_l1 ps_r1                                bumpers
#   ps_l2 ps_r2                                triggers
#   ps_options ps_touchpad                     START and BACK
#
# Needs Pillow and a bold sans font (Arial Bold on Windows, DejaVu Sans Bold elsewhere). The renderer crops each
# picture to its opaque part and fits it into the rect playstation.txt gives, so margins here don't matter.
import os
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

S = 4  # drawn at 4x, scaled down

FONTS = ["arialbd.ttf", "C:/Windows/Fonts/arialbd.ttf", "DejaVuSans-Bold.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/Library/Fonts/Arial Bold.ttf"]


def font(px):
    for f in FONTS:
        try:
            return ImageFont.truetype(f, px)
        except OSError:
            pass
    raise SystemExit("no bold font found (tried " + ", ".join(FONTS) + ")")


def mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def finish(img, size):
    return img.resize(size, Image.LANCZOS)


def radial(n, cx, cy, r, inner, outer):
    """An n x n RGB image: inner at (cx, cy), outer at distance r and beyond."""
    g = Image.radial_gradient("L").resize((n, n))  # 0 centre .. 255 corners (centre to edge = 181)
    g = g.point(lambda v: min(255, int(v * 255 / 181)))
    big = Image.new("L", (n * 3, n * 3), 255)
    k = r * 2 / n
    gs = g.resize((max(1, int(n * k)), max(1, int(n * k))))
    big.paste(gs, (int(n * 1.5 + cx - n / 2 - gs.width / 2), int(n * 1.5 + cy - n / 2 - gs.height / 2)))
    mask = big.crop((n, n, n * 2, n * 2))
    return Image.composite(Image.new("RGB", (n, n), outer), Image.new("RGB", (n, n), inner), mask)


# --- face buttons ---------------------------------------------------------------------------------------------

def symbol_mask(kind, n, c, a):
    """The symbol, white on black, centred at c, half size a."""
    m = Image.new("L", (n, n), 0)
    g = ImageDraw.Draw(m)
    if kind == "cross":
        t = a * 0.52
        for sx in (-1, 1):
            g.line((c - a, c - a * sx, c + a, c + a * sx), fill=255, width=int(t))
    elif kind == "circle":
        r, t = a * 1.08, a * 0.44
        g.ellipse((c - r, c - r, c + r, c + r), outline=255, width=int(t))
    elif kind == "square":
        q, t = a * 0.9, a * 0.4
        g.rectangle((c - q, c - q, c + q, c + q), outline=255, width=int(t))
    elif kind == "triangle":
        h = a * 1.12
        pts = [(c, c - h), (c + h * 1.07, c + h * 0.78), (c - h * 1.07, c + h * 0.78)]
        g.polygon(pts, fill=255)
        k = 0.42
        inner = [(c + (x - c) * k, c + h * 0.1 + (y - c) * k) for x, y in pts]
        g.polygon(inner, fill=0)
    return m


def bead(kind, body, sym, glow=None, out=96):
    n = out * S
    c = n / 2
    R = n * 0.46 if not glow else n * 0.4
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    if glow:
        gl = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        ImageDraw.Draw(gl).ellipse((c - R * 1.12, c - R * 1.12, c + R * 1.12, c + R * 1.12), fill=glow + (220,))
        img.alpha_composite(gl.filter(ImageFilter.GaussianBlur(R * 0.12)))
    # dark rim
    rim = Image.new("L", (n, n), 0)
    ImageDraw.Draw(rim).ellipse((c - R, c - R, c + R, c + R), fill=255)
    img.alpha_composite(Image.merge("RGBA", (*Image.new("RGB", (n, n), mix(body, (0, 0, 0), 0.7)).split(), rim)))
    # sphere: light up-left, dark at the edge
    r2 = R * 0.93
    disc = Image.new("L", (n, n), 0)
    ImageDraw.Draw(disc).ellipse((c - r2, c - r2, c + r2, c + r2), fill=255)
    shade = radial(n, c - R * 0.25, c - R * 0.3, R * 1.35, mix(body, (255, 255, 255), 0.35), mix(body, (0, 0, 0), 0.55))
    img.alpha_composite(Image.merge("RGBA", (*shade.split(), disc)))
    # the symbol: shadow, then bevel (light top, darker bottom)
    a = R * 0.5
    m = symbol_mask(kind, n, c, a)
    sh = Image.merge("RGBA", (*Image.new("RGB", (n, n), (0, 0, 0)).split(),
                              ImageChops.offset(m, int(R * 0.03), int(R * 0.07)).point(lambda v: v * 150 // 255)))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(R * 0.05)))
    top = mix(sym, (255, 255, 255), 0.45)
    bot = mix(sym, (0, 0, 0), 0.25)
    grad = Image.linear_gradient("L").resize((n, n))
    col = Image.composite(Image.new("RGB", (n, n), bot), Image.new("RGB", (n, n), top), grad)
    img.alpha_composite(Image.merge("RGBA", (*col.split(), m)))
    # gloss: a soft white highlight over the top half
    hl = Image.new("L", (n, n), 0)
    ImageDraw.Draw(hl).ellipse((c - R * 0.7, c - R * 0.92, c + R * 0.7, c - R * 0.05), fill=110)
    hl = ImageChops.multiply(hl.filter(ImageFilter.GaussianBlur(R * 0.08)), disc)
    img.alpha_composite(Image.merge("RGBA", (*Image.new("RGB", (n, n), (255, 255, 255)).split(), hl)))
    return finish(img, (out, out))


# --- shoulder buttons and triggers -----------------------------------------------------------------------------

def white_shape(n_w, n_h, draw_shape, label, text_px, text_xy):
    img = Image.new("RGBA", (n_w, n_h), (0, 0, 0, 0))
    m = Image.new("L", (n_w, n_h), 0)
    draw_shape(ImageDraw.Draw(m))
    # soft dark outline
    edge = m.filter(ImageFilter.MaxFilter(2 * S + 1))
    img.alpha_composite(Image.merge("RGBA", (*Image.new("RGB", (n_w, n_h), (25, 25, 25)).split(), edge)))
    grad = Image.linear_gradient("L").resize((n_w, n_h))
    col = Image.composite(Image.new("RGB", (n_w, n_h), (150, 150, 150)), Image.new("RGB", (n_w, n_h), (250, 250, 250)),
                          grad.point(lambda v: max(0, v - 90) * 255 // 165))
    img.alpha_composite(Image.merge("RGBA", (*col.split(), m)))
    d = ImageDraw.Draw(img)
    d.text(text_xy, label, font=font(text_px), fill=(40, 40, 40, 255), anchor="mm")
    return img


def bumper(label, out=(198, 81)):
    w, h = out[0] * S, out[1] * S

    def shape(g):
        g.rounded_rectangle((S * 4, S * 10, w - S * 4, h - S * 6), radius=S * 26, fill=255)
    return finish(white_shape(w, h, shape, label, int(h * 0.42), (w / 2, h * 0.56)), out)


def trigger(label, out=(75, 99)):
    w, h = out[0] * S, out[1] * S

    def shape(g):
        g.rounded_rectangle((S * 4, S * 4, w - S * 4, h - S * 4), radius=S * 14, fill=255)
    return finish(white_shape(w, h, shape, label, int(w * 0.42), (w / 2, h * 0.45)), out)


# --- OPTIONS / touch pad: a label over a small grey button, like the game's START/BACK ----------------------------

def labelled(label, button, out=(128, 96)):
    w, h = out[0] * S, out[1] * S
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    f = font(int(h * 0.2))
    while f.getlength(label) > w * 0.94:
        f = font(int(f.size * 0.94))
    txt = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(txt).text((w / 2, h * 0.17), label, font=f, fill=(255, 255, 255, 255), anchor="mm",
                             stroke_width=int(S * 2.5), stroke_fill=(15, 15, 15, 255))
    m = Image.new("L", (w, h), 0)
    g = ImageDraw.Draw(m)
    if button == "pill":  # OPTIONS: a small upright pill
        bw, bh = w * 0.2, h * 0.5
        g.rounded_rectangle((w / 2 - bw / 2, h * 0.38, w / 2 + bw / 2, h * 0.38 + bh), radius=bw / 2, fill=255)
    else:  # touch pad: a wide rounded panel
        bw, bh = w * 0.78, h * 0.46
        g.rounded_rectangle((w / 2 - bw / 2, h * 0.4, w / 2 + bw / 2, h * 0.4 + bh), radius=h * 0.1, fill=255)
    edge = m.filter(ImageFilter.MaxFilter(3 * S + 1))
    img.alpha_composite(Image.merge("RGBA", (*Image.new("RGB", (w, h), (15, 15, 15)).split(), edge)))
    grad = Image.linear_gradient("L").resize((w, h))
    col = Image.composite(Image.new("RGB", (w, h), (120, 124, 128)), Image.new("RGB", (w, h), (225, 228, 232)), grad)
    img.alpha_composite(Image.merge("RGBA", (*col.split(), m)))
    if button == "pill":  # three lines, as on the OPTIONS button's marking
        d = ImageDraw.Draw(img)
        for i in (-1, 0, 1):
            y = h * 0.63 + i * h * 0.07
            d.line((w / 2 - w * 0.05, y, w / 2 + w * 0.05, y), fill=(60, 60, 60, 255), width=int(S * 2))
    img.alpha_composite(txt)
    return finish(img, out)


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "prompts")
    os.makedirs(out, exist_ok=True)
    blue, red, pink, green = (40, 95, 200), (190, 30, 35), (200, 70, 150), (30, 150, 110)
    pics = {
        "ps_cross": bead("cross", blue, (150, 190, 255)),
        "ps_circle": bead("circle", red, (255, 150, 150)),
        "ps_square": bead("square", pink, (255, 170, 220)),
        "ps_triangle": bead("triangle", green, (140, 235, 200)),
        "ps_circle_glow": bead("circle", red, (255, 150, 150), glow=(255, 20, 20), out=128),
        "ps_l1": bumper("L1"),
        "ps_r1": bumper("R1"),
        "ps_l2": trigger("L2"),
        "ps_r2": trigger("R2"),
        "ps_options": labelled("OPTIONS", "pill"),
        "ps_touchpad": labelled("TOUCH PAD", "pad"),
    }
    for name, img in pics.items():
        img.save(os.path.join(out, name + ".png"), optimize=True)
        print(name, img.size)


if __name__ == "__main__":
    main()
