#!/usr/bin/env python3
"""YouTube Data API uploader (stdlib only, no new env needed).
  yt.py auth <name>                  one-time sign-in for a channel; token saved to tokens/<name>.json
  yt.py upload <name> <video.mp4> <meta.json>   resumable upload; prints the video id
  yt.py thumb <name> <video_id> <image>         set the thumbnail
  yt.py delete <name> <video_id>                delete a video (confirm with the channel owner first)
  yt.py whoami <name>                           print the channel the token belongs to
  yt.py list <name> [N]                         last N uploads (default 15): privacy + scheduled time
  yt.py schedule <name> <video_id> "2026-11-21 18:00" [--dry-run]
                                                go public at that UK time (video must be Private, never public yet)
  yt.py schedule <name> <video_id> off          cancel a schedule (stays Private)
  yt.py nextslot <name> "Sat 18:00"             next free release slot (UK time; several: "Tue 22:00,Fri 22:00")
meta.json: {"title":..., "description":..., "tags":[...], "categoryId":"20", "privacyStatus":"private",
            "madeForKids":false, "containsSyntheticMedia":true, "defaultLanguage":"en",
            "publishAt":"2026-11-21 18:00"}   (optional: upload Private and go public then, UK time)
           or "slots":"Sat 18:00" to take the next free slot automatically (reserved in slots_<name>.json)
client secret: client_secret.json next to this file (Desktop OAuth client of the owner's own Google Cloud project)."""
import http.server, json, os, secrets, sys, threading, time, urllib.parse, urllib.request, webbrowser, hashlib, base64
D = os.path.dirname(os.path.abspath(__file__)); TOK = f"{D}/tokens"
SCOPES = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube https://www.googleapis.com/auth/youtube.force-ssl https://www.googleapis.com/auth/yt-analytics.readonly"  # analytics scope added 2026-11-30 (Reporting API: impressions/CTR)

def client():
    c = json.load(open(f"{D}/client_secret.json")); return c.get("installed") or c["web"]

def post(url, data, headers=None):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), headers=headers or {})
    return json.load(urllib.request.urlopen(req))

def auth(name):
    c = client(); state = secrets.token_urlsafe(16)
    ver = secrets.token_urlsafe(48); chal = base64.urlsafe_b64encode(hashlib.sha256(ver.encode()).digest()).rstrip(b"=").decode()
    got = {}
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(s):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(s.path).query)); got.update(q)
            s.send_response(200); s.send_header("Content-Type", "text/html"); s.end_headers()
            s.wfile.write(b"<h2>Signed in. You can close this tab.</h2>")
        def log_message(s, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H); redirect = f"http://127.0.0.1:{srv.server_port}"
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(dict(
        client_id=c["client_id"], redirect_uri=redirect, response_type="code", scope=SCOPES, state=state,
        access_type="offline", prompt="consent select_account", code_challenge=chal, code_challenge_method="S256"))
    print("Open this URL and pick the channel:\n" + url, flush=True); webbrowser.open(url)
    while "code" not in got and "error" not in got: srv.handle_request()
    if got.get("state") != state or "code" not in got: sys.exit(f"auth failed: {got}")
    t = post("https://oauth2.googleapis.com/token", dict(code=got["code"], client_id=c["client_id"],
             client_secret=c["client_secret"], redirect_uri=redirect, grant_type="authorization_code", code_verifier=ver))
    os.makedirs(TOK, exist_ok=True); p = f"{TOK}/{name}.json"
    json.dump(t, open(p, "w")); os.chmod(p, 0o600); print("saved", p); whoami(name)

def token(name):
    p = f"{TOK}/{name}.json"; t = json.load(open(p))
    if t.get("_exp", 0) < time.time() + 60:
        c = client(); n = post("https://oauth2.googleapis.com/token", dict(refresh_token=t["refresh_token"],
             client_id=c["client_id"], client_secret=c["client_secret"], grant_type="refresh_token"))
        t["access_token"] = n["access_token"]; t["_exp"] = time.time() + n["expires_in"]
        json.dump(t, open(p, "w")); os.chmod(p, 0o600)
    return t["access_token"]

def api(name, method, url, body=None, headers=None):
    h = {"Authorization": "Bearer " + token(name)}; h.update(headers or {})
    if isinstance(body, (dict, list)): body = json.dumps(body).encode(); h["Content-Type"] = "application/json"
    r = urllib.request.urlopen(urllib.request.Request(url, data=body, headers=h, method=method))
    return r

def whoami(name):
    r = json.load(api(name, "GET", "https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true"))
    for i in r.get("items", []): print("channel:", i["snippet"]["title"], i["id"])

