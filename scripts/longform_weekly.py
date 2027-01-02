"""Long-form video: weekly 이번 주 스팀 세일 TOP 10, or --kind winter (스팀 겨울 세일 TOP 15).

Picks the 10 best-scoring Steam games on sale (pantry_score), then builds a 1920x1080 video:
intro -> 10th ... 1st (official trailer + score card + Korean narration) -> outro recap.
Writes the mp4 to --out (too big for the repo) and docs/longform/latest.json, latest_title.txt,
latest_caption.txt (with chapters) and <date>_thumb.jpg.
"""
import argparse, datetime as dt, json, os, shutil, subprocess, sys, tempfile, time
import numpy as np
import requests
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(__file__))
import audio as A
import tts
import pantry_score as PS
import pantry_badges as PB
from pantry_badges import f, g11, NAVY, CREAM, WHITE, BLACK, PINK, YEL, GRAD

ROOT = PB.ROOT
DATA = os.path.join(ROOT, "site", "game", "data.json")
OUTDIR = os.path.join(ROOT, "docs", "longform")
KST = dt.timezone(dt.timedelta(hours=9))
UA = {"User-Agent": "Mozilla/5.0 (PixelPantry longform)"}
W, H, FPS = 1920, 1080, 30
GREEN = (46, 190, 120); GRAY = (150, 140, 160)
TR = (60, 150, 1040, 585)  # trailer box x, y, w, h (captions go right below it)
RATE = "+15%"  # with tts default voice (현수) and pitch +6Hz
KINDS = {
    "weekly": {"head": "이번 주 스팀 세일", "short": "이번 주 스팀 세일 TOP {n}", "recap": "이번 주 TOP {n} 정리",
               "intro": "안녕하세요, 픽셀팬트리예요! 이번 주 스팀 세일에서 팬트리 스코어로 고른 탑 {nw}! {n}위부터 바로 시작할게요! ",
               "outro_mid": "월, 수, 금, 일 밤 9시에는 오늘의 특가 쇼츠, 매주 일요일에는 주간 총정리가 올라와요. ",
               "title": "이번 주 스팀 세일 TOP {n} — {top} | 팬트리 스코어 ({week})",
               "title2": "이번 주 스팀 세일 TOP {n} | 팬트리 스코어 ({week})",
               "lead": "팬트리 스코어로 고른 이번 주 스팀 세일 TOP {n}이에요.", "tags": "#스팀할인 #스팀세일 #게임할인 #스팀특가 #팬트리스코어"},
    "winter": {"head": "스팀 겨울 세일", "short": "스팀 겨울 세일 꼭 살 게임 TOP {n}", "recap": "겨울 세일 TOP {n} 정리",
               "intro": "스팀 겨울 세일, 아직 안 늦었어요! 픽셀팬트리가 팬트리 스코어로 고른, 이번 겨울 꼭 살 게임 탑 {nw}! {n}위부터 바로 갑니다! ",
               "outro_mid": "세일 기간에 놓치지 마시고, 밤 9시 오늘의 특가 쇼츠도 챙겨 보세요. ",
               "title": "스팀 겨울 세일 꼭 살 게임 TOP {n} — {top} | 팬트리 스코어 ({year})",
               "title2": "스팀 겨울 세일 꼭 살 게임 TOP {n} | 팬트리 스코어 ({year})",
               "lead": "팬트리 스코어로 고른 스팀 겨울 세일 꼭 살 게임 TOP {n}이에요. 세일 끝나기 전에 챙기세요!",
               "tags": "#스팀겨울세일 #스팀세일 #스팀할인 #게임할인 #팬트리스코어"},
}
NUM_WORD = {10: "텐", 15: "피프틴", 20: "트웬티"}


def won(v):
    return "₩{:,}".format(int(round(v)))


# ---------------- picking ----------------
def live_price(app):
    try:
        r = requests.get("https://store.steampowered.com/api/appdetails", params={"appids": app, "cc": "kr", "l": "koreana"},
                         headers=UA, timeout=30)
        d = r.json()[str(app)]
        po = (d.get("data") or {}).get("price_overview") or {}
        if not d.get("success") or not po:
            return None
        return {"price": po["final"] / 100, "regular": po["initial"] / 100, "off": int(po.get("discount_percent") or 0)}
    except Exception:
        return None


