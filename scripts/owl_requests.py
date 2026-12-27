#!/usr/bin/env python3
"""What the buttons of the "듀오링노 차트" page ask for, carried between the page's database and this repository.

The page saves the wish in its database and runs its Claude task, which uses this script (standard library only,
except for `fetch`):

Videos of other channels: collection "extra", one document per video that the viewer added by its YouTube link.
  owl_requests.py extra EXTRA REPO        writes owleduent/extra.json = {"ids": [...]}, the videos that
                                          scripts/channel_chart.py counts besides the channel's own
"보카로 썸네일 갱신": collection "thumbs", {"ask": {"at", "q", "src"?}} on a song's video id
  owl_requests.py ask THUMBS SONGS REPO   finds the original of every asked song and writes owleduent/thumbs_ask.json
  owl_requests.py fetch                   in GitHub Actions: owleduent/thumbs/<original id>.jpg (160x160) and thumbs_done.json
  owl_requests.py docs THUMBS REPO OUT    writes the finished documents, OUT/<video id>.json, and lists them

EXTRA, THUMBS = those collections of the page, SONGS = the Vocaloid chart's "songs" collection, each as saved by the
database tool: a file with one {"id", "data", "version"} a line, or a folder with one <id>.json per document. The word
none stands for a collection without documents. Finished thumbs document: {"img": data URL, "src": original's YouTube id,
"name", "at"}; when it did not work, what was there before plus {"err": {"why": none | voca | gone | fetch, "q", "at"}}.
Only Vocaloid originals are fetched.
"""
import base64, io, json, os, re, sys, time, unicodedata, urllib.parse, urllib.request

ID = re.compile(r"[\w-]{11}")
MAX_EXTRA = 100
SINGERS = re.compile(r"vocaloid|ボカロ|ボーカロイド|보컬로이드|보카로|synthesizer ?v|cevio|voisona|utau|初音ミク|hatsune|하츠네|重音テト|kasane|카사네|"
                     r"鏡音|kagamine|카가미네|巡音|megurine|메구리네|gumi|可不|歌愛ユキ|結月ゆかり|音街ウナ|v ?flower|足立レイ|知声|裏命|星界|狐子", re.I)
SUNG = re.compile(r"歌ってみた|cover|커버|불러 ?보|불러 ?봤", re.I)


def read(path):
    """-> [(id, data, version or None)]"""
    out = []
    if path != "none" and not os.path.exists(path):
        sys.exit("no such file: " + path)              # never take a failed download for an empty collection
    if os.path.isdir(path):
        for f in sorted(os.listdir(path)):
            if f.endswith(".json"):
                d = json.load(open(os.path.join(path, f), encoding="utf-8"))
                out.append((urllib.parse.unquote(f[:-5]), d.get("data", d), d.get("version")))
    elif os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            if line.strip().startswith("{"):
                d = json.loads(line)
                if "id" in d and isinstance(d.get("data"), dict):
                    out.append((urllib.parse.unquote(d["id"]), d["data"], d.get("version")))
    return out


def norm(s):
    return re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", s or "").lower())


def forms(s):
    """A name as a whole, without its brackets, each bracket alone, and the part after "artist - "."""
    s = s or ""
    parts = [s, re.sub(r"[(（\[].*?[)）\]]", "", s)] + re.findall(r"[(（\[](.+?)[)）\]]", s)
    parts += [p.split(" - ", 1)[1] for p in parts if " - " in p]
    return {n for n in map(norm, parts) if n}


def full_name(d):
    t, ko = d.get("title") or "", d.get("ko") or ""
    return ((d.get("artist") or "") + " - " if d.get("artist") else "") + t + (" (%s)" % ko if ko and norm(ko) not in norm(t) else "")


def find(q, songs):
    """The one Vocaloid song called q, or None. An exact name first; else the only song whose Korean name is inside q."""
    want = forms(q)
    hit = [i for i, d, _ in songs if want & (forms(d.get("ko")) | forms(d.get("title")))]
    if not hit:
        hit = [i for i, d, _ in songs if len(norm(d.get("ko"))) >= 4 and norm(d["ko"]) in norm(q)]
    return hit[0] if len(hit) == 1 else None


def asked(thumbs):
    return [(i, d, ver) for i, d, ver in read(thumbs) if ID.fullmatch(i) and isinstance(d.get("ask"), dict)]


def cmd_extra(extra, repo):
    docs = sorted(((d.get("at") or 0, i) for i, d, _ in read(extra) if ID.fullmatch(i)))[:MAX_EXTRA]
    with open(os.path.join(repo, "owleduent", "extra.json"), "w", encoding="utf-8") as f:
        json.dump({"ids": [i for _, i in docs]}, f)
    print("videos of other channels: %d" % len(docs))


