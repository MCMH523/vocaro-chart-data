#!/usr/bin/env python3
"""Record the view counts of every public video of one YouTube channel into <channel>/chart.json.

Used by the "듀오링노 차트" page. Runs in GitHub Actions with the YT_API_KEY secret; standard library only.
chart.json is both the page's data and its own history:
  t        time of the newest reading (ms)
  channel  {id, handle, title, subs, videoCount}
  times    reading times in ms, oldest first
  videos   [{id, title, pub, sec, v}], v = view count at each of `times` (null when there was none)
Every reading of the last 50 hours is kept, then one a day (the one nearest 12:00 Korea time) for 62 days.
One reading per clock hour: a run is skipped when this hour already has one, unless FORCE=1.
Cost: about 5 quota units per reading.
"""
import json, os, re, sys, time, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHANNEL, HANDLE, FOLDER = "UCYkuW0ZhvRvvLOmo8J3uTPQ", "@owleduent", "owleduent"
H, DAY = 3600000, 86400000
RECENT, KEEP = 50 * H, 62 * DAY
OUT = os.path.join(ROOT, FOLDER, "chart.json")

KEY = os.environ.get("YT_API_KEY", "").strip()
if not KEY:
    sys.exit("YT_API_KEY secret is missing")
try:
    old = json.load(open(OUT, encoding="utf-8"))
except FileNotFoundError:
    old = {"times": [], "videos": []}
now = int(time.time() * 1000)
if old["times"] and now // H == old["times"][-1] // H and os.environ.get("FORCE") != "1":
    print("this hour already has a reading, skipped")
    sys.exit(0)


def api(path, **q):
    url = "https://www.googleapis.com/youtube/v3/%s?%s" % (path, urllib.parse.urlencode(dict(q, key=KEY)))
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return json.load(r)
        except Exception as e:
            err = str(e)
            time.sleep(3 * (attempt + 1))
    sys.exit("YouTube API %s failed: %s" % (path, err))


def seconds(iso):
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    d, h, mi, s = (int(x or 0) for x in m.groups()) if m else (0, 0, 0, 0)
    return d * 86400 + h * 3600 + mi * 60 + s


ch = api("channels", part="snippet,statistics,contentDetails", id=CHANNEL)["items"][0]
ids, page = [], ""
while True:
    q = {"part": "contentDetails", "playlistId": ch["contentDetails"]["relatedPlaylists"]["uploads"], "maxResults": 50}
    if page:
        q["pageToken"] = page
    d = api("playlistItems", **q)
    ids += [i["contentDetails"]["videoId"] for i in d["items"]]
    page = d.get("nextPageToken")
    if not page:
        break
ids = list(dict.fromkeys(ids))
items = {}
for i in range(0, len(ids), 50):
    for it in api("videos", part="statistics,snippet,contentDetails", id=",".join(ids[i:i + 50]), maxResults=50)["items"]:
        if "viewCount" in it["statistics"]:
            items[it["id"]] = it
if not items:
    sys.exit("no view counts fetched")

prev = {v["id"]: v for v in old["videos"]}
times = old["times"] + [now]
# Thinning: every recent reading, then the one nearest noon (Korea time = 03:00 UTC) of each day.
best = {}
for i, t in enumerate(times):
    if now - RECENT <= t or now - t > KEEP:
        continue
    day = (t + 9 * H) // DAY
    off = abs((t + 9 * H) % DAY - 12 * H)
    if day not in best or off < best[day][0]:
        best[day] = (off, i)
keep = sorted({i for _, i in best.values()} | {i for i, t in enumerate(times) if now - RECENT <= t})
videos = []
for vid in ids:                                   # newest upload first, as on the channel
    it = items.get(vid)
    if not it:
        continue
    row = (prev[vid]["v"] if vid in prev else [None] * len(old["times"])) + [int(it["statistics"]["viewCount"])]
    videos.append({"id": vid, "title": it["snippet"]["title"], "pub": it["snippet"]["publishedAt"],
                   "sec": seconds(it["contentDetails"].get("duration")), "v": [row[i] for i in keep]})
st = ch["statistics"]
out = {"t": now,
       "channel": {"id": CHANNEL, "handle": HANDLE, "title": ch["snippet"]["title"],
                   "subs": int(st.get("subscriberCount", 0)), "videoCount": int(st.get("videoCount", 0))},
       "times": [times[i] for i in keep], "videos": videos}
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
gone = [v["id"] for v in old["videos"] if v["id"] not in items]
print("recorded %d of %d uploads (channel says %d), %d readings kept, gone: %s"
      % (len(videos), len(ids), out["channel"]["videoCount"], len(keep), gone or "none"))