def recent_apps(today, weeks=2):
    """Games shown in the last weekly videos: leave them out so every week has a new line-up and a new #1."""
    past = []
    for fn in sorted(os.listdir(OUTDIR), reverse=True):
        if fn[:2] == "20" and fn.endswith(".json") and fn[:10] < today.isoformat():
            d = json.load(open(os.path.join(OUTDIR, fn), encoding="utf-8"))
            if d.get("kind") == "weekly":
                past.append({t["app"] for t in d.get("top", [])})
        if len(past) >= weeks:
            break
    return set().union(*past) if past else set()


def pick(n=10, skip=()):
    games = [g for g in json.load(open(DATA, encoding="utf-8")) if g["app"] not in skip]
    pool = [g for g in games if g.get("off", 0) >= 30 and (g.get("rating") or 0) >= 70 and g.get("reviews", 0) >= 1000]
    pool.sort(key=lambda g: g["off"] * 2 + (g.get("rating") or 0) + min(g.get("reviews", 0), 200000) / 10000, reverse=True)
    scored = []
    for g in pool[:45]:
        x = PS.fetch_extra(g["app"])
        time.sleep(1.0)  # SteamSpy asks for ~1 request per second
        if x.get("vr_only"):
            continue
        scored.append((g, x, PS.score(g, x)))
    scored.sort(key=lambda t: t[2]["total"], reverse=True)
    out = []
    for g, x, s in scored:
        lp = live_price(g["app"])
        if not lp or lp["off"] <= 0:
            continue
        g = dict(g, **lp)
        if g.get("low_krw") and g["low_krw"] > g["price"]:
            g["low_krw"] = g["price"]
        s = PS.score(g, x)
        s["regular"] = g["regular"]
        out.append(s)
        if len(out) >= n + 3:
            break
    out.sort(key=lambda s: s["total"], reverse=True)
    return out[:n]


# ---------------- media helpers ----------------
def trailer_clip(app, seconds, out_mp4):
    """Official Steam trailer -> muted 1120x630 clip (about `seconds` long). Returns True on success."""
    try:
        r = requests.get("https://store.steampowered.com/api/appdetails", params={"appids": app, "filters": "movies"},
                         headers=UA, timeout=30)
        movies = (r.json()[str(app)].get("data") or {}).get("movies") or []
        if not movies:
            return False
        mv = next((m for m in movies if m.get("highlight")), movies[0])
        if not mv.get("hls_h264"):
            return False
        base = mv["hls_h264"].split("?")[0].rsplit("/", 1)[0] + "/"
        master = requests.get(mv["hls_h264"], headers=UA, timeout=30).text.splitlines()
        variants = [l for l in master if l.endswith(".m3u8") and "video" in l]
        var = next((v for v in variants if "_1_" in v), variants[0] if variants else None)
        pl = requests.get(base + var, headers=UA, timeout=30).text.splitlines()
        init = [l.split('"')[1] for l in pl if "EXT-X-MAP" in l]
        segs = [l for l in pl if l.endswith(".m4s")]
        if not init or not segs:
            return False
        k0 = min(len(segs) - 1, max(1, int(len(segs) * 0.25)))
        need = int(seconds / 3) + 1
        data = requests.get(base + init[0], headers=UA, timeout=30).content
        for s in segs[k0:k0 + need]:
            data += requests.get(base + s, headers=UA, timeout=60).content
        src = out_mp4 + ".src.mp4"
        open(src, "wb").write(data)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-an", "-vf",
                        f"scale={TR[2]}:{TR[3]}:force_original_aspect_ratio=increase,crop={TR[2]}:{TR[3]},fps={FPS},setsar=1",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", out_mp4], check=True)
        os.remove(src)
        return True
    except Exception as e:
        print("trailer failed", app, e)
        return False


def voice(text):
    sig, dur = tts.say(text, rate=RATE)
    return sig, dur


def split_sentences(text):
    import re
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+", text.strip()) if x.strip()]


def speak(sentences, t0, gap=0.12):
    """TTS each sentence -> audio parts, subtitle cues [(start, end, text)], end time, start times."""
    parts, cues, starts, t = [], [], [], t0
    for snt in sentences:
        sig, d = voice(snt)
        starts.append(t)
        if sig is not None:
            parts.append((sig, t)); cues.append((t, t + d + 0.05, snt)); t += d + gap
    return parts, cues, t, starts