# Per-channel description footer + playlists, from channels.json next to this file (kept private; optional):
#   {"<token name>": [{"if_title_contains": "price spike", "footer": "...", "playlists": ["PL..."]}, {"footer": ...}]}
# The first rule whose phrase is in the title (or that has no phrase) wins. Skipped if the description already has it.
SUB = "sub_confirmation=1"
def growth(name, title):
    """-> (footer text, playlist ids) for this channel and title"""
    try: rules = json.load(open(f"{D}/channels.json")).get(name, [])
    except OSError: rules = []
    for r in rules:
        if r.get("if_title_contains", "").lower() in title.lower():
            return r.get("footer", ""), r.get("playlists", [])
    return "", []

def add_to_playlists(name, vid, ids):
    for i in ids:
        for attempt in range(3):
            try:
                api(name, "POST", "https://www.googleapis.com/youtube/v3/playlistItems?part=snippet",
                    {"snippet": {"playlistId": i, "resourceId": {"kind": "youtube#video", "videoId": vid}}}); print("added to playlist", i); break
            except urllib.error.HTTPError as e:
                print("playlist add failed", e.code, "retrying" if attempt < 2 else "giving up"); time.sleep(5)

def upload(name, path, meta):
    m = json.load(open(meta))
    foot, pls = growth(name, m.get("title", ""))
    if foot and SUB not in m.get("description", ""):
        m["description"] = m.get("description", "").rstrip() + foot
    vid = _upload(name, path, m)
    if vid and not m.get("noPlaylist"): add_to_playlists(name, vid, pls)
    return vid

def _upload(name, path, m):
    size = os.path.getsize(path)
    body = {"snippet": {k: m[k] for k in ("title", "description", "tags", "categoryId", "defaultLanguage") if k in m},
            "status": {"privacyStatus": m.get("privacyStatus", "private"), "selfDeclaredMadeForKids": m.get("madeForKids", False),
                       "containsSyntheticMedia": m.get("containsSyntheticMedia", True)}}
    if m.get("slots") and not m.get("publishAt"):
        m["publishAt"] = nextslot(name, m["slots"], reserve=m.get("title", path))
        print("release slot:", m["publishAt"], "UK time", flush=True)
    if m.get("publishAt"):
        body["status"].update(privacyStatus="private", publishAt=utc(m["publishAt"]))
    r = api(name, "POST", "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
            body, {"X-Upload-Content-Type": "video/*", "X-Upload-Content-Length": str(size)})
    loc = r.headers["Location"]; sent = 0; CH = 64 * 1024 * 1024
    with open(path, "rb") as f:
        while True:
            f.seek(sent); chunk = f.read(CH); end = sent + len(chunk) - 1
            req = urllib.request.Request(loc, data=chunk, method="PUT", headers={"Authorization": "Bearer " + token(name),
                  "Content-Range": f"bytes {sent}-{end}/{size}"})
            try:
                res = urllib.request.urlopen(req, timeout=600); v = json.load(res)
                print(f"\nuploaded: https://youtu.be/{v['id']}  status={v['status'].get('uploadStatus')} privacy={v['status'].get('privacyStatus')}")
                return v["id"]
            except urllib.error.HTTPError as e:
                if e.code != 308: raise SystemExit(f"upload error {e.code}: {e.read().decode()[:500]}")
                rng = e.headers.get("Range"); sent = int(rng.split("-")[1]) + 1 if rng else 0
                print(f"\r{sent*100//size}% ({sent>>20} of {size>>20} MB)", end="", flush=True)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                print(f"\nnetwork {e}; resuming in 10 s", flush=True); time.sleep(10)
                q = urllib.request.Request(loc, method="PUT", data=b"", headers={"Authorization": "Bearer " + token(name), "Content-Range": f"bytes */{size}"})
                try: urllib.request.urlopen(q)
                except urllib.error.HTTPError as e2:
                    rng = e2.headers.get("Range"); sent = int(rng.split("-")[1]) + 1 if rng else 0

