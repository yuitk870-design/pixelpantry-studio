"""팬트리 스코어 visuals: pixel shield badge (thumbnails), achievement toast (inside videos),
and the daily short thumbnail."""
import io, os
import requests
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAL = os.path.join(ROOT, "assets", "fonts", "Galmuri11-Bold.ttf")
NK = "/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc"
if not os.path.exists(NK):
    NK = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
f = lambda s: ImageFont.truetype(NK, s)
g11 = lambda s: ImageFont.truetype(GAL, s)

NAVY = (42, 34, 64); CREAM = (255, 243, 220); CREAM2 = (250, 233, 202); WHITE = (255, 255, 255)
BLACK = (16, 12, 24); PINK = (255, 90, 95); YEL = (255, 201, 60)
GRAD = {  # light, main, glow
    "S": ((255, 240, 120), (255, 140, 0), (255, 200, 40)),
    "A": ((150, 235, 255), (40, 110, 255), (80, 180, 255)),
    "B": ((170, 255, 170), (20, 160, 90), (60, 210, 120)),
    "C": ((230, 225, 235), (130, 120, 145), (170, 160, 180)),
}
UA = {"User-Agent": "Mozilla/5.0 (PixelPantry)"}

SHIELD = [
    "....XXXXXXXXXXXXXXXX....",
    "..XXooooooooooooooooXX..",
    ".XooooooooooooooooooooX.",
    "XooHHHHHHHHHHHHHHHHHHooX",
    "XoHHHHHHHHHHHHHHHHHHHHoX",
    "XoHHHHHHHHHHHHHHHHHHHHoX",
] + ["XoffffffffffffffffffffoX"] * 9 + [
    ".XoffffffffffffffffffoX.",
    ".XoffffffffffffffffffoX.",
    "..XoffffffffffffffffoX..",
    "..XoffffffffffffffffoX..",
    "...XoffffffffffffffoX...",
    "....XoffffffffffffoX....",
    ".....XoffffffffffoX.....",
    "......XooffffffooX......",
    ".......XXooooooXX.......",
    ".........XXXXXX.........",
]


