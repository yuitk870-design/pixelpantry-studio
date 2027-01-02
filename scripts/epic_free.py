"""Epic Games Store free games alert short (이번 주 에픽 무료 게임).

Runs daily on GitHub Actions right after Epic's free-game switch (16:00 UTC). Only makes a video when the
current free lineup is new (so it also catches the daily holiday mystery games). Writes
docs/epic/<date>.mp4, <date>_thumb.jpg, latest.json (with "new"), latest_title.txt, latest_caption.txt.
"""
import datetime as dt, io, json, os, re, subprocess, sys, tempfile
import numpy as np
import requests
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(__file__))
import audio as A
import tts
import weekly_shorts as WS
import pantry_badges as PB
import pantry_score as PS

ROOT = WS.ROOT
OUT = os.path.join(ROOT, "docs", "epic")
W, H, FPS = WS.W, WS.H, WS.FPS
f, text_c, ease = WS.f, WS.text_c, WS.ease
WHITE, GRAY, YEL, PINK, BLUE, GREEN = WS.WHITE, WS.GRAY, WS.YEL, WS.PINK, WS.BLUE, WS.GREEN
KST = dt.timezone(dt.timedelta(hours=9))
UA = {"User-Agent": "Mozilla/5.0 (PixelPantry epic alert)"}
API = "https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions"
DAYS = "월화수목금토일"


