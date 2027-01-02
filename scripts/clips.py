"""Opening clip for the Shorts: the liveliest gameplay moment of a game's official Steam trailer, cropped to a full-screen
vertical picture (no audio). A still picture makes people swipe away, so every short starts on moving gameplay."""
import os, subprocess, tempfile
import numpy as np
import requests
from PIL import Image

UA = {"User-Agent": "Mozilla/5.0 (PixelPantry shorts)"}
LW, LH, LFPS = 160, 90, 15  # small grey copy used to judge the motion


def _segments(app):
    """(init bytes, base url, [segment names]) of the trailer's best h264 stream, or None."""
    r = requests.get("https://store.steampowered.com/api/appdetails", params={"appids": app, "filters": "movies"}, headers=UA, timeout=30)
    movies = (r.json()[str(app)].get("data") or {}).get("movies") or []
    game = [m for m in movies if "gameplay" in (m.get("name") or "").lower()]
    for mv in game + [m for m in movies if m.get("highlight")] + movies:
        if not mv.get("hls_h264"):
            continue
        base = mv["hls_h264"].split("?")[0].rsplit("/", 1)[0] + "/"
        master = requests.get(mv["hls_h264"], headers=UA, timeout=30).text.splitlines()
        best = None
        for i, l in enumerate(master):
            if l.startswith("#EXT-X-STREAM-INF") and "RESOLUTION=" in l and i + 1 < len(master):
                h = int(l.split("RESOLUTION=")[1].split(",")[0].split("x")[1])
                if h <= 1080 and (best is None or h > best[0]):
                    best = (h, master[i + 1])
        if not best:
            continue
        pl = requests.get(base + best[1], headers=UA, timeout=30).text.splitlines()
        init = [l.split('"')[1] for l in pl if "EXT-X-MAP" in l]
        segs = [l for l in pl if l and not l.startswith("#")]
        if init and segs:
            return requests.get(base + init[0], headers=UA, timeout=30).content, base, segs
    return None


def _small(src):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", src, "-an", "-vf", f"fps={LFPS},scale={LW}:{LH}", "-f", "rawvideo",
                          "-pix_fmt", "gray", "-"], capture_output=True).stdout
    return np.frombuffer(raw[:len(raw) // (LW * LH) * LW * LH], np.uint8).reshape(-1, LH, LW).astype(float)


def action_clip(app, seconds=2.0, fps=30, tries=8, wide=False):
    """(frames, score): list of 9:16 (or 1080x608 if wide) RGB images starting on strong movement, or (None, 0)."""
    try:
        found = _segments(app)
        if not found:
            return None, 0
        init, base, segs = found
        tmp = tempfile.mkdtemp(); best = None
        idx = sorted(set(int(round(x)) for x in np.linspace(len(segs) * 0.15, len(segs) * 0.85, tries)) & set(range(len(segs))))
        for k in idx:
            src = os.path.join(tmp, f"{k}.mp4")
            data = b"".join(requests.get(base + s, headers=UA, timeout=60).content for s in segs[k:k + (2 if seconds <= 2.5 else 4)])
            with open(src, "wb") as fh:
                fh.write(init + data)
            a = _small(src); need = int(seconds * LFPS)
            if len(a) < need + 2:
                continue
            d = np.abs(np.diff(a, axis=0)); m = d.mean((1, 2)); lum = a.mean((1, 2)); con = a.std((1, 2))
            for s in range(0, len(m) - need + 1, 2):
                w = m[s:s + need]
                if lum[s:s + need].min() < 28 or con[s:s + need].min() < 18 or lum[s] > 225:  # fades, title cards, white flashes
                    continue
                cuts = int((w > 45).sum())
                # steady, readable movement beats a blur: cap the motion, and ask for a clear first picture
                g = np.abs(np.diff(a[s], axis=1)).mean()
                sc = min(20.0, float(np.median(w))) + 0.5 * min(20.0, float(np.median(w[:6]))) - 3.0 * max(0, cuts - 1) + min(10.0, g)
                if not 45 <= lum[s] <= 185 or con[s] < 32:
                    sc -= 8
                part = a[s:s + need]
                still = (part.std(0) < 12) & (part.mean(0) > 140)  # captions burnt into the trailer stay bright and still
                if 0.005 < still.mean() < 0.25:
                    sc -= 12
                if best is None or sc > best[0]:
                    best = (sc, src, s / LFPS, d[s:s + need].mean(0), a[s:s + need].max(0))
        if best is None or best[0] < 8:
            return None, 0
        sc, src, ss, move, peak = best
        rows = np.where(peak.max(1) > 24)[0]; y0, y1 = (rows[0], rows[-1] + 1) if len(rows) else (0, LH)  # drop letterbox bars
        if y1 - y0 < LH * 0.6:
            return None, 0
        win = int(round((y1 - y0) * 9 / 16))
        col = np.convolve(move[y0:y1].sum(0), np.ones(win), "valid")
        x = np.arange(len(col)); mid = (LW - win) / 2
        x0 = int(np.argmax(col * (1 - 0.35 * np.abs(x - mid) / max(1, mid))))  # follow the action, but prefer the middle
        size = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", src],
                              capture_output=True, text=True).stdout.strip().split(",")
        fw, fh_ = int(size[0]), int(size[1])
        ch = int((y1 - y0) * fh_ / LH) // 2 * 2; cw = int(ch * 9 / 16) // 2 * 2
        cx = min(fw - cw, int(x0 * fw / LW)); cy = int(y0 * fh_ / LH)
        ow, oh = (1080, 608) if wide else (720, 1280)
        vf = f"fps={fps},scale={ow}:{oh}" if wide else f"fps={fps},crop={cw}:{ch}:{cx}:{cy},scale={ow}:{oh}:flags=lanczos"
        if fh_ < 700:
            sc *= 0.6  # old low-resolution trailers look poor full screen
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{ss:.3f}", "-i", src, "-t", str(seconds), "-an", "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True, check=True).stdout
        n = ow * oh * 3
        frames = [Image.frombytes("RGB", (ow, oh), raw[i:i + n]) for i in range(0, len(raw) - n + 1, n)]
        return (frames, sc) if len(frames) >= fps else (None, 0)
    except Exception as e:
        print("action clip failed", app, e)
        return None, 0


def best_clip(apps, seconds=2.0, fps=30):
    """The liveliest opening among several games."""
    best = (None, 0)
    for a in apps:
        c = action_clip(a, seconds, fps, tries=5 if len(apps) > 1 else 8)
        if c[0] and c[1] > best[1]:
            best = c
    return best[0]