SUB_STYLES = {  # (left, right, bottom) margins in 1920x1080
    "game": (80, 760, 300),
    "intro": (100, 100, 150),
    "outro": (100, 100, 12),
}


def write_ass(cues, path, where):
    def ts(x):
        x = max(0, x); h = int(x // 3600); m = int(x % 3600 // 60); sec = x % 60
        return f"{h}:{m:02d}:{sec:05.2f}"
    ml, mr, mv = SUB_STYLES[where]
    head = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\nWrapStyle: 0\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, "
            "StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Sub,Noto Sans CJK KR,52,&H00FFFFFF,&H00FFFFFF,&H0040222A,&H0040222A,-1,0,0,0,100,100,0,0,3,10,0,2,{ml},{mr},{mv},1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(head)
        for a, b, t in cues:
            fh.write(f"Dialogue: 0,{ts(a)},{ts(b)},Sub,,0,0,0,,{t}\n")


def write_audio(parts, sfx, dur, path):
    buf = np.zeros(int(dur * A.SR))
    for sig, t in parts:
        if sig is not None:
            A.place(buf, sig, t, 1.0)
    for s, t, gn in sfx:
        A.place(buf, s, t, gn)
    peak = np.max(np.abs(buf)) or 1
    buf = buf / peak * 0.89
    from scipy.io import wavfile
    wavfile.write(path, A.SR, (np.stack([buf, buf], axis=1) * 32767).astype(np.int16))


def make_caps(cues, tmp, tag, where):
    """Narrator caption PNGs -> [(png, x, y, start, end)]. where: game (over the trailer), intro, outro."""
    out = []
    for k, (a, b, text) in enumerate(cues):
        im = PB.caption(text, maxw=1760, size=52)
        pth = os.path.join(tmp, f"cap_{tag}_{k}.png"); im.save(pth)
        bottom = 945 if where == "intro" else 1072  # game/outro: bottom band of the screen
        out.append((pth, (W - im.width) // 2, bottom - im.height, a, b))
    return out


def encode(bg_png, dur, audio_wav, out_mp4, trailer=None, overlays=(), caps=()):
    """bg still + optional trailer at TR + overlays [(png, x, y, fade_in_at or None, fade_out_at or None)]."""
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.2f}", "-i", bg_png]
    fc, last, idx = [], "0:v", 1
    if trailer:
        cmd += ["-stream_loop", "-1", "-t", f"{dur:.2f}", "-i", trailer]
        fc.append(f"[{idx}:v]setpts=PTS-STARTPTS[tr];[{last}][tr]overlay={TR[0]}:{TR[1]}:shortest=0[v{idx}]")
        last = f"v{idx}"; idx += 1
    for png, x, y, fin, fout in overlays:
        cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.2f}", "-i", png]
        chain = f"[{idx}:v]format=rgba"
        if fin is not None:
            chain += f",fade=t=in:st={fin:.2f}:d=0.3:alpha=1"
        if fout is not None:
            chain += f",fade=t=out:st={fout:.2f}:d=0.4:alpha=1"
        fc.append(f"{chain}[o{idx}];[{last}][o{idx}]overlay={x}:{y}[v{idx}]")
        last = f"v{idx}"; idx += 1
    for png, x, y, a0, b0 in caps:
        cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.2f}", "-i", png]
        fc.append(f"[{idx}:v]format=rgba[c{idx}];[{last}][c{idx}]overlay={x}:{y}:enable='between(t,{a0:.2f},{b0:.2f})'[v{idx}]")
        last = f"v{idx}"; idx += 1
    cmd += ["-i", audio_wav]
    cmd += ["-filter_complex", ";".join(fc) if fc else "[0:v]null[vout]", "-map", f"[{last}]" if fc else "[vout]",
            "-map", f"{idx}:a", "-t", f"{dur:.2f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", str(A.SR), "-ac", "2", out_mp4]
    subprocess.run(cmd, check=True)


# ---------------- drawing ----------------
def fit_font(d, text, size, maxw, minsize=34):
    while size > minsize and d.textlength(text, font=f(size)) > maxw:
        size -= 2
    while d.textlength(text, font=f(size)) > maxw and len(text) > 2:
        text = text[:-2] + "…"
    return text, f(size)