def utc(when):
    """'2026-11-21 18:00' in UK local time (or any ISO time with offset) -> RFC 3339 UTC; must be in the future"""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    t = datetime.fromisoformat(when.replace("Z", "+00:00"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=ZoneInfo("Europe/London"))
    t = t.astimezone(timezone.utc)
    if t.timestamp() < time.time() + 120:
        sys.exit(f"{when} is in the past (or under 2 minutes away)")
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")

def uk(ts):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(ZoneInfo("Europe/London")).strftime("%a %d %b %H:%M")

def get_videos(name, ids):
    r = json.load(api(name, "GET", "https://www.googleapis.com/youtube/v3/videos?part=snippet,status&id=" + ",".join(ids)))
    return r.get("items", [])

def list_videos(name, n=15):
    ch = json.load(api(name, "GET", "https://www.googleapis.com/youtube/v3/channels?part=contentDetails,snippet&mine=true"))["items"][0]
    up = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    pl = json.load(api(name, "GET", f"https://www.googleapis.com/youtube/v3/playlistItems?part=contentDetails&maxResults={min(int(n), 50)}&playlistId={up}"))
    ids = [i["contentDetails"]["videoId"] for i in pl.get("items", [])]
    print(f"{ch['snippet']['title']}: {len(ids)} latest uploads")
    for v in get_videos(name, ids) if ids else []:
        st = v["status"]; when = f"  goes public {uk(st['publishAt'])}" if st.get("publishAt") else ""
        print(f"  {v['id']}  {st['privacyStatus']:<8} {v['snippet']['title'][:60]}{when}")

def schedule(name, vid, when, dry=False):
    v = get_videos(name, [vid])
    if not v: sys.exit(f"no video {vid} on this channel")
    v = v[0]; st = v["status"]
    if st["privacyStatus"] != "private":
        sys.exit(f"{vid} is {st['privacyStatus']}: YouTube only schedules Private videos that have never been public")
    keep = {k: st[k] for k in ("privacyStatus", "embeddable", "license", "publicStatsViewable",
                               "selfDeclaredMadeForKids", "containsSyntheticMedia") if k in st}  # an update resets fields left out
    if when == "off":
        keep["publishAt"] = None; msg = "schedule cleared (stays Private)"
    else:
        keep["publishAt"] = utc(when); msg = f"goes public {uk(keep['publishAt'])} UK time"
    print(f"{vid}  {v['snippet']['title'][:60]}\n  {msg}")
    if dry:
        print("  dry run, nothing changed:", json.dumps(keep)); return
    r = json.load(api(name, "PUT", "https://www.googleapis.com/youtube/v3/videos?part=status", {"id": vid, "status": keep}))
    print("  done; YouTube now says:", r["status"]["privacyStatus"], r["status"].get("publishAt", "(no schedule)"))

def nextslot(name, slots, reserve=None):
    """Earliest future slot (e.g. "Tue 22:00,Fri 22:00", UK time) on a day with no other video going public
    (scheduled, already public, or reserved by an upload in progress). reserve=label books it in slots_<name>.json."""
    import fcntl
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    LON = ZoneInfo("Europe/London"); days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    want = []
    for part in slots.split(","):
        d, hm = part.split(); hh, mm = map(int, hm.split(":")); want.append((days.index(d.strip().lower()[:3]), hh, mm))
    lockf = open(f"{D}/slots_{name}.lock", "w"); fcntl.flock(lockf, fcntl.LOCK_EX)
    rp = f"{D}/slots_{name}.json"
    res = json.load(open(rp)) if os.path.exists(rp) else {}
    now = datetime.now(LON)
    res = {k: v for k, v in res.items() if datetime.fromisoformat(k) > now - timedelta(days=1)}  # forget past slots
    taken = {datetime.fromisoformat(k).date() for k in res}
    ch = json.load(api(name, "GET", "https://www.googleapis.com/youtube/v3/channels?part=contentDetails&mine=true"))["items"][0]
    up = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    pl = json.load(api(name, "GET", f"https://www.googleapis.com/youtube/v3/playlistItems?part=contentDetails&maxResults=50&playlistId={up}"))
    ids = [i["contentDetails"]["videoId"] for i in pl.get("items", [])]
    for v in get_videos(name, ids) if ids else []:
        t = v["status"].get("publishAt") or (v["snippet"]["publishedAt"] if v["status"]["privacyStatus"] == "public" else None)
        if t:
            taken.add(datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(LON).date())
    day = now.date()
    for _ in range(400):
        for wd, hh, mm in sorted(want, key=lambda w: (w[1], w[2])):
            if day.weekday() != wd:
                continue
            t = datetime(day.year, day.month, day.day, hh, mm, tzinfo=LON)
            if t > now + timedelta(hours=1) and day not in taken:
                if reserve:
                    res[t.isoformat()] = reserve; json.dump(res, open(rp, "w"), indent=1)
                return t.strftime("%Y-%m-%d %H:%M")
        day += timedelta(days=1)
    sys.exit("no free slot found")

def thumb(name, vid, img):
    ct = "image/png" if img.endswith(".png") else "image/jpeg"
    r = api(name, "POST", f"https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId={vid}", open(img, "rb").read(), {"Content-Type": ct})
    print("thumbnail set", r.status)

if __name__ == "__main__":
    a = sys.argv[1:]
    {"auth": lambda: auth(a[1]), "whoami": lambda: whoami(a[1]), "upload": lambda: upload(a[1], a[2], a[3]),
     "list": lambda: list_videos(a[1], *a[2:3]),
     "nextslot": lambda: print(nextslot(a[1], a[2])),
     "schedule": lambda: schedule(a[1], a[2], a[3], "--dry-run" in a),
     "thumb": lambda: thumb(a[1], a[2], a[3]),
     "delete": lambda: print(api(a[1], "DELETE", f"https://www.googleapis.com/youtube/v3/videos?id={a[2]}").status)}[a[0]]()