def pixel_shield(grade, score, PX=12):
    """RGBA pixel shield with the grade letter and a '82점' ribbon."""
    top, bot, _ = GRAD[grade]
    w, h = len(SHIELD[0]), len(SHIELD)
    small = Image.new("RGBA", (w + 8, h + 6), (0, 0, 0, 0))
    sp = small.load()
    for y, row in enumerate(SHIELD):
        for x, c in enumerate(row):
            col = {"X": BLACK, "o": WHITE, "H": top, "f": bot}.get(c)
            if col:
                sp[x + 2, y + 1] = col + (255,)
    for (x, y) in [(w + 1, 2), (w + 4, 9), (0, 22)]:  # sparkles
        for dx, dy in [(0, -1), (0, 1), (-1, 0), (1, 0), (0, 0)]:
            sp[x + dx + 2, y + dy + 1] = (255, 230, 90, 255)
    big = small.resize((small.width * PX, small.height * PX), Image.NEAREST)
    ImageDraw.Draw(big).text(((2 + w / 2) * PX, (1 + 13.5) * PX), grade, font=g11(15 * PX), fill=WHITE, anchor="mm",
                             stroke_width=PX // 2 + 2, stroke_fill=BLACK)
    rib_w, rib_h = int(28 * PX), int(7.5 * PX)
    im = Image.new("RGBA", (max(big.width, rib_w) + 10, big.height - 3 * PX + rib_h + 10), (0, 0, 0, 0))
    im.alpha_composite(big, (0, 0))
    d = ImageDraw.Draw(im)
    bx0, by0 = (2 + w // 2) * PX - rib_w // 2, big.height - 3 * PX
    d.rectangle([bx0, by0, bx0 + rib_w, by0 + rib_h], fill=NAVY, outline=BLACK, width=max(3, PX // 2))
    d.text((bx0 + rib_w / 2, by0 + rib_h / 2 + 2), f"{score}점", font=g11(int(PX * 5)), fill=(255, 214, 10), anchor="mm")
    return im


def achievement(grade, score, W=760, H=170):
    """RGBA 'achievement unlocked' toast."""
    top, bot, glow = GRAD[grade]
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, W - 1, H - 1], H // 2, fill=(22, 20, 32, 255), outline=glow, width=6)
    d.ellipse([18, 18, H - 18, H - 18], fill=bot, outline=WHITE, width=6)
    cup = Image.new("RGBA", (16, 16), (0, 0, 0, 0)); c = ImageDraw.Draw(cup)
    c.rectangle([4, 2, 11, 8], fill=WHITE); c.rectangle([2, 3, 3, 6], fill=WHITE); c.rectangle([12, 3, 13, 6], fill=WHITE)
    c.rectangle([7, 9, 8, 11], fill=WHITE); c.rectangle([5, 12, 10, 13], fill=WHITE)
    cup = cup.resize((96, 96), Image.NEAREST)
    im.alpha_composite(cup, (H // 2 - 48, H // 2 - 50))
    d.text((H + 10, 50), "업적 달성!", font=g11(34), fill=(180, 175, 200), anchor="lm")
    d.text((H + 10, 112), f"팬트리 스코어 {grade}", font=f(54), fill=WHITE, anchor="lm")
    d.text((W - 50, 112), f"{score}", font=f(64), fill=glow, anchor="rm")
    return im


# ---------- daily short thumbnail ----------
def tall_art(app):
    base = f"https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{app}/"
    for n in ("library_600x900_2x.jpg", "library_600x900.jpg", "capsule_616x353.jpg", "header.jpg"):
        try:
            r = requests.get(base + n, headers=UA, timeout=30)
            if r.ok and r.headers.get("content-type", "").startswith("image"):
                return Image.open(io.BytesIO(r.content)).convert("RGB")
        except Exception:
            pass
    return None


def checker(w, h, g=40):
    im = Image.new("RGB", (w, h), CREAM); d = ImageDraw.Draw(im)
    for y in range(0, h, g):
        for x in range(0, w, g):
            if (x // g + y // g) % 2 == 0:
                d.rectangle([x, y, x + g - 1, y + g - 1], fill=CREAM2)
    return im


def cover(im, w, h, top=0.1):
    s = max(w / im.width, h / im.height)
    r = im.resize((int(im.width * s + 0.5), int(im.height * s + 0.5)), Image.LANCZOS)
    x0 = (r.width - w) // 2; y0 = int((r.height - h) * top)
    return r.crop((x0, y0, x0 + w, y0 + h))


def fit(d, text, size, maxw, minsize=50):
    while size > minsize and d.textlength(text, font=f(size)) > maxw:
        size -= 2
    if d.textlength(text, font=f(size)) > maxw:
        while len(text) > 1 and d.textlength(text + "…", font=f(size)) > maxw:
            text = text[:-1]
        text += "…"
    return text, f(size)


def short_thumb(g, sc, no, out_path, low=False, verdict=None):
    """1080x1920 thumbnail: game art on top, brand cream bottom, -% stamp, pixel shield score badge."""
    W, H = 1080, 1920
    im = checker(W, H).convert("RGBA")
    art = tall_art(g["app"])
    if art is not None:
        top = cover(art, W, 1240).convert("RGBA")
        mask = Image.new("L", (W, 1240), 255); md = ImageDraw.Draw(mask)
        for yy in range(1000, 1240):
            md.line([(0, yy), (W, yy)], fill=int(255 * (1240 - yy) / 240))
        im.paste(top, (0, 0), mask)
    shade = Image.new("RGBA", (W, 420), (0, 0, 0, 0)); sd = ImageDraw.Draw(shade)
    for yy in range(420):
        sd.line([(0, yy), (W, yy)], fill=(0, 0, 0, int(150 * (1 - yy / 420))))
    im.alpha_composite(shade, (0, 0))
    d = ImageDraw.Draw(im)
    tag = f"오늘의 스팀 특가 #{no}" if no else "오늘의 스팀 특가"
    d.rounded_rectangle([150, 110, 930, 240], 65, fill=YEL, outline=NAVY, width=6)
    d.text((540, 175), tag, font=f(70), fill=NAVY, anchor="mm")
    sp = Image.new("RGBA", (640, 300), (0, 0, 0, 0)); spd = ImageDraw.Draw(sp)
    spd.rounded_rectangle([20, 20, 620, 280], 55, fill=PINK, outline=WHITE, width=12)
    spd.text((320, 150), f"-{g['off']}%", font=f(190), fill=WHITE, anchor="mm")
    sp = sp.rotate(-6, expand=True, resample=Image.BICUBIC)
    im.alpha_composite(sp, ((W - sp.width) // 2, 930))
    if sc:
        b = pixel_shield(sc["grade"], sc["total"], PX=10)
        im.alpha_composite(b, (W - b.width - 25, 470))
    d = ImageDraw.Draw(im)
    name, fn = fit(d, g["name"], 96, 980)
    d.text((540, 1380), name, font=fn, fill=NAVY, anchor="mm")
    d.text((540, 1545), "₩{:,}".format(int(round(g["price"]))), font=f(160), fill=PINK, anchor="mm", stroke_width=7, stroke_fill=NAVY)
    pill = "역대 최저가!" if low else (f"판정: {verdict}" if verdict else f"{g['off']}% 할인 중")
    pw = d.textlength(pill, font=f(62)) + 120
    d.rounded_rectangle([540 - pw / 2, 1680, 540 + pw / 2, 1786], 53, fill=YEL, outline=NAVY, width=5)
    d.text((540, 1733), pill, font=f(62), fill=NAVY, anchor="mm")
    d.text((540, 1865), "픽셀팬트리 · @pixelpantryhq", font=g11(36), fill=(150, 140, 160), anchor="mm")
    im.convert("RGB").save(out_path, quality=92)


# ---------- opening hook: full-screen game art + big text that is already there on frame 0 ----------
class Hook:
    """Viewers decide to swipe in the first instant, so the very first frame must carry the whole message.
    arts: PIL images (1 = full-bleed portrait art, 2-3 = stacked rows, 4 = 2x2 grid).
    lines: [(text, max_size, color, center_y)], drawn with a thick outline and shrunk to fit."""

    def __init__(self, arts, lines, W=1080, H=1920, clip=None, fps=30):
        self.clip, self.fps = clip, fps
        arts = [a for a in arts if a is not None][:4]
        base = Image.new("RGB", (W, H), (30, 24, 48))
        n = len(arts)
        if n == 1:
            base.paste(cover(arts[0], W, H, top=0.3), (0, 0))
        elif n in (2, 3):
            h = H // n
            for i, a in enumerate(arts):
                base.paste(cover(a, W, h, top=0.3), (0, i * h))
        elif n == 4:
            for i, a in enumerate(arts):
                base.paste(cover(a, W // 2, H // 2, top=0.2), ((i % 2) * (W // 2), (i // 2) * (H // 2)))
        shade = Image.new("L", (1, H), 10 if clip else 60)
        for y in range(H):
            near = min((abs(y - cy) for _, _, _, cy in lines), default=H)
            shade.putpixel((0, y), int((10 if clip else 60) + 110 * max(0.0, 1 - near / 260)))
        shade = shade.resize((W, H))
        self.shade = Image.new("RGBA", (W, H), (8, 6, 14, 255)); self.shade.putalpha(shade)
        base.paste(Image.new("RGB", (W, H), (8, 6, 14)), (0, 0), shade)
        self.base, self.W, self.H = base, W, H
        self.text = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(self.text)
        for t, size, col, cy in lines:
            while size > 40 and d.textlength(t, font=f(size)) > W - 90:
                size -= 4
            d.text((W / 2, cy), t, font=f(size), fill=col, anchor="mm", stroke_width=max(6, size // 11), stroke_fill=BLACK)

    def frame(self, t, dur):
        """RGBA frame at t: moving gameplay (or a slow zoom on the art), text fixed and fully visible from t=0."""
        if self.clip:
            im = self.clip[min(len(self.clip) - 1, int(t * self.fps))].resize((self.W, self.H), Image.BILINEAR).convert("RGBA")
            im.alpha_composite(self.shade); im.alpha_composite(self.text)
            return im
        z = 1 + 0.10 * min(1.0, t / max(0.1, dur))
        w, h = int(self.W / z), int(self.H / z)
        x, y = (self.W - w) // 2, (self.H - h) // 2
        im = self.base.crop((x, y, x + w, y + h)).resize((self.W, self.H), Image.BILINEAR).convert("RGBA")
        im.alpha_composite(self.text)
        return im


# ---------- narrator subtitle (speaker tag + caption box) ----------
NARRATOR = "팬찌"  # channel mascot: pixel pantry jar (팬트리 + 찌)
JAR = [  # tiny pixel pantry-jar mascot: K outline, L lid, B body, E eye, P blush, W shine
    "..KKKKKKKK..",
    ".KLLLLLLLLK.",
    ".KLLLLLLLLK.",
    "..KKKKKKKK..",
    ".KBBBBBBBBK.",
    "KBWBBBBBBBBK",
    "KBWBEBBEBBBK",
    "KBBBEBBEBBBK",
    "KBBPBBBBPBBK",
    "KBBBBKKBBBBK",
    "KBBBBBBBBBBK",
    ".KBBBBBBBBK.",
    "..KKKKKKKK..",
]


def mascot(px=6):
    cols = {"K": BLACK, "L": (255, 90, 95), "B": CREAM, "E": NAVY, "P": (255, 160, 170), "W": WHITE}
    h, w = len(JAR), len(JAR[0])
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0)); p = im.load()
    for y, row in enumerate(JAR):
        for x, c in enumerate(row):
            if c in cols:
                p[x, y] = cols[c] + (255,)
    return im.resize((w * px, h * px), Image.NEAREST)


def caption(text, maxw=1040, size=52, name=NARRATOR):
    """RGBA caption: navy box with big white text and a yellow speaker tag (mascot + name) on top."""
    fnt = f(size)
    tmp = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    words, lines, cur = text.split(" "), [], ""
    for w_ in words:
        t = w_ if not cur else cur + " " + w_
        if tmp.textlength(t, font=fnt) <= maxw - 80:
            cur = t
        else:
            lines.append(cur); cur = w_
    lines.append(cur)
    tw = max(tmp.textlength(l, font=fnt) for l in lines)
    bw, lh = int(tw + 80), int(size * 1.32)
    bh = lh * len(lines) + 34
    icon = mascot(5)
    tag_font = g11(34)
    tag_w = icon.width + int(tmp.textlength(name, font=tag_font)) + 46
    tag_h = 58
    W_ = max(bw, tag_w + 30) + 12; H_ = bh + tag_h - 10 + 12
    im = Image.new("RGBA", (W_, H_), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    bx, by = (W_ - 12 - bw) // 2, tag_h - 10
    d.rounded_rectangle([bx + 6, by + 6, bx + bw + 6, by + bh + 6], 22, fill=(0, 0, 0, 90))
    d.rounded_rectangle([bx, by, bx + bw, by + bh], 22, fill=(28, 22, 44, 235), outline=YEL, width=4)
    for i, l in enumerate(lines):
        d.text((bx + bw / 2, by + 17 + lh * i + lh / 2), l, font=fnt, fill=WHITE, anchor="mm")
    tx = bx + 22
    d.rounded_rectangle([tx, 4, tx + tag_w, 4 + tag_h], 14, fill=YEL, outline=NAVY, width=4)
    im.alpha_composite(icon, (tx + 10, 4 + (tag_h - icon.height) // 2 - 6))
    d.text((tx + icon.width + 22, 4 + tag_h / 2), name, font=tag_font, fill=NAVY, anchor="lm")
    return im


class Captions:
    """Pre-rendered narrator captions for frame-by-frame shorts. cues = [(start, end, text)]."""

    def __init__(self, cues, maxw=980, size=44):
        cues = sorted(c for c in cues if c[2])
        # close tiny gaps between sentences so the box doesn't blink off and on
        bridged = []
        for i, (a, b, t) in enumerate(cues):
            if i + 1 < len(cues) and cues[i + 1][0] - b < 0.6:
                b = cues[i + 1][0]
            bridged.append((a, b, t))
        self.items = [(a, b, caption(t, maxw=maxw, size=size)) for a, b, t in bridged]
        self.first = bridged[0][0] if bridged else 0
        self.last = bridged[-1][1] if bridged else 0

    def draw(self, img, t, bottom, not_before=0.0):
        if t < not_before:
            return False
        for i, (a, b, im) in enumerate(self.items):
            if a <= t < b:
                follows = i > 0 and abs(self.items[i - 1][1] - a) < 0.01
                k = 1.0 if follows else min(1.0, (t - a) / 0.12)
                c = im
                if k < 1:
                    c = im.copy(); c.putalpha(Image.eval(im.getchannel("A"), lambda v: int(v * k)))
                img.alpha_composite(c, ((img.width - im.width) // 2, int(bottom - im.height + (1 - k) * 12)))
                return True
        return False