def header(d, left, week, label="이번 주 스팀 세일 TOP 10"):
    x1 = 60 + d.textlength(left, font=f(54)) + 70
    d.rounded_rectangle([60, 40, x1, 130], 45, fill=PINK, outline=NAVY, width=5)
    d.text((95, 85), left, font=f(54), fill=WHITE, anchor="lm")
    d.text((1860, 85), f"{label} · {week}", font=g11(30), fill=GRAY, anchor="rm")
    return x1


def game_bg(r, rank, week, has_trailer, label):
    im = PB.checker(W, H); d = ImageDraw.Draw(im)
    x1 = header(d, f"{rank}위", week, label)
    x, y, w, h = TR
    name, fn = fit_font(d, r["name"], 64, TR[0] + TR[2] - x1 - 25)
    d.text((x1 + 25, 85), name, font=fn, fill=NAVY, anchor="lm")
    d.rectangle([x + 14, y + 14, x + w + 14, y + h + 14], fill=NAVY)
    if not has_trailer:
        art = PB.tall_art(r["app"])
        if art is not None:
            im.paste(PB.cover(art, w, h, top=0.2), (x, y))
    d.rectangle([x - 6, y - 6, x + w + 6, y + h + 6], outline=NAVY, width=8)
    PY_ = 800  # price row centre, right under the trailer (bottom band 905..1075 is for captions)
    p = f"-{r['off']}%  {won(r['price'])}"
    pw = d.textlength(p, font=f(50)) + 64
    d.rounded_rectangle([60, PY_ - 40, 60 + pw, PY_ + 40], 24, fill=PINK)
    d.text((92, PY_), p, font=f(50), fill=WHITE, anchor="lm")
    if r.get("regular") and r["regular"] > r["price"]:
        rx = 60 + pw + 28; rs = won(r["regular"])
        d.text((rx, PY_), rs, font=f(38), fill=GRAY, anchor="lm")
        d.line([rx, PY_ + 2, rx + d.textlength(rs, font=f(38)), PY_ + 2], fill=GRAY, width=4)
    weak, good, verdict = PS.reasons(r)
    vc = GREEN if verdict == "지금 사세요" else YEL if verdict == "사도 괜찮아요" else PINK
    vt = f"판정: {verdict}"; vw = d.textlength(vt, font=f(42)) + 64; vr = TR[0] + TR[2]
    d.rounded_rectangle([vr - vw, PY_ - 38, vr, PY_ + 38], 38, fill=vc, outline=NAVY, width=4)
    d.text((vr - vw / 2, PY_), vt, font=f(42), fill=NAVY if vc == YEL else WHITE, anchor="mm")
    # right panel
    X = 1250
    sh = PB.pixel_shield(r["grade"], r["total"], PX=6)
    im.paste(sh, (X - 10, 150), sh)
    d.text((1860, 155), str(r["total"]), font=f(140), fill=NAVY, anchor="rt")
    d.text((1860, 315), "/ 100", font=f(34), fill=GRAY, anchor="rt")
    d.text((1860, 360), "팬트리 스코어", font=g11(28), fill=GRAY, anchor="rt")
    y = 425
    for lab, v in zip(PS.LABELS, r["s"]):
        d.text((X, y + 21), lab, font=f(30), fill=NAVY, anchor="lm")
        bx0, bx1 = X + 225, X + 545
        d.rounded_rectangle([bx0, y, bx1, y + 42], 12, fill=WHITE, outline=NAVY, width=4)
        col = GREEN if v >= 17 else YEL if v >= 13 else PINK
        if v > 0:
            d.rounded_rectangle([bx0 + 5, y + 5, bx0 + 5 + int((bx1 - bx0 - 10) * v / 20), y + 37], 9, fill=col)
        d.text((1860, y + 21), str(v), font=f(36), fill=NAVY, anchor="rm")
        y += 58
    y += 10
    fn_ = f(28)
    for lab, items, col in (("좋은 점", good[:3], GREEN), ("아쉬운 점", weak[:3], PINK)):
        if not items:
            continue
        d.text((X, y), lab, font=f(28), fill=col, anchor="lt")
        line = ""
        rows = []
        for it in items:
            t = it if not line else line + " · " + it
            if d.textlength(t, font=fn_) <= 470:
                line = t
            else:
                rows.append(line); line = it
        rows.append(line)
        for ln in rows[:2 if lab == "좋은 점" and weak else 2][:1 if (lab == "좋은 점" and weak) else 2]:
            d.text((X + 140, y), ln, font=fn_, fill=NAVY, anchor="lt"); y += 40
        y += 8
    return im