def parse_time(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def fetch():
    r = requests.get(API, params={"locale": "ko", "country": "KR", "allowCountries": "KR"}, headers=UA, timeout=30)
    els = r.json()["data"]["Catalog"]["searchStore"]["elements"]
    now = dt.datetime.now(dt.timezone.utc)
    cur, nxt = [], []
    for e in els:
        p = e.get("promotions") or {}
        imgs = {i["type"]: i["url"] for i in e.get("keyImages", [])}
        slug = e.get("productSlug") or next((m.get("pageSlug") for m in (e.get("catalogNs") or {}).get("mappings") or []), None)
        price = (e.get("price") or {}).get("totalPrice") or {}
        base = {"id": e.get("id"), "title": e["title"], "slug": slug, "imgs": imgs,
                "orig": (price.get("originalPrice") or 0) / (100 if price.get("currencyCode") == "USD" else 1)}
        for grp in p.get("promotionalOffers") or []:
            for o in grp["promotionalOffers"]:
                if o["discountSetting"]["discountPercentage"] == 0 and parse_time(o["startDate"]) <= now < parse_time(o["endDate"]):
                    cur.append(dict(base, end=o["endDate"]))
        for grp in p.get("upcomingPromotionalOffers") or []:
            for o in grp["promotionalOffers"]:
                if o["discountSetting"]["discountPercentage"] == 0:
                    nxt.append(dict(base, start=o["startDate"]))
    return cur, nxt


def is_mystery(g):
    return "mystery" in g["title"].lower() or "VaultClosed" in g["imgs"]


def free_score(app, name, orig, rating, reviews):
    """팬트리 스코어 for a free game: price timing and value are full marks, the rest comes from Steam."""
    x = PS.fetch_extra(app)
    if x.get("vr_only"):
        return None
    sc = PS.score({"app": app, "name": name, "price": 0, "regular": orig or 1, "off": 100, "low_krw": 0,
                   "rating": rating, "reviews": reviews}, x)
    sc["s"][0] = 20; sc["s"][2] = 20
    sc["total"] = sum(sc["s"])
    sc["grade"] = "S" if sc["total"] >= 90 else "A" if sc["total"] >= 80 else "B" if sc["total"] >= 70 else "C"
    return sc


def steam_info(name, orig=0):
    """Best-effort Steam rating + Korean support for a game with the same name."""
    try:
        r = requests.get("https://store.steampowered.com/api/storesearch/", params={"term": name, "cc": "kr", "l": "korean"},
                         headers=UA, timeout=20).json()
        items = r.get("items") or []
        norm = lambda s: "".join(ch for ch in s.lower() if ch.isalnum())
        names_of = lambda n: {norm(n)} | {norm(x) for x in re.findall(r"\(([^()]+)\)", n)}
        it = next((i for i in items if i.get("type") == "app" and norm(name) in names_of(i["name"])), None)
        if not it:
            return {}
        app = it["id"]
        s = requests.get("https://steamspy.com/api.php", params={"request": "appdetails", "appid": app}, headers=UA, timeout=20).json()
        pos, neg = int(s.get("positive") or 0), int(s.get("negative") or 0)
        d = requests.get("https://store.steampowered.com/api/appdetails", params={"appids": app, "cc": "kr", "l": "korean"},
                         headers=UA, timeout=20).json()[str(app)].get("data") or {}
        langs = d.get("supported_languages", "") or ""
        out = {"app": app, "korean": "한국어" in langs}
        if pos + neg >= 50:
            out["rating"] = round(pos * 100 / (pos + neg)); out["reviews"] = pos + neg
            try:
                out["score"] = free_score(app, name, orig, out["rating"], out["reviews"])
            except Exception as e:
                print("score failed", name, e)
        return out
    except Exception as e:
        print("steam lookup failed", name, e)
        return {}


def load_img(url, fallback=(616, 353)):
    try:
        r = requests.get(url, headers=UA, timeout=30)
        return Image.open(io.BytesIO(r.content)).convert("RGB")
    except Exception:
        return Image.new("RGB", fallback, (40, 40, 60))


def kst_deadline(iso):
    t = parse_time(iso).astimezone(KST)
    ampm = "오전" if t.hour < 12 else "오후"
    h = t.hour % 12 or 12
    when = "새벽 " + f"{t.hour}시" if t.hour < 6 else f"{ampm} {h}시"
    return f"{t.month}월 {t.day}일({DAYS[t.weekday()]}) {when}", f"{t.month}/{t.day}"


def make_card(g, art, info):
    cw, ch = 960, 1000
    card = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    card.paste(Image.new("RGBA", (cw, ch), (24, 24, 32, 255)), (0, 0), WS.rr_mask(cw, ch, 48))
    a = PB.cover(art, cw, 540, top=0.3)
    m = Image.new("L", a.size, 0); ImageDraw.Draw(m).rounded_rectangle([0, 0, a.width - 1, a.height + 60], 48, fill=255)
    card.paste(a, (0, 0), m)
    if info.get("score"):
        sh = PB.pixel_shield(info["score"]["grade"], info["score"]["total"], PX=6)
        card.alpha_composite(sh, (24, 20))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle([cw - 250, 28, cw - 28, 128], 30, fill=GREEN)
    d.text((cw - 139, 78), "무료", font=f(66, True), fill=(10, 10, 15), anchor="mm")
    y = 580
    for fnt, ln in WS.wrap_name(g["title"], cw - 100):
        d.text((50, y), ln, font=fnt, fill=WHITE); y += int(fnt.size * 1.3)
    y += 20
    d.text((50, y), "₩0", font=f(130, True), fill=YEL)
    if g.get("orig"):
        so = WS.won(g["orig"]); sx = 50 + d.textlength("₩0", font=f(130, True)) + 30
        d.text((sx, y + 62), so, font=f(56), fill=GRAY)
        d.line([sx, y + 98, sx + d.textlength(so, font=f(56)), y + 98], fill=GRAY, width=5)
    bits = []
    if info.get("rating"):
        bits.append(f"스팀 평가 {info['rating']}%")
    if info.get("korean"):
        bits.append("한국어 지원")
    if bits:
        d.text((50, y + 190), " · ".join(bits), font=f(40), fill=(150, 150, 170))
    return card


def narration(cur, infos, nxt_names, deadline):
    lines = ["이번 주 에픽 무료 게임!"]
    for g, info in zip(cur, infos):
        lines.append(f"{tts.short_name(g['title'])}!")
        if info.get("score"):
            lines.append(f"팬트리 스코어 {info['score']['total']}점, {info['score']['grade']}등급! 무료라 가격은 만점이에요!")
        elif info.get("rating", 0) >= 80:
            lines.append(f"스팀 평가 {info['rating']}%!")
    lines.append(f"{deadline}까지 받으면 평생 내 거예요!")
    if nxt_names:
        lines.append(f"다음 무료 게임은 {nxt_names}!")
    lines.append("놓치지 않게 구독해 두세요!")
    return lines


def render(cur, arts, infos, nxt_names, deadline, out_mp4):
    bg = WS.build_bg()
    cards = [make_card(g, a, i) for g, a, i in zip(cur, arts, infos)]
    sents = narration(cur, infos, nxt_names, deadline)
    parts, cues, t = [], [], 0.05
    for s in sents:
        sig, d = tts.say(s, rate="+15%")
        if sig is not None:
            parts.append((sig, t)); cues.append((t, t + d + 0.08, s)); t += d + 0.12
    caps = PB.Captions(cues)
    scored = [(k, i["score"]) for k, i in enumerate(infos) if i.get("score")]
    toast_cue = next((c for c in cues if c[2].startswith("팬트리 스코어")), None)
    toast = PB.achievement(scored[0][1]["grade"], scored[0][1]["total"]) if scored and toast_cue else None
    T_HOOK = 1.6
    talls = [load_img(g["imgs"].get("OfferImageTall") or g["imgs"].get("Thumbnail") or next(iter(g["imgs"].values()))) for g in cur[:1]]
    names = cur[0]["title"] + (f" 외 {len(cur) - 1}개" if len(cur) > 1 else "")
    import clips as CL
    hook = PB.Hook(talls if len(cur) == 1 else arts, [("지금 공짜!", 210, YEL, 330), ("에픽 무료 게임", 110, WHITE, 510), (names, 110, WHITE, 1430)],
                   clip=CL.best_clip([i["app"] for i in infos if i.get("app")], 2.0, FPS))
    T_CARDS = max(3.2 * len(cards), (t - T_HOOK) * 0.75)
    T_CARD = T_CARDS / len(cards)
    dur = max(T_HOOK + T_CARDS + 2.6, t + 0.8)
    t_out = T_HOOK + T_CARDS
    n = int(dur * FPS)

    def frame(i):
        tt = i / FPS
        img = bg.copy().convert("RGBA")
        if tt < T_HOOK:
            img = hook.frame(tt, T_HOOK)
        elif tt < t_out + 0.3:
            k = min(len(cards) - 1, int((tt - T_HOOK) // T_CARD)); lt = tt - T_HOOK - k * T_CARD
            p = ease(lt / 0.45)
            if k > 0 and lt < 0.45:
                img.alpha_composite(cards[k - 1], (int(60 - p * W), 430))
            img.alpha_composite(cards[k], (int(60 + (1 - p) * W), 430))
            text_c(img, 1500, f"{deadline}까지", f(60, True), YEL)
            if nxt_names:
                text_c(img, 1600, f"다음 무료: {nxt_names}", f(46, True), (170, 185, 235))
        else:
            a = ease((tt - t_out - 0.3) / 0.5)
            text_c(img, 600, "매주 에픽 무료 게임", f(76, True), WHITE, a)
            text_c(img, 710, "월·수·금·일 밤 9시 특가", f(72, True), YEL, a)
            b = ease((tt - t_out - 0.7) / 0.5)
            if b > 0:
                layer = Image.new("RGBA", (W, H), (0, 0, 0, 0)); ld = ImageDraw.Draw(layer); fu = f(58, True)
                btn = "구독하고 놓치지 않기"; tw = ld.textlength(btn, font=fu); x0 = (W - tw) / 2 - 56
                ld.rounded_rectangle([x0, 900, x0 + tw + 112, 1020], 60, fill=PINK + (int(255 * b),))
                ld.text(((W - tw) / 2, 916), btn, font=fu, fill=WHITE + (int(255 * b),))
                img.alpha_composite(layer)
                text_c(img, 1400, "픽셀팬트리 · @pixelpantryhq", f(46, True), WHITE, b)
        if toast is not None and toast_cue[0] <= tt < t_out + 0.3:
            kk = ease((tt - toast_cue[0]) / 0.35)
            img.alpha_composite(toast, ((W - toast.width) // 2, int(-200 + 230 * kk)))
        caps.draw(img, tt, 415, not_before=T_HOOK)
        return img.convert("RGB")

    silent = out_mp4 + ".silent.mp4"
    pr = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                           "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", silent], stdin=subprocess.PIPE)
    for i in range(n):
        pr.stdin.write(frame(i).tobytes())
    pr.stdin.close(); pr.wait()
    buf = A.music(dur, ["F", "C", "G", "Am"], bpm=126, seed=11) * 0.45
    for sig, t0 in parts:
        A.place(buf, sig, t0, 1.0)
    A.place(buf, A.sfx_pop(), 0.0, 0.5); A.place(buf, A.sfx_coin(), 0.5, 0.35)
    for k in range(len(cards)):
        A.place(buf, A.sfx_whoosh(0.35), T_HOOK + k * T_CARD, 0.35)
    if toast is not None:
        A.place(buf, A.sfx_ding(), toast_cue[0], 0.5); A.place(buf, A.sfx_coin(), toast_cue[0] + 0.12, 0.3)
    wav = out_mp4 + ".wav"; A.finish(buf, wav)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", silent, "-i", wav, "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-af", "lowpass=f=8000,loudnorm=I=-16:TP=-1.5:LRA=11", "-shortest", "-movflags", "+faststart", out_mp4], check=True)
    os.remove(silent); os.remove(wav)
    return dur


def thumb(g, art_tall, deadline_short, path, sc=None):
    im = PB.checker(W, H).convert("RGBA")
    top = PB.cover(art_tall, W, 1240, top=0.1).convert("RGBA")
    mask = Image.new("L", (W, 1240), 255); md = ImageDraw.Draw(mask)
    for yy in range(1000, 1240):
        md.line([(0, yy), (W, yy)], fill=int(255 * (1240 - yy) / 240))
    im.paste(top, (0, 0), mask)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([150, 110, 930, 240], 65, fill=PB.YEL, outline=PB.NAVY, width=6)
    d.text((540, 175), "이번 주 에픽 무료 게임", font=PB.f(66), fill=PB.NAVY, anchor="mm")
    sp = Image.new("RGBA", (640, 300), (0, 0, 0, 0)); spd = ImageDraw.Draw(sp)
    spd.rounded_rectangle([20, 20, 620, 280], 55, fill=(46, 190, 120), outline=WHITE, width=12)
    spd.text((320, 150), "FREE", font=PB.f(170), fill=WHITE, anchor="mm")
    sp = sp.rotate(-6, expand=True, resample=Image.BICUBIC); im.alpha_composite(sp, ((W - sp.width) // 2, 930))
    if sc:
        b = PB.pixel_shield(sc["grade"], sc["total"], PX=10)
        im.alpha_composite(b, (W - b.width - 25, 470))
    d = ImageDraw.Draw(im)
    name, fn = PB.fit(d, g["title"], 96, 980)
    d.text((540, 1380), name, font=fn, fill=PB.NAVY, anchor="mm")
    d.text((540, 1545), "₩0", font=PB.f(160), fill=PB.PINK, anchor="mm", stroke_width=7, stroke_fill=PB.NAVY)
    pill = f"~{deadline_short}까지 무료"; pw = d.textlength(pill, font=PB.f(62)) + 120
    d.rounded_rectangle([540 - pw / 2, 1680, 540 + pw / 2, 1786], 53, fill=PB.YEL, outline=PB.NAVY, width=5)
    d.text((540, 1733), pill, font=PB.f(62), fill=PB.NAVY, anchor="mm")
    d.text((540, 1865), "픽셀팬트리 · @pixelpantryhq", font=PB.g11(36), fill=(150, 140, 160), anchor="mm")
    im.convert("RGB").save(path, quality=92)


def main():
    os.makedirs(OUT, exist_ok=True)
    today = dt.datetime.now(KST).date(); ds = today.isoformat()
    cur, nxt = fetch()
    cur = [g for g in cur if not is_mystery(g)] or cur
    hist_path = os.path.join(OUT, "history.json")
    history = json.load(open(hist_path, encoding="utf-8")) if os.path.exists(hist_path) else []
    key = "|".join(sorted(g["id"] for g in cur))
    latest = os.path.join(OUT, "latest.json")
    if not cur or any(h.get("key") == key for h in history):
        print("no new free games", key)
        json.dump({"date": ds, "new": False}, open(latest, "w"), ensure_ascii=False)
        return
    infos = [steam_info(g["title"], g.get("orig", 0)) for g in cur]
    arts = [load_img(g["imgs"].get("OfferImageWide") or g["imgs"].get("DieselStoreFrontWide") or next(iter(g["imgs"].values()))) for g in cur]
    deadline, dl_short = kst_deadline(cur[0]["end"])
    nxt_names = ", ".join(sorted({"미스터리 게임" if is_mystery(g) else g["title"] for g in nxt})[:2])
    mp4 = os.path.join(OUT, f"{ds}.mp4")
    dur = render(cur, arts, infos, nxt_names, deadline, mp4)
    tall = load_img(cur[0]["imgs"].get("OfferImageTall") or cur[0]["imgs"].get("Thumbnail") or next(iter(cur[0]["imgs"].values())))
    th = os.path.join(OUT, f"{ds}_thumb.jpg"); thumb(cur[0], tall, dl_short, th, infos[0].get("score"))
    names = ", ".join(g["title"] for g in cur)
    title = f"이번 주 에픽 무료 게임 — {names} (~{dl_short}) #Shorts"
    if len(title) > 100:
        title = f"이번 주 에픽 무료 게임 — {cur[0]['title'][:40]} 외 (~{dl_short}) #Shorts"
    lines = ["🎁 이번 주 에픽게임즈 스토어 무료 게임", ""]
    for g, info in zip(cur, infos):
        ln = f"• {g['title']}" + (f" (정가 {WS.won(g['orig'])})" if g.get("orig") else "")
        extra = [x for x in ([f"스팀 평가 {info['rating']}%"] if info.get("rating") else []) + (["한국어 지원"] if info.get("korean") else [])]
        lines.append(ln + (" — " + " · ".join(extra) if extra else ""))
        if info.get("score"):
            sc = info["score"]
            lines.append(f"  🏆 팬트리 스코어 {sc['total']}점 ({sc['grade']}등급) · 무료라 가격 타이밍·가성비는 만점")
        if g.get("slug"):
            lines.append(f"  https://store.epicgames.com/ko/p/{g['slug']}")
    lines += ["", f"⏰ {deadline}까지 받으면 계정에 영구 소장돼요.",
              f"🔜 다음 무료 게임: {nxt_names}" if nxt_names else "", "",
              "매주 에픽 무료 게임, 월·수·금·일 밤 9시 오늘의 스팀 특가를 소개해요. 구독해 두면 놓치지 않아요 🔔",
              "💬 다음에 소개했으면 하는 게임이 있으면 댓글로 알려주세요!", "",
              "#Shorts #에픽무료 #에픽게임즈 #무료게임 #스팀특가 #게임할인"]
    caption = "\n".join(x for i, x in enumerate(lines) if not (x == "" and i > 0 and lines[i - 1] == ""))
    info = {"date": ds, "new": True, "key": key, "games": [g["title"] for g in cur], "duration": round(dur, 1), "title": title}
    json.dump(info, open(latest, "w"), ensure_ascii=False, indent=1)
    open(os.path.join(OUT, "latest_title.txt"), "w", encoding="utf-8").write(title + "\n")
    open(os.path.join(OUT, "latest_caption.txt"), "w", encoding="utf-8").write(caption + "\n")
    history.append({"date": ds, "key": key, "games": [g["title"] for g in cur]})
    json.dump(history[-60:], open(hist_path, "w"), ensure_ascii=False, indent=1)
    vids = sorted(x for x in os.listdir(OUT) if x.endswith(".mp4"))
    for old in vids[:-6]:
        for ext in (".mp4", "_thumb.jpg"):
            pth = os.path.join(OUT, old[:-4] + ext)
            if os.path.exists(pth):
                os.remove(pth)
    print(title); print(caption)


if __name__ == "__main__":
    main()
