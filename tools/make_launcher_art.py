"""Makes the launcher's and installer's pictures (installer/art/) from the user's artwork (tools/art/wanted_recomp.png,
"WANTED Weapons of Fate RECOMP", 6 Dec), laid out as 007's launcher (its tools/make_launcher_art.py):

  header_L.png 980x170  the launcher's top: the logo on the left, the masked figure in the middle, room on the right
                        for the launcher language, the update notice, PLAY and the version (PosterHeader "L")
  header_S.png 980x150  the installer's top: the same, smaller, the slogan on the right (PosterHeader "S")
  ground.png   980x120  the bottom the buttons stand on: the rusty wall, darkened, GROUND_TOP to GROUND_BOTTOM
                        (wwof_installer.py) from top to bottom (GroundBar)

Needs Pillow. Run from the repo: python tools/make_launcher_art.py
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "tools" / "art" / "wanted_recomp.png"
OUT = ROOT / "installer" / "art"
W = 980
BG = (14, 11, 7)  # wwof_installer.BG
GROUND_TOP, GROUND_BOTTOM = (52, 38, 24), (20, 14, 8)  # wwof_installer.GROUND_TOP / GROUND_BOTTOM
EDGE = (94, 70, 40)  # wwof_installer.EDGE


def texture(src, height, top=330, brightness=0.55):
    """The rusty wall from the right of the art (no figure, no logo), stretched to the window's width."""
    wall = src.crop((1180, 0, 1672, 560)).resize((W, int(560 * W / 492)), Image.LANCZOS)
    return ImageEnhance.Brightness(wall.crop((0, top, W, top + height))).enhance(brightness)


def fade_mask(size, left=0, right=0):
    """Opaque, fading out over the given widths at the left and right edges."""
    m = Image.new("L", size, 255)
    d = ImageDraw.Draw(m)
    w, h = size
    for i in range(left):
        d.line([(i, 0), (i, h)], fill=int(255 * (i / left) ** 1.3))
    for i in range(right):
        d.line([(w - 1 - i, 0), (w - 1 - i, h)], fill=int(255 * (i / right) ** 1.3))
    return m


def logo(src, height):
    """WANTED / WEAPONS OF FATE / RECOMP, cut out by its gold (the background around the letters is dark), and its
    alpha."""
    part = src.crop((735, 575, 1630, 860))
    part = part.resize((int(part.width * height / part.height), height), Image.LANCZOS)
    alpha = Image.new("L", part.size)
    a, p = alpha.load(), part.load()
    for y in range(part.height):
        for x in range(part.width):
            r, g, b = p[x, y]
            a[x, y] = max(0, min(255, (min(r, g) - b - 25) * 255 // 70)) if r > 90 else 0
    return part, alpha


def header(src, height, logo_height, figure_x):
    pic = texture(src, height)
    # Darker behind the logo, so its edges sit on the same near-black as in the art.
    shade = Image.new("L", (W, height), 0)
    ImageDraw.Draw(shade).rounded_rectangle((-60, 0, 470, height), 60, fill=170)
    pic = Image.composite(Image.new("RGB", (W, height), BG), pic, shade.filter(ImageFilter.GaussianBlur(40)))
    # The figure: the art from the top down to the crossed pistols, faded into the wall at both sides.
    s = height / 520
    fig = src.resize((int(src.width * s), int(src.height * s)), Image.LANCZOS).crop((0, 0, int(1180 * s), height))
    pic.paste(fig, (figure_x, 0), fade_mask(fig.size, left=int(fig.width * 0.22), right=int(fig.width * 0.38)))
    # The right: calm and dark for the buttons and text.
    shade = Image.new("L", (W, height), 0)
    ImageDraw.Draw(shade).rectangle((W - 250, 0, W + 50, height), fill=150)
    pic = Image.composite(Image.new("RGB", (W, height), BG), pic, shade.filter(ImageFilter.GaussianBlur(50)))
    part, alpha = logo(src, logo_height)
    x, y = 30, (height - logo_height) // 2 - 6
    shadow = Image.new("L", (W, height), 0)
    shadow.paste(alpha.filter(ImageFilter.GaussianBlur(4)).point(lambda v: int(v * 0.7)), (x + 2, y + 3))
    pic = Image.composite(Image.new("RGB", (W, height), (0, 0, 0)), pic, shadow)
    pic.paste(part, (x, y), alpha)
    # The bottom fades into the window's background (BG), where the tabs start.
    fade = Image.new("L", (W, height), 0)
    d = ImageDraw.Draw(fade)
    for row in range(height - 40, height):
        d.line([(0, row), (W, row)], fill=int(255 * ((row - (height - 40)) / 39) ** 1.5))
    return Image.composite(Image.new("RGB", (W, height), BG), pic, fade)


def ground(src, height=120):
    """GROUND_TOP to GROUND_BOTTOM with the wall's grain on it, and a thin rusty edge at the top."""
    grain = texture(src, height, top=520, brightness=1.0).convert("L")
    grain = ImageEnhance.Contrast(grain).enhance(1.6)
    mean = sum(grain.tobytes()) / (W * height)
    pic = Image.new("RGB", (W, height))
    px, g = pic.load(), grain.load()
    for y in range(height):
        t = y / (height - 1)
        base = [a + (b - a) * t for a, b in zip(GROUND_TOP, GROUND_BOTTOM)]
        for x in range(W):
            k = 1 + (g[x, y] - mean) / 255 * 0.55
            px[x, y] = tuple(max(0, min(255, int(c * k))) for c in base)
    ImageDraw.Draw(pic).line([(0, 0), (W, 0)], fill=EDGE)
    return pic


def main():
    src = Image.open(SOURCE).convert("RGB")
    OUT.mkdir(parents=True, exist_ok=True)
    header(src, 170, 118, 350).save(OUT / "header_L.png", optimize=True)
    header(src, 150, 100, 340).save(OUT / "header_S.png", optimize=True)
    ground(src).save(OUT / "ground.png", optimize=True)
    for name in ("header_L.png", "header_S.png", "ground.png"):
        print(name, (OUT / name).stat().st_size)


if __name__ == "__main__":
    main()