def rank_splash(rank):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    cx, cy = TR[0] + TR[2] // 2, TR[1] + TR[3] // 2
    d.rectangle([TR[0], TR[1], TR[0] + TR[2], TR[1] + TR[3]], fill=(16, 12, 24, 150))
    d.text((cx, cy), f"{rank}위", font=f(260), fill=YEL, anchor="mm", stroke_width=14, stroke_fill=NAVY)
    return im


def fan(im, apps, x0, y0, size=(300, 450), step=210):
    rots = [-8, 5, -3]
    for i, app in enumerate(apps[:3]):
        art = PB.tall_art(app)
        if art is None:
            continue
        a = PB.cover(art, *size)
        c = Image.new("RGBA", (size[0] + 16, size[1] + 16), NAVY + (255,)); c.paste(a, (8, 8))
        c = c.rotate(rots[i], expand=True, resample=Image.BICUBIC)
        im.alpha_composite(c, (x0 + i * step, y0 + (i % 2) * 30))


def intro_bg(top, week, K):
    im = PB.checker(W, H).convert("RGBA"); d = ImageDraw.Draw(im)
    fan(im, [r["app"] for r in top[:3]], 60, 230, size=(330, 495), step=230)
    d = ImageDraw.Draw(im)
    X = 1010
    d.text((X, 150), K["head"], font=f(96), fill=NAVY, anchor="lt")
    d.text((X - 8, 270), f"TOP {len(top)}", font=f(250), fill=PINK, anchor="lt", stroke_width=12, stroke_fill=NAVY)
    d.rounded_rectangle([X, 600, X + 520, 690], 45, fill=NAVY)
    d.text((X + 260, 645), "팬트리 스코어로 골랐어요", font=g11(40), fill=YEL, anchor="mm")
    d.text((X, 735), week, font=f(44), fill=GRAY, anchor="lt")
    cx = 60
    for lab in PS.LABELS:
        t = f"{lab} 20"
        tw = d.textlength(t, font=f(34)) + 50
        d.rounded_rectangle([cx, 960, cx + tw, 1030], 35, fill=WHITE, outline=NAVY, width=4)
        d.text((cx + tw / 2, 995), t, font=f(34), fill=NAVY, anchor="mm")
        cx += tw + 22
    d.text((1860, 995), "= 100점", font=f(44), fill=PINK, anchor="rm")
    return im.convert("RGB")


