#!/usr/bin/env python3
"""Who is live right now, from Kick's own API, in one small file: live.json. The TV and the remotes read it only when the Worker doesn't answer.
    python live.py <streamers.json> <output folder>      needs the secrets KICK_CLIENT_ID and KICK_CLIENT_SECRET; without them it does nothing"""
import json, os, sys, time, urllib.parse, urllib.request
ID, SECRET = (os.environ.get(k, "").strip() for k in ("KICK_CLIENT_ID", "KICK_CLIENT_SECRET"))
API, LOGIN = os.environ.get("KICK_API", "https://api.kick.com/public/v1/channels?"), os.environ.get("KICK_LOGIN", "https://id.kick.com/oauth/token")


def ask(url, data=None, head=None):
    for n in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data, {"User-Agent": "stream-remote-robot", "Accept": "application/json", **(head or {})}), timeout=30) as r: return json.load(r)
        except Exception as e:
            print("Try", n + 1, "didn't work:", type(e).__name__, getattr(e, "code", "")); time.sleep(2 * (n + 1))
    sys.exit("Kick can't be reached. The last list stays.")


def main(names, out):
    if not ID or not SECRET: return print("KICK_CLIENT_ID and KICK_CLIENT_SECRET aren't set, so there is no backup list. See the README.")
    with open(names, encoding="utf-8") as f: names = json.load(f)["names"]
    token = ask(LOGIN, urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": ID, "client_secret": SECRET}).encode())["access_token"]; live = {}
    for i in range(0, len(names), 50):
        for c in ask(API + "&".join("slug=" + n for n in names[i:i + 50]), head={"Authorization": "Bearer " + token}).get("data") or []:
            s = c.get("stream") or {}
            if not s.get("is_live"): continue
            x = {"live": True, "viewers": s.get("viewer_count") or 0, "title": c.get("stream_title") or "", "category": (c.get("category") or {}).get("name") or ""}      # the TV reads them in this order
            if s.get("thumbnail"): x["thumb"] = s["thumbnail"]
            if s.get("start_time"): x["started"] = s["start_time"]
            live[c["slug"].lower()] = x
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "live.json"), "w", encoding="utf-8") as o: json.dump({"at": int(time.time() * 1000), "channels": live}, o, separators=(",", ":"))
    print(len(live), "of", len(names), "are live")


main(*sys.argv[1:3])
