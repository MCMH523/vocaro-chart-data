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
  videos   [{id, title, pub, sec, r, o, v, gone?}] newest upload first
           r = raw count at the video's newest reading, o = index in `hours` of its first value,
           v = that value followed by the change at each later kept hour, gone = when it was last seen (ms)
Kept: every hour for 8 days, 00/06/12/18h (Korea time) for 120 days, 12h for 400 days,
and the very first recorded hour.
noon.jsonl gets one line a day with every video's 12:00 count and is never thinned.
One reading per clock hour: a run is skipped when this hour already has one, unless FORCE=1.
Cost: about 5 quota units per reading.
"""
import json, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHANNEL, HANDLE, FOLDER = "UCYkuW0ZhvRvvLOmo8J3uTPQ", "@owleduent", "owleduent"
H = 3600000
HOURLY, SIX, NOON = 8 * 24, 120 * 24, 400 * 24        # hours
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
        m = {k: x[k] for k in ("id", "title", "pub", "sec", "gone") if k in x}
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
        row = {k: m[k] for k in ("id", "title", "pub", "sec", "gone") if k in m}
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


def update(old, now, channel, items):
    """old file + one reading -> (new file, new noon lines). items: [{id, title, pub, sec, views}] newest first."""
    vids, prev_t, seen, new_hours = decode(old), old.get("t"), [], set()
    for it in items:
        m = vids.pop(it["id"], None)
        if m is None:
            m = {"pts": {}, "raw": None}
            if prev_t and ms(it["pub"]) > prev_t:      # uploaded since the last reading: it started from 0
                m["raw"] = (ms(it["pub"]), 0)
        m.pop("gone", None)
        if m["raw"] and m["raw"][0] < now:
            before = set(m["pts"])
            fill(m["pts"], m["raw"], (now, it["views"]))
            new_hours |= set(m["pts"]) - before
        m.update(id=it["id"], title=it["title"], pub=it["pub"], sec=it["sec"], raw=(now, it["views"]))
        seen.append(m)
    for m in vids.values():                            # deleted or private: kept for the archive charts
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
    return out, noon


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
    now = int(time.time() * 1000)
    if old.get("f") == 2 and now // H == old["t"] // H and os.environ.get("FORCE") != "1":
        print("this hour already has a reading, skipped")
        return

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
    ids, got = list(dict.fromkeys(ids)), {}
    for i in range(0, len(ids), 50):
        for it in api("videos", part="statistics,snippet,contentDetails", id=",".join(ids[i:i + 50]), maxResults=50)["items"]:
            if "viewCount" in it["statistics"]:
                got[it["id"]] = {"id": it["id"], "title": it["snippet"]["title"], "pub": it["snippet"]["publishedAt"],
                                 "sec": seconds(it["contentDetails"].get("duration")), "views": int(it["statistics"]["viewCount"])}
    if not got:
        sys.exit("no view counts fetched")
    st = ch["statistics"]
    channel = {"id": CHANNEL, "handle": HANDLE, "title": ch["snippet"]["title"],
               "subs": int(st.get("subscriberCount", 0)), "videoCount": int(st.get("videoCount", 0))}
    out, noon = update(old, int(time.time() * 1000), channel, [got[i] for i in ids if i in got])
    with open(path, "w", encoding="utf-8") as f:
        f.write(dump(out))
    if noon:
        with open(os.path.join(ROOT, FOLDER, "noon.jsonl"), "a", encoding="utf-8") as f:
            f.writelines(dump(x) + "\n" for x in noon)
    print("recorded %d of %d uploads (channel says %d), %d hours kept, %d bytes, gone: %s"
          % (len(got), len(ids), channel["videoCount"], len(out["hours"]), len(dump(out).encode()),
             [v["id"] for v in out["videos"] if "gone" in v] or "none"))


if __name__ == "__main__":
    main()
