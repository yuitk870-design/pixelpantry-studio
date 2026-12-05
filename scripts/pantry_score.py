"""팬트리 스코어 (Pantry Score): 5 criteria x 20 points = 100.

1 가격 타이밍  - current price vs all-time low
2 유저 평가    - Steam review % and review count
3 가성비       - won per hour of median playtime (SteamSpy)
4 한국 유저 친화 - Korean voice/subtitles + Steam Deck status
5 지금 인기    - concurrent players (SteamSpy)
"""
import json, re, time, sys
import requests

UA = {"User-Agent": "Mozilla/5.0 (PixelPantry score bot)"}


def fetch_extra(app):
    out = {}
    try:
        r = requests.get("https://store.steampowered.com/api/appdetails",
                         params={"appids": app, "cc": "kr", "l": "korean"}, headers=UA, timeout=20)
        d = r.json()[str(app)]["data"]
        langs = d.get("supported_languages", "") or ""
        m = re.search(r"한국어(<strong>\*</strong>)?", langs)
        out["ko"] = "voice" if (m and m.group(1)) else ("text" if m else "none")
        out["vr_only"] = any(c.get("id") == 54 for c in d.get("categories") or [])  # 'VR 전용' 
    except Exception as e:
        out["ko"] = None
    try:
        r = requests.get("https://steamspy.com/api.php", params={"request": "appdetails", "appid": app},
                         headers=UA, timeout=20)
        s = r.json()
        out["median_min"] = int(s.get("median_forever") or 0)
        out["ccu"] = int(s.get("ccu") or 0)
    except Exception:
        out["median_min"], out["ccu"] = 0, None
    try:
        r = requests.get("https://store.steampowered.com/saleaction/ajaxgetdeckappcompatibilityreport",
                         params={"nAppID": app}, headers=UA, timeout=20)
        out["deck"] = r.json()["results"].get("resolved_category", 0)
    except Exception:
        out["deck"] = None
    return out


def tier(v, steps, default):
    for limit, pts in steps:
        if v >= limit:
            return pts
    return default


def score(g, x):
    price, low, off = g["price"], g.get("low_krw") or g["price"], g.get("off", 0)
    # 1 timing
    ratio = price / low if low else 9
    s1a = 20 if ratio <= 1.0001 else 15 if ratio <= 1.10 else 10 if ratio <= 1.30 else 5 if ratio <= 1.60 else 2
    s1b = 18 if off >= 90 else 16 if off >= 80 else 13 if off >= 70 else 10 if off >= 50 else 6 if off >= 30 else 3
    s1 = max(s1a, s1b)
    if off == 0:
        s1 = min(s1, 5)
    # 2 rating
    s2 = tier(g.get("rating", 0), [(95, 20), (90, 17), (85, 15), (80, 13), (75, 10), (70, 8)], 4)
    rv = g.get("reviews", 0)
    s2 -= 3 if rv < 500 else 1 if rv < 2000 else 0
    s2 = max(s2, 0)
    # 3 value (won per hour of median playtime)
    hrs = x.get("median_min", 0) / 60
    if hrs >= 1:
        wph = price / hrs
        s3 = 20 if wph <= 300 else 17 if wph <= 600 else 15 if wph <= 1000 else 12 if wph <= 2000 else 8 if wph <= 4000 else 5
    else:
        wph, s3 = None, 10  # no data -> neutral
    # 4 korean friendliness
    ko = x.get("ko") or ("text" if g.get("korean") else "none")
    s4 = {"voice": 10, "text": 7, "none": 0}[ko]
    s4 += {3: 10, 2: 6, 1: 0}.get(x.get("deck"), 3)
    # 5 popularity now
    ccu = x.get("ccu")
    s5 = 8 if ccu is None else tier(ccu, [(10000, 20), (2000, 17), (500, 14), (100, 11), (20, 8)], 5)
    total = s1 + s2 + s3 + s4 + s5
    grade = "S" if total >= 90 else "A" if total >= 80 else "B" if total >= 70 else "C"
    return {"app": g["app"], "name": g["name"], "price": price, "low": low, "off": off,
            "rating": g.get("rating"), "reviews": rv, "hours": round(hrs, 1), "won_per_hour": round(wph) if wph else None,
            "ko": ko, "deck": x.get("deck"), "ccu": ccu,
            "s": [s1, s2, s3, s4, s5], "total": total, "grade": grade}


LABELS = ["가격 타이밍", "유저 평가", "가성비", "한국 유저 친화", "지금 인기"]


def reasons(r):
    """Short Korean notes: weak points (criteria at 13 points or less) and strong points."""
    s = r["s"]
    weak, good = [], []
    ratio = r["price"] / r["low"] if r.get("low") else 1
    if s[0] <= 13:
        weak.append("더 싸게 팔린 적이 있어요" if ratio > 1.05 else "할인 폭이 크지 않아요")
    elif s[0] == 20:
        good.append("역대 최저가")
    if s[1] <= 13:
        weak.append(f"스팀 평가 {r['rating']}%, 호불호가 있어요")
    elif r.get("reviews", 0) < 2000:
        weak.append("리뷰가 적어 평가가 아직 불확실해요")
    elif s[1] >= 17:
        good.append(f"평가 {r['rating']}%")
    if s[2] <= 12 and r.get("won_per_hour"):
        weak.append(f"플레이 시간이 짧은 편 (시간당 {r['won_per_hour']:,}원)")
    elif s[2] >= 17 and r.get("won_per_hour"):
        good.append(f"시간당 {r['won_per_hour']:,}원")
    if r["ko"] == "none":
        weak.append("한국어 미지원")
    if r.get("deck") == 1:
        weak.append("스팀덱 미지원")
    if r["ko"] == "voice":
        good.append("한국어 음성")
    if s[4] <= 11:
        weak.append(f"지금 하는 사람이 적어요 (동접 {r['ccu']:,}명)")
    elif s[4] == 20:
        good.append("지금 인기 많음")
    if s[0] <= 13:
        verdict = "다음 세일 기다려요"
    elif r["total"] < 70:
        verdict = "취향에 맞을 때만"
    elif r["total"] >= 80 and s[0] >= 18:
        verdict = "지금 사세요"
    else:
        verdict = "사도 괜찮아요"
    return weak, good, verdict