def outro_bg(top, week, K):
    im = PB.checker(W, H); d = ImageDraw.Draw(im)
    d.text((W // 2, 80), K["recap"].format(n=len(top)) + f" · {week}", font=f(64), fill=NAVY, anchor="mm")
    rows = (len(top) + 1) // 2
    rh = min(118, 600 // rows); bh = rh - 16; c = bh / 2
    for i, r in enumerate(top):
        col, row = i // rows, i % rows
        x = 90 + col * 900; y = 160 + row * rh
        gc = GRAD[r["grade"]][1]
        d.rounded_rectangle([x, y, x + 840, y + bh], 18, fill=WHITE, outline=NAVY, width=4)
        d.text((x + 30, y + c), f"{i + 1}", font=f(int(bh * 0.5)), fill=PINK, anchor="lm")
        d.rounded_rectangle([x + 95, y + 10, x + 95 + bh - 20 + 16, y + bh - 10], 12, fill=gc)
        d.text((x + 95 + (bh - 4) / 2, y + c), r["grade"], font=g11(int(bh * 0.45)), fill=WHITE, anchor="mm")
        name, fn = fit_font(d, r["name"], int(bh * 0.4), 330, minsize=24)
        d.text((x + 200, y + c), name, font=fn, fill=NAVY, anchor="lm")
        d.text((x + 815, y + c), f"{r['total']}점 · {won(r['price'])}", font=f(int(bh * 0.34)), fill=NAVY, anchor="rm")
    d.rounded_rectangle([560, 800, 1360, 910], 55, fill=PINK, outline=NAVY, width=5)
    d.text((960, 855), "구독하고 매주 받아보기", font=f(56), fill=WHITE, anchor="mm")
    d.text((960, 975), "월·수·금·일 밤 9시 오늘의 특가 쇼츠 · 매주 일요일 주간 총정리", font=f(40), fill=NAVY, anchor="mm")
    d.text((960, 1040), "픽셀팬트리 · @pixelpantryhq", font=g11(32), fill=GRAY, anchor="mm")
    return im


def long_thumb(top, path, K):
    TW, TH = 1280, 720
    im = PB.checker(TW, TH, 32).convert("RGBA")
    fan(im, [top[1]["app"], top[0]["app"], top[2]["app"]], 20, 200, size=(260, 390), step=165)
    d = ImageDraw.Draw(im)
    X = 680
    d.text((X, 70), K["head"], font=f(72), fill=NAVY, anchor="lt")
    d.text((X - 8, 160), f"TOP {len(top)}", font=f(165), fill=PINK, anchor="lt", stroke_width=9, stroke_fill=NAVY)
    n_s = sum(1 for r in top if r["grade"] == "S")
    pill = f"S등급 {n_s}개!" if n_s else f"최대 -{max(r['off'] for r in top)}%"
    d.rounded_rectangle([X, 430, X + 420, 520], 45, fill=YEL, outline=NAVY, width=5)
    d.text((X + 210, 475), pill, font=f(56), fill=NAVY, anchor="mm")
    d.rounded_rectangle([X, 560, X + 520, 640], 20, fill=NAVY)
    d.text((X + 260, 600), "팬트리 스코어로 골랐어요", font=g11(38), fill=YEL, anchor="mm")
    sh = PB.pixel_shield(top[0]["grade"], top[0]["total"], PX=6)
    im.alpha_composite(sh, (20, 10))
    im.convert("RGB").save(path, quality=92)


# ---------------- narration ----------------
def game_lines(r, rank):
    name = tts.short_name(r["name"])
    lead = "대망의 1위!" if rank == 1 else f"{rank}위!"
    price = f"{int(round(r['price'])):,}원"
    p1 = (f"{lead} {name}! 무려 {r['off']}% 할인, 단돈 {price}이에요!" if r["off"] >= 70
          else f"{lead} {name}! 지금 {r['off']}% 할인해서 {price}이에요!")
    p2 = f"팬트리 스코어는요, {r['total']}점! {r['grade']}등급이에요!"
    rt = r.get("rating") or 0
    s = []
    s.append(f"스팀 평가는 {rt}%로 " + ("압도적으로 좋아요!" if rt >= 95 else "매우 좋아요!" if rt >= 90 else "좋은 편이에요." if rt >= 80 else "호불호가 있어요."))
    if r["s"][0] == 20:
        s.append("게다가 지금이 역대 최저가예요!")
    elif r["s"][0] <= 13:
        s.append("예전에 더 싸게 팔린 적이 있어요.")
    if r.get("won_per_hour") and r.get("hours", 0) >= 1:
        s.append(f"보통 {round(r['hours'])}시간 정도 플레이해서, 한 시간에 {r['won_per_hour']:,}원꼴이에요.")
    ko = {"voice": "한국어 음성까지 지원하고", "text": "한국어 자막을 지원하고", "none": "한국어는 지원하지 않고"}[r["ko"]]
    deck = {3: "스팀덱에서도 잘 돌아가요.", 2: "스팀덱에서도 플레이할 수 있어요.", 1: "스팀덱은 지원하지 않아요."}.get(r.get("deck"))
    s.append(f"{ko}, {deck}" if deck else ko.replace("하고", "해요.").replace("않고", "않아요."))
    s.append(f"판정은? 바로, {PS.reasons(r)[2]}!")
    return p1, p2, " ".join(s)


def week_label(d):
    return f"{d.month}월 {(d.day - 1) // 7 + 1}주차"


def mmss(t):
    t = int(t); return f"{t // 60:02d}:{t % 60:02d}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--n", type=int, default=0)
    ap.add_argument("--kind", default="weekly", choices=list(KINDS))
    a = ap.parse_args()
    K = KINDS[a.kind]
    want = a.n or (15 if a.kind == "winter" else 10)
    os.makedirs(OUTDIR, exist_ok=True)
    today = dt.datetime.now(KST).date(); ds = today.isoformat(); week = week_label(today)
    skip = recent_apps(today) if a.kind == "weekly" else set()
    top = pick(want, skip)
    if len(top) < want and skip:  # not enough fresh games this week: allow repeats again
        top = pick(want)
    if len(top) < 5:
        print("not enough games", len(top)); sys.exit(1)
    n = len(top)
    label = K["short"].format(n=n)
    if a.kind == "winter":
        week = f"{today.year}"
    tmp = tempfile.mkdtemp()
    segs, chapters, t_acc = [], [], 0.0

    # intro
    parts, cues, end, _ = speak(split_sentences(K["intro"].format(n=n, nw=NUM_WORD.get(n, n)) + "팬트리 스코어는 가격 타이밍, 유저 평가, 가성비, 한국 유저 친화, 지금 인기! 다섯 가지를 20점씩, 100점 만점으로 매긴 점수예요!"), 0.6)
    dur = end + 1.0
    intro_bg(top, week, K).save(os.path.join(tmp, "intro.png"))
    write_audio(parts, [(A.sfx_pop(), 0.05, 0.5)], dur, os.path.join(tmp, "intro.wav"))
    encode(os.path.join(tmp, "intro.png"), dur, os.path.join(tmp, "intro.wav"), os.path.join(tmp, "s00.mp4"),
           caps=make_caps(cues, tmp, "intro", "intro"))
    segs.append("s00.mp4"); chapters.append((0, "인트로 · 팬트리 스코어란?")); t_acc += dur

    for i, r in enumerate(reversed(top)):
        rank = n - i
        p1, p2, p3 = game_lines(r, rank)
        sents = split_sentences(p1) + [p2] + split_sentences(p3)
        parts, cues, end, starts = speak(sents, 0.8, gap=0.18)
        t2 = starts[len(split_sentences(p1))]  # when the score is announced
        dur = end + 1.0
        trailer = os.path.join(tmp, f"tr{rank}.mp4")
        has_tr = trailer_clip(r["app"], dur, trailer)
        bg = os.path.join(tmp, f"bg{rank}.png"); game_bg(r, rank, week, has_tr, label).save(bg)
        sp = os.path.join(tmp, f"rk{rank}.png"); rank_splash(rank).save(sp)
        tp = os.path.join(tmp, f"toast{rank}.png")
        t = PB.achievement(r["grade"], r["total"]); t = t.resize((int(t.width * 0.85), int(t.height * 0.85)), Image.LANCZOS); t.save(tp)
        tx = TR[0] + (TR[2] - t.width) // 2; ty = TR[1] + 20
        aw = os.path.join(tmp, f"a{rank}.wav")
        write_audio(parts,
                    [(A.sfx_whoosh(0.4), 0.0, 0.4), (A.sfx_ding(), t2, 0.45), (A.sfx_coin(), t2 + 0.12, 0.3)], dur, aw)
        out = f"s{i + 1:02d}.mp4"
        encode(bg, dur, aw, os.path.join(tmp, out), trailer=trailer if has_tr else None,
               overlays=[(sp, 0, 0, None, 1.1), (tp, tx, ty, t2, None)], caps=make_caps(cues, tmp, f"g{rank}", "game"))
        segs.append(out); chapters.append((t_acc, f"{rank}위 {r['name']} ({r['total']}점 {r['grade']})")); t_acc += dur
        print(f"rank {rank} done: {r['name']} {r['total']} {dur:.1f}s", flush=True)

    # outro
    parts, cues, end, _ = speak(split_sentences(f"오늘의 1위는 바로 {tts.short_name(top[0]['name'])}였어요! 마음에 드는 게임 있었나요? "
                                                + K["outro_mid"] + "점수 매겨줬으면 하는 게임이 있으면 댓글로 알려주세요! 구독해 두면 좋은 세일을 놓치지 않아요. 다음 주에 또 만나요!"), 0.5)
    dur = end + 2.0
    outro_bg(top, week, K).save(os.path.join(tmp, "outro.png"))
    write_audio(parts, [(A.sfx_ding(), 0.1, 0.4)], dur, os.path.join(tmp, "outro.wav"))
    encode(os.path.join(tmp, "outro.png"), dur, os.path.join(tmp, "outro.wav"), os.path.join(tmp, "s99.mp4"),
           caps=make_caps(cues, tmp, "outro", "outro"))
    segs.append("s99.mp4"); chapters.append((t_acc, K["recap"].format(n=n))); t_acc += dur

    # join + background music
    with open(os.path.join(tmp, "list.txt"), "w") as fh:
        fh.writelines(f"file '{s}'\n" for s in segs)
    joined = os.path.join(tmp, "joined.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", os.path.join(tmp, "list.txt"),
                    "-c", "copy", joined], check=True, cwd=tmp)
    seed = int(ds.replace("-", ""))
    progs = [["C", "Am", "F", "G"], ["Am", "F", "C", "G"], ["F", "G", "Em", "Am"], ["C", "G", "Am", "F"], ["Dm", "G", "C", "Am"]]
    bounds = [c[0] for c in chapters] + [t_acc]
    parts = []
    for k in range(len(bounds) - 1):
        ln = bounds[k + 1] - bounds[k]
        bpm = 122 if k == 0 or k == len(bounds) - 2 else 104 + (k * 7 + seed) % 14
        parts.append(A.music(ln, progs[(k + seed) % len(progs)], bpm=bpm, seed=(seed + k) % 97))
    mus = np.concatenate(parts + [np.zeros(A.SR)])
    mw = os.path.join(tmp, "music.wav"); A.finish(mus, mw)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", joined, "-i", mw, "-filter_complex",
                    "[0:a]asplit=2[v][sc];[1:a]volume=0.30,lowpass=f=6000[m];"
                    "[m][sc]sidechaincompress=threshold=0.02:ratio=8:attack=20:release=400[md];"
                    "[v][md]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-15:TP=-1.5:LRA=11[a]",
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", a.out], check=True)

    # texts + thumbnail
    thumb = os.path.join(OUTDIR, f"{ds}_thumb.jpg"); long_thumb(top, thumb, K)
    t1 = top[0]
    fmt = dict(n=n, top=f"{t1['name']} {t1['off']}% 외", week=week, year=today.year)
    title = K["title"].format(**fmt)
    if len(title) > 100:
        title = K["title2"].format(**fmt)
    lines = [K["lead"].format(n=n),
             "가격 타이밍 · 유저 평가 · 가성비 · 한국 유저 친화 · 지금 인기, 5가지를 20점씩 100점 만점으로 매겼어요.", ""]
    lines += [f"{mmss(t)} {c}" for t, c in chapters]
    lines += ["", "📋 " + K["short"].format(n=n)]
    lines += [f"{i + 1}위 {r['name']} — {won(r['price'])} (-{r['off']}%) · {r['total']}점 {r['grade']}" for i, r in enumerate(top)]
    lines += ["", "월·수·금·일 밤 9시 오늘의 특가 쇼츠, 매주 일요일 주간 총정리를 올려요. 구독해 두면 좋은 세일을 놓치지 않아요 🔔",
              "💬 팬트리 스코어로 점수 매겨줬으면 하는 게임을 댓글로 알려주세요! 다음 영상 만들 때 참고할게요.", "",
              f"가격은 {today.month}월 {today.day}일 스팀 한국 스토어 기준이며 바뀔 수 있어요.",
              "플레이 시간·동시 접속자는 SteamSpy, 스팀덱 호환은 스팀 공개 정보 기준이에요.", "",
              K["tags"]]
    caption = "\n".join(lines)
    info = {"date": ds, "kind": a.kind, "week": week, "title": title, "duration": round(t_acc, 1), "thumb": f"longform/{ds}_thumb.jpg",
            "top": [{k: r[k] for k in ("app", "name", "price", "off", "total", "grade", "s")} for r in top]}
    for p in (os.path.join(OUTDIR, f"{ds}.json"), os.path.join(OUTDIR, "latest.json")):
        json.dump(info, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(os.path.join(OUTDIR, "latest_title.txt"), "w", encoding="utf-8").write(title + "\n")
    open(os.path.join(OUTDIR, "latest_caption.txt"), "w", encoding="utf-8").write(caption + "\n")
    shutil.rmtree(tmp, ignore_errors=True)
    olds = sorted(x for x in os.listdir(OUTDIR) if x.endswith("_thumb.jpg"))
    for o in olds[:-12]:
        for ext in ("_thumb.jpg", ".json"):
            pth = os.path.join(OUTDIR, o.replace("_thumb.jpg", ext))
            if os.path.exists(pth):
                os.remove(pth)
    print(title); print(caption); print("duration", round(t_acc, 1))


if __name__ == "__main__":
    main()