def cmd_ask(thumbs, songs_file, repo):
    songs = [s for s in read(songs_file) if ID.fullmatch(s[0])]
    if not songs:
        sys.exit("the Vocaloid chart's song list is empty")
    names, items = {i: full_name(d) for i, d, _ in songs}, {}
    for i, d, _ in asked(thumbs):
        src = d["ask"].get("src")
        src = src if isinstance(src, str) and ID.fullmatch(src) else find(str(d["ask"].get("q", ""))[:200], songs)
        items[i] = {"src": src, "name": names.get(src, "")} if src else {"err": "none"}
    with open(os.path.join(repo, "owleduent", "thumbs_ask.json"), "w", encoding="utf-8") as f:
        json.dump({"t": int(time.time()), "items": items}, f, ensure_ascii=False, indent=0)
    print("asked %d, to fetch %d" % (len(items), sum("src" in x for x in items.values())))


def cmd_fetch():
    from PIL import Image
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    folder = os.path.join(root, "owleduent", "thumbs")
    os.makedirs(folder, exist_ok=True)
    ask = json.load(open(os.path.join(root, "owleduent", "thumbs_ask.json"), encoding="utf-8"))
    ours = set(json.load(open(os.path.join(root, "songs.json"), encoding="utf-8"))["ids"])
    srcs = list(dict.fromkeys(x["src"] for x in ask["items"].values() if ID.fullmatch(x.get("src") or "")))[:50]
    def get(url):
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "owl-chart"}), timeout=20) as r:
            return r.read()
    info, others = {}, [s for s in srcs if s not in ours]
    if others:
        d = json.loads(get("https://www.googleapis.com/youtube/v3/videos?" + urllib.parse.urlencode(
            {"part": "snippet", "id": ",".join(others), "key": os.environ["YT_API_KEY"].strip()})))
        info = {x["id"]: x["snippet"] for x in d["items"]}
    done = {}
    for s in srcs:
        if s not in ours:
            sn = info.get(s)
            if not sn:
                done[s] = {"err": "gone"}; continue
            if SUNG.search(sn["title"]) or not SINGERS.search(" ".join([sn["title"], sn.get("description", "")] + sn.get("tags", []))):
                done[s] = {"err": "voca"}; continue
        try:
            im = Image.open(io.BytesIO(get("https://i.ytimg.com/vi/%s/mqdefault.jpg" % s))).convert("RGB")
            side = min(im.size); x, y = (im.width - side) // 2, (im.height - side) // 2
            im = im.crop((x, y, x + side, y + side)).resize((160, 160), Image.LANCZOS)
            if max(b - a for a, b in im.getextrema()) < 8:
                raise ValueError("blank image")
            im.save(os.path.join(folder, s + ".jpg"), "JPEG", quality=82, optimize=True)
            done[s] = {"ok": 1, "name": info[s]["title"] if s in info else ""}
        except Exception as e:
            print(s, type(e).__name__, file=sys.stderr); done[s] = {"err": "fetch"}
    with open(os.path.join(root, "owleduent", "thumbs_done.json"), "w", encoding="utf-8") as f:
        json.dump({"t": ask["t"], "items": done}, f, ensure_ascii=False, indent=0)
    print(done)


def cmd_docs(thumbs, repo, out):
    load = lambda n: json.load(open(os.path.join(repo, "owleduent", n), encoding="utf-8"))
    ask = load("thumbs_ask.json")
    try:
        done = load("thumbs_done.json")
    except FileNotFoundError:
        done = {}
    items = done.get("items", {}) if done.get("t") == ask["t"] else {}
    os.makedirs(out, exist_ok=True)
    now, res = int(time.time() * 1000), []
    for i, d, ver in asked(thumbs):
        a = ask["items"].get(i)
        if not a:
            continue
        src, r = a.get("src"), items.get(a.get("src"), {})
        why = a.get("err") or r.get("err")
        pic = os.path.join(repo, "owleduent", "thumbs", "%s.jpg" % src)
        if not r:                                   # GitHub did not answer in time: the Vocaloid chart's own copy will do
            pic = os.path.join(repo, "data", "thumbs", "%s.jpg" % src)
        if not why and not os.path.exists(pic):
            why = "fetch"
        if why:
            doc = {k: x for k, x in d.items() if k not in ("ask", "err")}
            doc["err"] = {"why": why, "q": str(d["ask"].get("q", ""))[:200], "at": now}
        else:
            doc = {"img": "data:image/jpeg;base64," + base64.b64encode(open(pic, "rb").read()).decode(),
                   "src": src, "name": (a.get("name") or r.get("name") or "")[:120], "at": now}
        p = os.path.abspath(os.path.join(out, i + ".json"))
        json.dump(doc, open(p, "w", encoding="utf-8"), ensure_ascii=False)
        res.append({"op": "set", "path": "thumbs/" + i, "file_path": p, "ifVersion": ver, "result": why or "ok", "name": doc.get("name", "")})
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    {"extra": cmd_extra, "ask": cmd_ask, "fetch": cmd_fetch, "docs": cmd_docs}[sys.argv[1]](*sys.argv[2:])
