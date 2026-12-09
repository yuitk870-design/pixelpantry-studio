"""'만 원 장바구니' Short for 픽셀팬트리 | 스팀 특가·추천 (Pixel Pantry).
Mon/Wed/Fri (KST): with a fixed budget (₩5,000 / ₩10,000 / ₩20,000, rotating), fill a cart with the best-reviewed
Steam games on sale. Deliberately a different look from the card-style shorts: gameplay trailer in the middle,
retro game-shop wallet HUD, big centred captions, pop-in stickers and a cart shelf that fills up.
Writes docs/budget/<date>.mp4, <date>_thumb.jpg, latest.json, latest_title.txt, latest_caption.txt, history.json.
"""
import itertools, json, math, os, subprocess, sys, datetime as dt
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, os.path.dirname(__file__))
import audio as A
import weekly_shorts as WS
import daily_short as DS
import pantry_badges as PB
import tts

ROOT = WS.ROOT
OUT = os.path.join(ROOT, "docs", "budget")
DATA = os.path.join(ROOT, "site", "game", "data.json")
W, H, FPS = WS.W, WS.H, WS.FPS
f, g11, won, ease = PB.f, PB.g11, WS.won, WS.ease
NAVY, CREAM, WHITE = PB.NAVY, PB.CREAM, (255, 255, 255)
YEL, PINK, GREEN, BLACK = (255, 214, 10), (255, 45, 135), (34, 197, 94), (16, 12, 24)
KST = dt.timezone(dt.timedelta(hours=9))
BUDGETS = [10000, 5000, 20000]
SAY_BUDGET = {5000: "오천 원", 10000: "만 원", 20000: "이만 원"}
RUN_DAYS = (0, 2, 4)  # Mon, Wed, Fri (KST)
BAND_Y = 600  # top of the gameplay band


# ---------------- picking ----------------
def quality(g):
    return (g.get("rating") or 0) * 2 + math.log10(max(10, g.get("reviews", 10))) * 10


def pick(games, budget, recent):
    pool = [g for g in games if g.get("off", 0) >= 20 and (g.get("rating") or 0) >= 85 and g.get("reviews", 0) >= 2000
            and g["price"] <= budget * 0.6 and str(g["app"]) not in recent and not DS.touchy(g)]
    pool.sort(key=quality, reverse=True)
    live = []
    for g in pool[:30]:
        lp = DS.live_price(g["app"])
        if lp and lp["off"] > 0 and lp["price"] <= budget * 0.6:
            g = dict(g); g.update({k: lp[k] for k in ("price", "regular", "off")})
            live.append(g)
        if len(live) >= 18:
            break
    bad = set()
    while True:
        cand = [g for g in live if g["app"] not in bad]
        best, best_v = None, -1
        for n in range(2, 5):
            for combo in itertools.combinations(cand, n):
                tot = sum(g["price"] for g in combo)
                if tot > budget:
                    continue
                v = (tot / budget) * 120 + n * 18 + sum(quality(g) for g in combo) / n * 0.4
                if v > best_v:
                    best, best_v = combo, v
        if not best:
            return []
        vr = [g["app"] for g in best if _vr(g["app"])]
        if not vr:
            return sorted(best, key=lambda g: g["price"])
        bad.update(vr)


def _vr(app):
    try:
        return bool(DS.PS.fetch_extra(app).get("vr_only"))
    except Exception:
        return False


# ---------------- drawing helpers ----------------
def outlined(img, xy, text, font, fill, stroke=8, anchor="mm", a=1.0):
    if a <= 0:
        return
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).text(xy, text, font=font, fill=fill + (int(255 * a),), anchor=anchor,
                               stroke_width=stroke, stroke_fill=BLACK + (int(255 * a),))
    img.alpha_composite(layer)


def wrap(text, font, maxw):
    d = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    lines, cur = [], ""
    for w_ in text.split(" "):
        t = w_ if not cur else cur + " " + w_
        if d.textlength(t, font=font) <= maxw:
            cur = t
        else:
            lines.append(cur); cur = w_
    lines.append(cur)
    return lines


