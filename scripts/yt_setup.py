"""One-time / repeatable channel setup: create the series playlists and file existing uploads into them.
Writes docs/playlists.json ({key: playlist_id}) which the upload workflows read."""
import json, os, re, sys
import requests

sys.path.insert(0, os.path.dirname(__file__))
from yt_upload import access_token, API

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "playlists.json")
PLAYLISTS = {
    "daily": ("매일 밤 9시 스팀 특가 | 오늘의 특가", "매일 밤 9시, 스팀에서 지금 사기 좋은 할인 게임을 하나씩 소개해요. 팬트리 스코어로 살지 말지 판정까지!"),
    "weekly": ("이번 주 스팀 할인 TOP 5", "매주 수요일, 이번 주 스팀에서 가장 할인 폭이 큰 게임 TOP 5."),
    "recommend": ("화·목·토 추천 게임 | 숨은 명작·인디·RPG", "매주 화·목·토요일, 주제별로 고른 할인 중인 추천 게임 3개. 스팀 큰 세일 기간엔 매일!"),
    "epic": ("에픽 무료 게임 알림 | 이번 주 공짜 게임", "에픽게임즈 스토어 무료 게임이 바뀔 때마다 바로 알려드려요. 받으면 평생 내 거!"),
    "longform": ("주간 세일 총정리 | 팬트리 스코어 TOP 10", "매주 일요일, 팬트리 스코어(100점 만점)로 고른 이번 주 스팀 세일 TOP 10 총정리."),
    "budget": ("만 원 장바구니 챌린지 | 정해진 돈으로 스팀 게임 사기", "매주 월·수·금, 5천·만·2만 원으로 할인 중인 평가 좋은 스팀 게임을 몇 개나 살 수 있는지 담아봐요."),
}
RULES = [  # (key, title regex) for filing existing uploads
    ("longform", r"스팀 세일 TOP \d+|겨울 세일 꼭 살 게임"),
    ("weekly", r"이번 주 스팀 할인 TOP"),
    ("recommend", r"이번 주 추천 게임|추천 3 —"),
    ("budget", r"스팀 게임 \d+개 산다면"),
    ("epic", r"에픽 무료 게임"),
    ("daily", r"역대 최저가|살까\?|사도 될까"),
]


def main():
    tok = access_token()
    h = {"Authorization": f"Bearer {tok}"}
    info = requests.get("https://oauth2.googleapis.com/tokeninfo", params={"access_token": tok}, timeout=30).json()
    print("scopes:", info.get("scope"))
    r = requests.get(f"{API}/playlists", params={"part": "snippet", "mine": "true", "maxResults": 50}, headers=h, timeout=30)
    if r.status_code != 200:
        sys.exit(f"cannot list playlists {r.status_code}: {r.text[:300]}")
    have = {it["snippet"]["title"]: it["id"] for it in r.json().get("items", [])}
    ids = json.load(open(OUT)) if os.path.exists(OUT) else {}
    by_id = {v: k for k, v in have.items()}
    for key, (title, desc) in PLAYLISTS.items():
        if ids.get(key):
            old = by_id.get(ids[key])
            if old and old != title:  # keep playlist titles in sync (e.g. Saturday -> Tue/Sat)
                body = {"id": ids[key], "snippet": {"title": title, "description": desc, "defaultLanguage": "ko"}}
                r = requests.put(f"{API}/playlists", params={"part": "snippet"}, headers=h, json=body, timeout=30)
                print("renamed", key, r.status_code)
            continue
        if title in have:
            ids[key] = have[title]; continue
        body = {"snippet": {"title": title, "description": desc, "defaultLanguage": "ko"}, "status": {"privacyStatus": "public"}}
        r = requests.post(f"{API}/playlists", params={"part": "snippet,status"}, headers=h, json=body, timeout=30)
        if r.status_code not in (200, 201):
            sys.exit(f"cannot create playlist {r.status_code}: {r.text[:300]}")
        ids[key] = r.json()["id"]; print("created", key, ids[key])
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(ids, open(OUT, "w"), ensure_ascii=False, indent=1)
    # file existing uploads
    ch = requests.get(f"{API}/channels", params={"part": "contentDetails", "mine": "true"}, headers=h, timeout=30).json()
    up = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    vids, page = [], None
    while True:
        p = {"part": "snippet", "playlistId": up, "maxResults": 50}
        if page: p["pageToken"] = page
        j = requests.get(f"{API}/playlistItems", params=p, headers=h, timeout=30).json()
        vids += [(it["snippet"]["resourceId"]["videoId"], it["snippet"]["title"]) for it in j.get("items", [])]
        page = j.get("nextPageToken")
        if not page or len(vids) >= 200: break
    inside = {}
    for key, pid in ids.items():
        j = requests.get(f"{API}/playlistItems", params={"part": "snippet", "playlistId": pid, "maxResults": 50}, headers=h, timeout=30).json()
        inside[key] = {it["snippet"]["resourceId"]["videoId"] for it in j.get("items", [])}
    added = 0
    for vid, title in reversed(vids):  # oldest first so playlists read in order
        if title.startswith("[TEST]"):
            continue
        key = next((k for k, rx in RULES if re.search(rx, title)), None)
        if not key or vid in inside.get(key, set()):
            continue
        r = requests.post(f"{API}/playlistItems", params={"part": "snippet"}, headers=h, timeout=30,
                          json={"snippet": {"playlistId": ids[key], "resourceId": {"kind": "youtube#video", "videoId": vid}}})
        print(("added " if r.status_code in (200, 201) else f"failed {r.status_code} ") + key, title[:60])
        added += r.status_code in (200, 201)
    print("done, added", added)


if __name__ == "__main__":
    main()
