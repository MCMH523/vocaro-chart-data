#!/usr/bin/env python3
"""Record the view counts of every public video of one YouTube channel into <folder>/chart.json.

Used by the "듀오링노 차트" page. Runs in GitHub Actions with the YT_API_KEY secret; standard library only.
Readings arrive a few minutes past the hour; the views at each full hour are interpolated between two
readings and only those are kept, so every chart is cut exactly on the hour. chart.json is the page's data
and the collector's own history:
  f        2 (format)
  t        time of the newest reading (ms)
  channel  {id, handle, title, subs, videoCount}
  hours    kept hours, oldest first, as whole hours since 1970 (UTC)
  miss     ids in extra.json that YouTube does not show (left out when there are none)
  videos   [{id, title, pub, sec, r, o, v, gone?, x?, ch?, mu?}] newest upload first, then the videos of other channels
           r = raw count at the video's newest reading, o = index in `hours` of its first value,
           v = that value followed by the change at each later kept hour, gone = when it was last seen (ms)
           x = 1: a video of another channel, added by the viewer (extra.json); ch = its channel, mu = 1: in YouTube's
           Music category. Counted from the reading after it was added; its record goes when it leaves extra.json
Kept: every hour for 8 days, 00/06/12/18h (Korea time) for 120 days, 12h for 400 days,
and the very first recorded hour.
noon.jsonl gets one line a day with every video's 12:00 count and is never thinned.
ranks.json holds each video's place on the 1-hour chart at every full hour of the last 120 days:
  {f: 1, from: first hour (a Korean midnight, whole hours since 1970), n: number of hours,
   v: {id: one character per hour, "." = no place, otherwise chr(48 + rank), or chr(256 + rank) above 78}}
One full reading per clock hour. A run in an hour that already has one only looks at the newest uploads
(1 quota unit) and reads everything (about 5 units) when a video is new, when FORCE=1, or when the page's
buttons asked for it: its task pushes the time (seconds) in <folder>/tick.txt, and the list of added videos
in <folder>/extra.json = {"ids": [...]} (scripts/owl_requests.py).
"""
import json, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHANNEL, HANDLE, FOLDER = "UCYkuW0ZhvRvvLOmo8J3uTPQ", "@owleduent", "owleduent"
H = 3600000
HOURLY, SIX, NOON = 8 * 24, 120 * 24, 400 * 24        # hours
RANK_DAYS = 120
META = ("id", "title", "pub", "sec", "gone", "x", "ch", "mu")
MAX_BYTES = 240_000                                   # the page's database takes at most 256 KiB a document


def ms(iso):
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