def coin(px=7):
    rows = ["..KKKK..", ".KYYYYK.", "KYYWYYYK", "KYWYYYYK", "KYYYYYYK", "KYYYYYOK", ".KYYYOK.", "..KKKK.."]
    cols = {"K": BLACK, "Y": YEL, "W": WHITE, "O": (230, 150, 0)}
    im = Image.new("RGBA", (8, 8), (0, 0, 0, 0)); p = im.load()
    for y, r in enumerate(rows):
        for x, c in enumerate(r):
            if c in cols:
                p[x, y] = cols[c] + (255,)
    return im.resize((8 * px, 8 * px), Image.NEAREST)


def cart_icon(px=9):
    rows = ["KK..........", ".K..........", ".KKKKKKKKKKK", ".KPPPPPPPPK.", ".KPPPPPPPK..", "..KPPPPPPK..",
            "..KKKKKKKK..", "..K......K..", "..KK....KK.."]
    cols = {"K": NAVY, "P": PINK}
    im = Image.new("RGBA", (12, 9), (0, 0, 0, 0)); p = im.load()
    for y, r in enumerate(rows):
        for x, c in enumerate(r):
            if c in cols:
                p[x, y] = cols[c] + (255,)
    return im.resize((12 * px, 9 * px), Image.NEAREST)


def sticker(text, font, bg, fg, rot=-5, pad=(34, 16)):
    d = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    b = d.textbbox((0, 0), text, font=font)
    w, h = b[2] - b[0] + pad[0] * 2, b[3] - b[1] + pad[1] * 2
    im = Image.new("RGBA", (w + 16, h + 16), (0, 0, 0, 0)); dd = ImageDraw.Draw(im)
    dd.rounded_rectangle([8, 8, w + 8, h + 8], 22, fill=bg, outline=BLACK, width=6)
    dd.text((8 + w / 2, 8 + h / 2), text, font=font, fill=fg, anchor="mm")
    return im.rotate(rot, expand=True, resample=Image.BICUBIC)


def scaled(im, s):
    if abs(s - 1) < 0.01:
        return im
    return im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.BICUBIC)


def clip_frames(app, art, seconds):
    """Small (540x960) frames of the game's trailer band, or the key art if there is no trailer."""
    fr = DS.trailer_frames(app, seconds, 15)
    if fr:
        return [x.resize((W // 2, H // 2), Image.BILINEAR) for x in fr]
    bg = Image.new("RGB", (W, H), (20, 18, 30))
    a = art.resize((W, int(art.height * W / art.width)), Image.LANCZOS)
    bg.paste(a.resize((W, H), Image.BILINEAR).filter(ImageFilter.GaussianBlur(30)), (0, 0))
    bg = Image.blend(bg, Image.new("RGB", (W, H), (10, 10, 15)), 0.5)
    bg.paste(a, (0, (H - a.height) // 2 - 40))
    return [bg.resize((W // 2, H // 2), Image.BILINEAR)]


# ---------------- video ----------------
def render(games, arts, budget, today, out_mp4):
    sd = DS.sale_day(today)
    sb = SAY_BUDGET.get(budget, f"{budget:,}원")
    total = sum(g["price"] for g in games); left = budget - total
    txt_intro = f"{sb}으로 스팀 게임 몇 개 살 수 있을까?"
    txt_items = [f"{tts.short_name(g['name'])}, {int(round(g['price'])):,}원!" for g in games]
    txt_outs = [f"총 {len(games)}개, {int(round(total)):,}원!", "여러분이라면 뭘 담을래요?", "댓글로 알려주세요!"]
    v_intro, d_intro = tts.say(txt_intro, rate="+18%")
    v_items = [tts.say(t, rate="+20%") for t in txt_items]
    v_outs = [tts.say(t, rate="+18%") for t in txt_outs]
    d_out = sum(d for _, d in v_outs) + 0.15 * len(v_outs)
    T_IN = max(2.2, d_intro + 0.4)
    T_IT = max(2.4, max(d for _, d in v_items) + 0.4)
    T_OUT = max(4.0, d_out + 0.9)
    dur = T_IN + T_IT * len(games) + T_OUT
    cues = [(0.25, 0.25 + d_intro, txt_intro)] if v_intro is not None else []
    for k, ((v, d), tx) in enumerate(zip(v_items, txt_items)):
        if v is not None:
            cues.append((T_IN + k * T_IT + 0.15, T_IN + k * T_IT + 0.15 + d, tx))
    t_o = T_IN + T_IT * len(games)
    out_starts, tv = [], t_o + 0.3
    for (v, d), tx in zip(v_outs, txt_outs):
        out_starts.append(tv)
        if v is not None:
            cues.append((tv, tv + d + 0.1, tx)); tv += d + 0.15

    clips = [clip_frames(g["app"], a, T_IT + 0.5) for g, a in zip(games, arts)]
    thumbs = []
    for a in arts:
        t_ = a.resize((200, int(a.height * 200 / a.width)), Image.LANCZOS).convert("RGBA")
        m = Image.new("L", t_.size, 0); ImageDraw.Draw(m).rounded_rectangle([0, 0, t_.width - 1, t_.height - 1], 14, fill=255)
        tt = Image.new("RGBA", (t_.width + 10, t_.height + 10), (0, 0, 0, 0))
        ImageDraw.Draw(tt).rounded_rectangle([0, 0, t_.width + 9, t_.height + 9], 18, fill=BLACK)
        tt.paste(t_, (5, 5), m); thumbs.append(tt)
    names = [sticker(*PB.fit(ImageDraw.Draw(Image.new("RGB", (1, 1))), g["name"], 56, 820, minsize=36), CREAM, NAVY, rot=3) for g in games]
    prices = [sticker(f"{won(g['price'])}  -{g['off']}%", g11(64), YEL, NAVY, rot=-5) for g in games]
    rating = [sticker(f"평가 {g['rating']}%", f(40), GREEN, WHITE, rot=4, pad=(26, 10)) if g.get("rating") else None for g in games]
    cart = cart_icon(); cn = coin()
    collage = Image.new("RGB", (W, 640), (20, 18, 30))
    for i, a in enumerate(arts[:4]):
        cw = W // 2 if len(arts) > 1 else W
        tile = a.resize((cw, int(a.height * cw / a.width)), Image.LANCZOS).crop((0, 0, cw, 320))
        collage.paste(tile, ((i % 2) * (W // 2), (i // 2) * 320))
    collage = collage.convert("RGBA")
    title_pill = sticker(f"스팀 {sd[0]} {sd[1]}일차 · {sb} 장바구니" if sd else f"{sb} 장바구니 챌린지", f(44), CREAM, NAVY, rot=0, pad=(30, 10))
    cap_font = f(62)
    caps = []
    for a_, b_, tx in cues:
        lines = wrap(tx, cap_font, 940)
        caps.append((a_, b_, lines))
    shelf_y = 1470

    def spent_at(t):
        s = 0
        for k, g in enumerate(games):
            t0 = T_IN + k * T_IT + 0.55
            s += g["price"] * ease((t - t0) / 0.5)
        return s

    def frame(i):
        t = i / FPS
        k = min(len(games) - 1, int(max(0, t - T_IN) // T_IT)) if t >= T_IN else -1
        # background: gameplay band
        if 0 <= k and t < t_o:
            lt = t - T_IN - k * T_IT
            cl = clips[k]
            bg = cl[min(len(cl) - 1, int(lt * 15))].resize((W, H), Image.BILINEAR).convert("RGBA")
            if lt < 0.12:  # quick flash cut
                bg = Image.blend(bg, Image.new("RGBA", (W, H), (255, 255, 255, 255)), 0.5 * (1 - lt / 0.12))
        else:
            cl = clips[0]
            bg = cl[min(len(cl) - 1, int(t * 15)) % len(cl)].resize((W, H), Image.BILINEAR).filter(ImageFilter.GaussianBlur(18))
            bg = Image.blend(bg, Image.new("RGB", (W, H), (12, 10, 20)), 0.55).convert("RGBA")
        img = bg
        d = ImageDraw.Draw(img)
        # top: title pill + wallet HUD
        img.alpha_composite(title_pill, ((W - title_pill.width) // 2, 92))
        d.rounded_rectangle([90, 210, W - 90, 470], 34, fill=NAVY + (235,), outline=YEL, width=6)
        img.alpha_composite(cn, (130, 250))
        d.text((210, 278), "남은 돈", font=g11(40), fill=(200, 195, 230), anchor="lm")
        rem = budget - spent_at(t)
        bump = 1.0
        if 0 <= k and t < t_o:
            lt = t - T_IN - k * T_IT
            if 0.55 <= lt < 1.05:
                bump = 1 + 0.12 * math.sin((lt - 0.55) / 0.5 * math.pi)
        fnum = g11(int(112 * bump))
        d.text((W - 130, 300), won(max(0, rem)), font=fnum, fill=YEL if rem > budget * 0.15 else PINK, anchor="rm")
        frac = max(0.0, rem / budget)
        d.rounded_rectangle([130, 395, W - 130, 435], 12, fill=(60, 52, 90))
        if frac > 0:
            d.rounded_rectangle([130, 395, 130 + int((W - 260) * frac), 435], 12, fill=GREEN if frac > 0.3 else PINK)
        # intro hook
        if t < T_IN:
            a = ease(t / 0.15) * (1 - ease((t - T_IN + 0.25) / 0.25))
            outlined(img, (W // 2, 760), won(budget) + "으로", g11(150), YEL, 12, a=a)
            outlined(img, (W // 2, 930), "스팀 게임 몇 개 살까?", f(84), WHITE, 10, a=ease((t - 0.2) / 0.2) * a)
            outlined(img, (W // 2, 1060), "지금 할인 중인 평가 좋은 게임만!", f(46), (190, 210, 255), 7, a=ease((t - 0.4) / 0.25) * a)
        # item stickers
        if 0 <= k and t < t_o:
            lt = t - T_IN - k * T_IT
            s = 1.35 - 0.35 * ease(lt / 0.22)
            nm = scaled(names[k], s); img.alpha_composite(nm, (60, BAND_Y - 70 - (nm.height - names[k].height) // 2))
            if lt > 0.2:
                pr = scaled(prices[k], 1.4 - 0.4 * ease((lt - 0.2) / 0.22))
                img.alpha_composite(pr, (50, 1150 - pr.height // 2))
            if rating[k] is not None and lt > 0.4:
                rt = scaled(rating[k], 1.3 - 0.3 * ease((lt - 0.4) / 0.2))
                img.alpha_composite(rt, (W - rt.width - 170, 1150 - rt.height // 2))
        # outro
        if t >= t_o:
            lt = t - t_o
            a = ease(lt / 0.3)
            img.alpha_composite(collage, (0, BAND_Y)) if a >= 1 else img.alpha_composite(
                Image.blend(Image.new("RGBA", collage.size, (0, 0, 0, 0)), collage, a), (0, BAND_Y))
            outlined(img, (W // 2, BAND_Y + 230), f"총 {len(games)}개", g11(150), YEL, 12, a=a)
            outlined(img, (W // 2, BAND_Y + 400), f"{won(total)} 사용!", f(80), WHITE, 10, a=ease((lt - 0.2) / 0.3))
            b = ease((lt - 0.8) / 0.4)
            if b > 0:
                layer = Image.new("RGBA", (W, H), (0, 0, 0, 0)); ld = ImageDraw.Draw(layer); fu = f(54)
                btn = "구독하고 월·수·금 장바구니 보기"
                tw = ld.textlength(btn, font=fu); x0 = (W - tw) / 2 - 50
                ld.rounded_rectangle([x0, 1110, x0 + tw + 100, 1220], 55, fill=PINK + (int(255 * b),), outline=BLACK + (int(255 * b),), width=5)
                ld.text(((W - tw) / 2, 1165), btn, font=fu, fill=WHITE + (int(255 * b),), anchor="lm")
                img.alpha_composite(layer)
        # cart shelf
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([40, shelf_y, W - 40, shelf_y + 190], 30, fill=CREAM + (235,), outline=NAVY, width=6)
        img.alpha_composite(cart, (64, shelf_y + 48))
        slot_w = (W - 260) / max(4, len(games))
        for j in range(len(games)):
            tj = T_IN + j * T_IT + 0.55
            if t < tj:
                continue
            p = ease((t - tj) / 0.35)
            th = thumbs[j]
            x = int(200 + j * slot_w + (slot_w - th.width) / 2)
            y = int(shelf_y + (190 - th.height) / 2 - (1 - p) * 260)
            img.alpha_composite(th, (x, y))
        # big centred captions
        for a_, b_, lines in caps:
            if a_ <= t < b_:
                y0 = (1360 if t >= t_o else 1330) - (len(lines) - 1) * 40
                for li, ln in enumerate(lines[:3]):
                    outlined(img, (W // 2, y0 + li * 80), ln, cap_font, WHITE, 9)
                break
        return img.convert("RGB")

    silent = out_mp4 + ".silent.mp4"
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                          "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", silent], stdin=subprocess.PIPE)
    for i in range(int(dur * FPS)):
        p.stdin.write(frame(i).tobytes())
    p.stdin.close(); p.wait()

    seed = int(today.isoformat().replace("-", ""))
    buf = A.music(dur, ["Dm", "G", "C", "Am"], bpm=128 + seed % 8, seed=seed % 97)
    A.place(buf, A.sfx_pop(), 0.0, 0.5)
    for k in range(len(games)):
        tk = T_IN + k * T_IT
        A.place(buf, A.sfx_whoosh(0.3), tk - 0.05, 0.35); A.place(buf, A.sfx_pop(), tk + 0.2, 0.4)
        A.place(buf, A.sfx_coin(), tk + 0.55, 0.45); A.place(buf, A.sfx_coin(), tk + 0.68, 0.3)
    A.place(buf, A.sfx_ding(), t_o + 0.1, 0.5)
    if v_intro is not None or any(v is not None for v, _ in v_items + v_outs):
        buf *= 0.42
        if v_intro is not None:
            A.place(buf, v_intro, 0.25, 1.0)
        for k, (v, _) in enumerate(v_items):
            if v is not None:
                A.place(buf, v, T_IN + k * T_IT + 0.15, 1.0)
        for (v, _), ts in zip(v_outs, out_starts):
            if v is not None:
                A.place(buf, v, ts, 1.0)
    wav = out_mp4 + ".wav"; A.finish(buf, wav)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", silent, "-i", wav, "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-af", "lowpass=f=8000,loudnorm=I=-16:TP=-1.5:LRA=11", "-shortest", "-movflags", "+faststart", out_mp4], check=True)
    os.remove(silent); os.remove(wav)
    return dur


def thumbnail(games, arts, budget, path):
    im = PB.checker(W, H).convert("RGBA")
    n = len(arts)
    cols = 2 if n > 1 else 1
    tw = W // cols
    for i, a in enumerate(arts[:4]):
        tile = PB.cover(a, tw, 420).convert("RGBA")
        im.alpha_composite(tile, ((i % cols) * tw, 520 + (i // cols) * 420))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 520], fill=NAVY)
    d.text((W // 2, 190), won(budget) + "으로", font=g11(150), fill=YEL, anchor="mm")
    d.text((W // 2, 370), "스팀 게임 몇 개?", font=f(110), fill=WHITE, anchor="mm")
    st = sticker(f"{n}개 구매!", f(150), PINK, WHITE, rot=-7, pad=(50, 20))
    im.alpha_composite(st, ((W - st.width) // 2, 1300))
    d = ImageDraw.Draw(im)
    d.text((W // 2, 1700), f"총 {won(sum(g['price'] for g in games))}", font=g11(90), fill=NAVY, anchor="mm")
    d.text((W // 2, 1860), "픽셀팬트리 · @pixelpantryhq", font=g11(36), fill=(150, 140, 160), anchor="mm")
    im.convert("RGB").save(path, quality=92)


def texts(games, budget, today):
    sd = DS.sale_day(today)
    total = sum(g["price"] for g in games)
    names = ", ".join(tts.short_name(g["name"]) for g in games[:2])
    title = (f"[스팀 {sd[0]} {sd[1]}일차] " if sd else "") + f"{won(budget)}으로 스팀 게임 {len(games)}개 산다면? — {names} 외"
    if len(title) > 90:
        title = title[:88] + "…"
    title += " #Shorts"
    lines = [f"🛒 {won(budget)} 장바구니 챌린지" + (f" · 스팀 {sd[0]} {sd[1]}일차" if sd else ""),
             "지금 할인 중이고 평가 좋은 스팀 게임만 골라 담았어요.", ""]
    for i, g in enumerate(games, 1):
        extra = f" · 스팀 평가 {g['rating']}%" if g.get("rating") else ""
        lines.append(f"{i}. {g['name']} — {won(g['price'])} (-{g['off']}%){extra}")
    lines += ["", f"합계 {won(total)} · 남은 돈 {won(budget - total)}", "",
              f"💬 여러분이라면 {won(budget)}으로 뭘 담을래요? 댓글로 알려주세요!",
              "매주 월·수·금 장바구니 챌린지, 매일 밤 9시 오늘의 스팀 특가를 올려요. 구독해 두면 좋은 세일을 놓치지 않아요 🔔", "",
              "가격은 스팀 한국 스토어 기준이며 바뀔 수 있어요.", "",
              "#Shorts #스팀할인 #스팀세일 #게임추천 #만원게임 #스팀게임추천"]
    return title, "\n".join(lines)


def main():
    os.makedirs(OUT, exist_ok=True)
    today = dt.datetime.now(KST).date()
    if len(sys.argv) > 1:
        today = dt.date.fromisoformat(sys.argv[1])  # testing
    made = today.weekday() in RUN_DAYS or os.environ.get("FORCE_RUN") == "1"
    gho = os.environ.get("GITHUB_OUTPUT")
    if gho:
        with open(gho, "a") as fh:
            fh.write(f"made={'true' if made else 'false'}\n")
    if not made:
        print("not a budget day", today); return
    games = json.load(open(DATA, encoding="utf-8"))
    hist_path = os.path.join(OUT, "history.json")
    history = json.load(open(hist_path, encoding="utf-8")) if os.path.exists(hist_path) else []
    ds = today.isoformat()
    prev = [h for h in history if h.get("date") != ds]
    budget = BUDGETS[len(prev) % len(BUDGETS)]
    recent = set(str(a) for h in prev[-6:] for a in h.get("apps", []))
    picked = pick(games, budget, recent)
    if len(picked) < 2:
        print("not enough games"); sys.exit(1)
    arts = [WS.load_art(g["app"]) for g in picked]
    mp4 = os.path.join(OUT, f"{ds}.mp4")
    dur = render(picked, arts, budget, today, mp4)
    thumbnail(picked, arts, budget, os.path.join(OUT, f"{ds}_thumb.jpg"))
    title, caption = texts(picked, budget, today)
    info = {"date": ds, "budget": budget, "duration": round(dur, 1), "title": title,
            "games": [{"app": g["app"], "name": g["name"], "price": g["price"], "off": g["off"], "rating": g.get("rating")} for g in picked]}
    json.dump(info, open(os.path.join(OUT, "latest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(os.path.join(OUT, "latest_title.txt"), "w", encoding="utf-8").write(title + "\n")
    open(os.path.join(OUT, "latest_caption.txt"), "w", encoding="utf-8").write(caption + "\n")
    history = prev + [{"date": ds, "budget": budget, "apps": [g["app"] for g in picked]}]
    json.dump(history[-200:], open(hist_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    vids = sorted(x for x in os.listdir(OUT) if x.endswith(".mp4"))
    for old in vids[:-6]:
        for ext in (".mp4", "_thumb.jpg"):
            pth = os.path.join(OUT, old[:-4] + ext)
            if os.path.exists(pth):
                os.remove(pth)
    print(title); print(caption)


if __name__ == "__main__":
    main()