def fill(pts, a, b):
    """Add the value at every full hour after reading a=(t, views) up to reading b, on a straight line."""
    (t0, v0), (t1, v1) = a, b
    for h in range(t0 // H + 1, t1 // H + 1):
        pts[h] = round(v0 + (v1 - v0) * (h * H - t0) / (t1 - t0))


def decode(old):
    """-> {id: {meta..., pts: {hour: views}, raw: (t, views)}} in file order."""
    out = {}
    for x in old.get("videos", []):
        m = {k: x[k] for k in META if k in x}
        pts = {}
        if old.get("f") == 2:
            n = 0
            for i, d in enumerate(x["v"]):
                n += d
                pts[old["hours"][x["o"] + i]] = n
            m["raw"] = (x.get("gone", old["t"]), x["r"])
        else:                                          # first format: raw readings
            raw = [(t, n) for t, n in zip(old["times"], x["v"]) if n is not None]
            for a, b in zip(raw, raw[1:]):
                fill(pts, a, b)
            m["raw"] = raw[-1]
        m["pts"] = pts
        out[x["id"]] = m
    return out


def kept(h, now_h):
    age, k = now_h - h, (h + 9) % 24
    return age <= HOURLY or (age <= SIX and k % 6 == 0) or (age <= NOON and k == 12)


def encode(vids, now_h):
    every = {h for m in vids for h in m["pts"]}
    first = min(every, default=0)                      # where the record begins must not move as hours are thinned
    hours = sorted(h for h in every if kept(h, now_h) or (h == first and now_h - h <= NOON))
    at = {h: i for i, h in enumerate(hours)}
    rows = []
    for m in vids:
        mine = sorted(h for h in m["pts"] if h in at)
        if not mine and "gone" in m:
            continue
        row = {k: m[k] for k in META if k in m}
        row["r"], row["o"], row["v"] = m["raw"][1], at[mine[0]] if mine else 0, []
        last = 0
        for h in hours[at[mine[0]]:at[mine[-1]] + 1] if mine else []:
            n = m["pts"].get(h)
            if n is None:                              # an hour other videos have and this one lacks
                a = max(x for x in mine if x < h); b = min(x for x in mine if x > h)
                n = round(m["pts"][a] + (m["pts"][b] - m["pts"][a]) * (h - a) / (b - a))
            row["v"].append(n - last)
            last = n
        rows.append(row)
    return hours, rows


def update(old, now, channel, items, extra=()):
    """old file + one reading -> (new file, new noon lines, the videos with their hourly values). items: [{id, title, pub, sec, views, x?, ch?, mu?}] newest first.
    extra: the ids of other channels' videos that are still wanted; the record of any other such video is dropped."""
    vids, prev_t, seen, new_hours = decode(old), old.get("t"), [], set()
    for it in items:
        m = vids.pop(it["id"], None)
        if m is None:
            m = {"pts": {}, "raw": None}
            if prev_t and ms(it["pub"]) > prev_t:      # uploaded since the last reading: it started from 0
                m["raw"] = (ms(it["pub"]), 0)
        for k in ("gone", "x", "ch", "mu"):
            m.pop(k, None)
        if m["raw"] and m["raw"][0] < now:
            before = set(m["pts"])
            fill(m["pts"], m["raw"], (now, it["views"]))
            new_hours |= set(m["pts"]) - before
        m.update({k: it[k] for k in META if k in it}, raw=(now, it["views"]))
        seen.append(m)
    for m in vids.values():                            # deleted or private: kept for the archive charts
        if m.get("x") and m["id"] not in extra:        # taken out by the viewer
            continue
        m.setdefault("gone", m["raw"][0])
        seen.append(m)
    now_h = now // H
    hours, rows = encode(seen, now_h)
    out = {"f": 2, "t": now, "channel": channel, "hours": hours, "videos": rows}
    while len(dump(out).encode()) > MAX_BYTES and len(out["hours"]) > HOURLY:
        cut = out["hours"][10]                         # too big for the page: drop the oldest ten
        for m in seen:
            m["pts"] = {h: n for h, n in m["pts"].items() if h >= cut}
        out["hours"], out["videos"] = encode(seen, now_h)
    noon = [{"t": h * H, "v": {m["id"]: m["pts"][h] for m in seen if h in m["pts"]}}
            for h in sorted(new_hours) if (h + 9) % 24 == 12]
    return out, noon, seen


def rank_char(r):
    return chr((48 if r <= 78 else 256) + r)


def update_ranks(old, vids, now_h):
    """Add the 1-hour chart of every hour that has none yet and can still be worked out from hourly values."""
    first = min((h for m in vids for h in m["pts"]), default=now_h)
    start = old.get("from", first - (first + 9) % 24)
    here = {m["id"] for m in vids}
    rows = {i: list(x) for i, x in old.get("v", {}).items() if i in here}
    done = {k for x in rows.values() for k, c in enumerate(x) if c != "."}
    n = now_h - start + 1
    for h in range(max(first + 1, now_h - HOURLY + 1), now_h + 1):
        if h - start in done:
            continue
        board = []
        for m in vids:
            b, a = m["pts"].get(h), m["pts"].get(h - 1)
            if b is None or "gone" in m:
                continue
            if a is None:                              # its first hour: from 0 if it was uploaded within the hour
                a = 0 if ms(m["pub"]) > (h - 1) * H else b
            board.append((a - b, -b, m["id"]))
        for k, (_, _, i) in enumerate(sorted(board), 1):
            row = rows.setdefault(i, [])
            row += "." * (n - len(row))
            row[h - start] = rank_char(k)
    cut = max(0, n - RANK_DAYS * 24)
    cut += -cut % 24                                   # whole days only
    while True:
        v = {i: "".join(x + ["."] * (n - len(x)))[cut:] for i, x in rows.items()}
        out = {"f": 1, "from": start + cut, "n": n - cut, "v": {i: x for i, x in v.items() if x.strip(".")}}
        if len(dump(out).encode()) <= MAX_BYTES or n - cut <= HOURLY:
            return out
        cut += 24                                      # too big for the page: drop the oldest day


def dump(d):
    return json.dumps(d, ensure_ascii=False, separators=(",", ":"))


def seconds(iso):
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    d, h, mi, s = (int(x or 0) for x in m.groups()) if m else (0, 0, 0, 0)
    return d * 86400 + h * 3600 + mi * 60 + s


def main():
    key = os.environ.get("YT_API_KEY", "").strip()
    if not key:
        sys.exit("YT_API_KEY secret is missing")
    path = os.path.join(ROOT, FOLDER, "chart.json")
    try:
        old = json.load(open(path, encoding="utf-8"))
    except FileNotFoundError:
        old = {}
    known = {v["id"] for v in old.get("videos", []) if "gone" not in v}
    try:
        extra = [i for i in json.load(open(os.path.join(ROOT, FOLDER, "extra.json")))["ids"] if re.fullmatch(r"[\w-]{11}", i)]
    except FileNotFoundError:
        extra = []
    now = int(time.time() * 1000)
    def api(name, **q):
        url = "https://www.googleapis.com/youtube/v3/%s?%s" % (name, urllib.parse.urlencode(dict(q, key=key)))
        for attempt in range(3):
            try:
                with urllib.request.urlopen(url, timeout=30) as r:
                    return json.load(r)
            except Exception as e:
                err = str(e)
                time.sleep(3 * (attempt + 1))
        sys.exit("YouTube API %s failed: %s" % (name, err))

    newest = [i["contentDetails"]["videoId"] for i in
              api("playlistItems", part="contentDetails", playlistId="UU" + CHANNEL[2:], maxResults=20)["items"]]
    fresh = [i for i in newest if i not in known]
    rpath = os.path.join(ROOT, FOLDER, "ranks.json")
    try:
        asked = old.get("t", 0) < int(open(os.path.join(ROOT, FOLDER, "tick.txt")).read()) * 1000 <= now + 60000
    except (FileNotFoundError, ValueError):
        asked = False
    if (old.get("f") == 2 and now // H == old["t"] // H and not fresh and os.path.exists(rpath)
            and os.environ.get("FORCE") != "1" and not asked):
        print("this hour already has a reading and there is no new upload")
        return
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
    own, got = set(ids), {}
    extra = [i for i in dict.fromkeys(extra) if i not in own]
    ids += extra
    for i in range(0, len(ids), 50):
        for it in api("videos", part="statistics,snippet,contentDetails", id=",".join(ids[i:i + 50]), maxResults=50)["items"]:
            if "viewCount" in it["statistics"]:
                got[it["id"]] = {"id": it["id"], "title": it["snippet"]["title"], "pub": it["snippet"]["publishedAt"],
                                 "sec": seconds(it["contentDetails"].get("duration")), "views": int(it["statistics"]["viewCount"])}
                if it["id"] not in own:
                    got[it["id"]].update(x=1, ch=it["snippet"]["channelTitle"])
                    if it["snippet"].get("categoryId") == "10":
                        got[it["id"]]["mu"] = 1
    if not own & set(got):
        sys.exit("no view counts fetched")
    st = ch["statistics"]
    channel = {"id": CHANNEL, "handle": HANDLE, "title": ch["snippet"]["title"],
               "subs": int(st.get("subscriberCount", 0)), "videoCount": int(st.get("videoCount", 0))}
    now = int(time.time() * 1000)
    out, noon, vids = update(old, now, channel, [got[i] for i in ids if i in got], set(extra))
    miss = [i for i in extra if i not in got]
    if miss:
        out["miss"] = miss
    with open(path, "w", encoding="utf-8") as f:
        f.write(dump(out))
    try:
        ranks = json.load(open(rpath, encoding="utf-8"))
    except FileNotFoundError:
        ranks = {}
    with open(rpath, "w", encoding="utf-8") as f:
        f.write(dump(update_ranks(ranks, vids, now // H)))
    fresh = [i for i in fresh if i in got]
    if noon:
        with open(os.path.join(ROOT, FOLDER, "noon.jsonl"), "a", encoding="utf-8") as f:
            f.writelines(dump(x) + "\n" for x in noon)
    print("new uploads: %s" % (fresh or "none"))
    print("recorded %d of %d videos (%d of other channels, channel says %d), %d hours kept, %d bytes, gone: %s"
          % (len(got), len(ids), len(extra), channel["videoCount"], len(out["hours"]), len(dump(out).encode()),
             [v["id"] for v in out["videos"] if "gone" in v] or "none"))


if __name__ == "__main__":
    main()
