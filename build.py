"""Makes the shared TV guide: python build.py <output folder>. Writes guide.json and details.json there, or nothing at all (exit 1)."""
import email.utils, gzip, http.client, json, os, re, sys, threading, time, urllib.error, urllib.parse, urllib.request, uuid, zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

env = os.environ.get
BOOT = env("GUIDE_PLUTO_BOOT", "https://boot.pluto.tv")
PLEX_USER = env("GUIDE_PLEX_USER", "https://plex.tv")
PLEX = env("GUIDE_PLEX", "https://epg.provider.plex.tv")
TUBI_LIST = env("GUIDE_TUBI_LIST", "https://raw.githubusercontent.com")
TUBI = env("GUIDE_TUBI", "https://tubitv.com")
XUMO = env("GUIDE_XUMO", "https://valencia-app-mds.xumo.com")
OLD = env("GUIDE_OLD", "")

AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
AT_ONCE, PAUSE, TIMEOUT, TRIES = 6, 0.1, 25, 3
LONGEST_WAIT = 120   # a service that wants a longer wait is left alone until the next run
TIME_LIMIT = 720     # seconds for one service
# The channels of the fourth service that the remote shows (TV_M in its index.html). GUIDE_XUMO_ALL is for the test
WANTED = set("""9995100 9995102 9995103 99951162 99951163 99951164 99951165 99951166 99951167 99951168 99951180 99951181 99951182 99951183 99951185 99951226 99951227 99951228 99951229 99951238 99951244 99951247 99951255 99951256 99951257 99951259 99951318 99951323 99951459 99951464 99951525 99951547 99951556 99951592 99951610 99991621 99991708""".split()) if not env("GUIDE_XUMO_ALL") else None
NOW = int(time.time())
FROM, TO = NOW // 60 - 60, NOW // 60 + 14 * 60   # minutes
BAD_SHAPE = (AttributeError, KeyError, TypeError, ValueError, IndexError)


class Fail(Exception):
    def __init__(self, text, code=0):
        super().__init__(text)
        self.code = code


def retry_after(headers):
    v = (headers.get("Retry-After") or "").strip()
    if v.isdigit():
        return int(v)
    try:
        return max(1, email.utils.parsedate_to_datetime(v).timestamp() - time.time())
    except (TypeError, ValueError):
        return 0


class Service:
    """One service: its requests, its session, and the channels whose times are missing from this run."""

    def __init__(self, key, name):
        self.key, self.name = key, name
        self.lock, self.pass_lock = threading.Lock(), threading.Lock()
        self.requests = self.bad = self.passes = 0
        self.until, self.end, self.stop = 0, time.time() + TIME_LIMIT, ""
        self.session = None
        self.rows, self.texts, self.missing = {}, {}, set()

    def say(self, text):
        print(f"{self.name}: {text}", flush=True)

    def get(self, url, headers=None, data=None, plain=False):
        error = ""
        for n in range(TRIES):
            while not self.stop and time.time() < self.until:   # a 429 holds back all requests to this service
                time.sleep(min(1, max(0.01, self.until - time.time())))
            if not self.stop and time.time() > self.end:
                self.stop = "out of time"
            if self.stop:
                raise Fail(self.stop)
            with self.lock:
                self.requests += 1
            pause = 2 + 4 * n
            try:
                q = urllib.request.Request(url, data, {"User-Agent": AGENT, "Accept": "*/*", "Accept-Encoding": "gzip", **(headers or {})})
                with urllib.request.urlopen(q, timeout=TIMEOUT) as r:
                    body = r.read()
                    if r.headers.get("Content-Encoding") == "gzip":
                        body = gzip.decompress(body)
                text = body.decode("utf-8", "replace") if plain else json.loads(body)
                self.bad = 0
                time.sleep(PAUSE)
                return text
            except urllib.error.HTTPError as e:
                e.close()
                error, wait = f"answer {e.code}", retry_after(e.headers)
                if e.code == 429 or e.code == 503 and wait:
                    wait = wait or 30 * (n + 1)
                    if wait > LONGEST_WAIT:
                        self.stop = f"busy, asks to wait {wait:.0f} s"
                        raise Fail(self.stop, e.code)
                    self.until, pause = max(self.until, time.time() + wait), 0
                elif e.code < 500 and e.code != 408:
                    if e.code in (401, 403):
                        self.failed(error)
                    raise Fail(error, e.code)
            except (OSError, http.client.HTTPException, ValueError, EOFError, zlib.error) as e:
                error = f"{type(e).__name__}: {e}"[:120]
            if n < TRIES - 1:
                time.sleep(pause)
        self.failed(error)
        raise Fail(error)

    def failed(self, error):
        self.bad += 1
        if self.bad >= 10:
            self.stop = "gave up after 10 failures in a row, last: " + error

    def ask(self, path):
        """A request with the anonymous session of the first or the second service. A refused session is renewed, twice at most."""
        for again in (False, True):
            with self.pass_lock:
                if not self.session:
                    self.passes += 1
                    self.session = self.new_session()
                mine = self.session
            try:
                return self.get(mine[0] + path, mine[1])
            except Fail as e:
                if e.code not in (401, 403) or again:
                    raise
                with self.pass_lock:
                    if self.session is mine:
                        if self.passes > 2:
                            raise
                        self.session = None

    def each(self, jobs, work):
        """All jobs, a few at a time. Gives back the ones that failed."""
        def one(job):
            try:
                work(job)
            except Fail as e:
                return job, str(e)
            except BAD_SHAPE as e:
                return job, f"unexpected answer ({type(e).__name__})"
        with ThreadPoolExecutor(AT_ONCE) as pool:
            out = [r for r in pool.map(one, jobs) if r]
        if out:
            self.say(f"{len(out)} of {len(jobs)} calls failed ({out[0][1]})")
        return [job for job, _ in out]

    def add(self, key, start, stop, title, episode, text):
        """One show; times in seconds."""
        a, b = int(start // 60), int(stop // 60)
        if b <= a or b <= FROM or a >= TO:
            return
        key = self.key + ":" + key
        with self.lock:
            had = self.rows.setdefault(key, {})
            if a not in had:
                had[a] = [a, b - a, title or "", episode or ""]
                text = (text or "").strip()[:260]
                if text:
                    self.texts.setdefault(key, {})[a] = text


def seconds(s):
    return datetime.fromisoformat(re.sub(r"(Z|\+0000)$", "+00:00", s)).timestamp()


def cut(s):
    return (s or "").strip()[:300]


def some(l, what="channels"):
    if not l:
        raise Fail("no " + what + " in the answer")
    return l


def parts(l, n):
    return [l[i:i + n] for i in range(0, len(l), n)]


# ---- The four services. Each gives its parts of guide.json and fills rows, texts and missing. ----

def pluto(s, old):
    def new_session():
        j = s.get(BOOT + "/v4/start?appName=web&appVersion=8.0.0&deviceVersion=120&deviceModel=web&deviceMake=chrome&deviceType=web"
                  "&clientModelNumber=1.0.0&serverSideAds=false&clientID=" + str(uuid.uuid4()))
        return j["servers"]["channels"], {"Authorization": "Bearer " + j["sessionToken"]}
    s.new_session = new_session
    out = {"p": {"data": []}, "pc": old.get("pc") or {"data": []}}
    for c in s.ask("/v2/guide/channels?channelIds=&offset=0&limit=1000&sort=number%3Aasc")["data"]:
        if c.get("stitched") and c.get("id"):
            logo = [{"type": i["type"], "url": i.get("url") or ""} for i in c.get("images") or [] if i.get("type") == "colorLogoPNG"][:1]
            out["p"]["data"].append({"id": c["id"], "name": c.get("name") or "", "number": c.get("number") or 0, "stitched": {}, "summary": cut(c.get("summary")), "images": logo})
    ids = [c["id"] for c in some(out["p"]["data"])]
    try:
        out["pc"] = {"data": some([{"name": c["name"], "channelIDs": c.get("channelIDs") or []} for c in s.ask("/v2/guide/categories?limit=1000")["data"]], "categories")}
    except (Fail, *BAD_SHAPE) as e:
        s.say(f"no categories ({e}), the old ones stay")

    def work(job):
        start, length, l = job
        when = datetime.fromtimestamp(start * 60, timezone.utc).strftime("%Y-%m-%dT%H:%M:00.000Z")
        for c in s.ask(f"/v2/guide/timelines?start={urllib.parse.quote(when)}&duration={length}&channelIds={','.join(l)}")["data"]:
            for t in c.get("timelines") or []:
                e = t.get("episode") or {}
                s.add(c["channelId"], seconds(t["start"]), seconds(t["stop"]), t.get("title") or e.get("name"), e.get("name"), e.get("description"))
    first, last = FROM // 30 * 30, -(-TO // 30) * 30
    for _, _, l in s.each([(a, min(360, last - a), l) for a in range(first, last, 360) for l in parts(ids, 80)], work):
        s.missing.update("p:" + i for i in l)
    return out


def plex(s, old):
    def new_session():
        me = str(uuid.uuid4())
        j = s.get(PLEX_USER + "/api/v2/users/anonymous", {"Accept": "application/json", "X-Plex-Client-Identifier": me}, b"")
        return PLEX, {"Accept": "application/json", "X-Plex-Token": j["authToken"], "X-Plex-Client-Identifier": me, "X-Plex-Product": "Plex Mediaverse", "X-Plex-Provider-Version": "7.2"}
    s.new_session = new_session
    channels = []
    for c in s.ask("/lineups/plex/channels")["MediaContainer"]["Channel"]:
        media = c.get("Media") or []
        if c.get("gridKey") and not any(m.get("drm") for m in media):
            keys = [p["key"].split("?")[0] for m in media[:1] for p in (m.get("Part") or [])[:1] if p.get("key")]
            channels.append({"id": c.get("id") or "", "gridKey": c["gridKey"], "title": c.get("title") or "", "callSign": c.get("callSign") or "", "thumb": c.get("thumb") or "",
                             "summary": cut(c.get("summary")), "Media": [{"Part": [{"key": k}]} for k in keys]})
    grids = [c["gridKey"] for c in some(channels)]
    mine, found, before = set(grids), {}, dict(old.get("xc") or [])
    try:
        genres = [(g["identifier"], g["title"]) for f in s.ask("/")["MediaProvider"]["Feature"] for g in f.get("GridChannelFilter") or [] if g.get("identifier") and g.get("title")]

        def genre(g):
            l = s.ask("/lineups/plex/channels?genre=" + urllib.parse.quote(g[0], safe=""))["MediaContainer"].get("Channel") or []
            found[g[1]] = [c["gridKey"][-8:] for c in l if c.get("gridKey") in mine]
        s.each(some(genres, "genres"), genre)
        xc = [[t, found.get(t) or before.get(t)] for t in dict.fromkeys(t for _, t in genres) if found.get(t) or t not in found and before.get(t)]
    except (Fail, *BAD_SHAPE) as e:
        s.say(f"no genres ({e}), the old ones stay")
        xc = list(before.items())

    def grid(job):
        for v in (lambda m: m.get("Metadata") or m.get("Video") or [])(s.ask(f"/grid?channelGridKey={job[0]}&date={job[1]}")["MediaContainer"]):
            up = v.get("grandparentTitle")
            for m in v.get("Media") or []:
                if m.get("beginsAt") and m.get("endsAt"):
                    s.add(job[0], int(m["beginsAt"]), int(m["endsAt"]), up or v.get("title"), v.get("title") if up else "", v.get("summary"))
    days = sorted({datetime.fromtimestamp(t * 60, timezone.utc).strftime("%Y-%m-%d") for t in (FROM, TO - 1)})
    s.missing.update("x:" + g for g, _ in s.each([(g, d) for d in days for g in grids], grid))
    return {"x": {"MediaContainer": {"Channel": channels}}, "xc": xc}


def tubi(s, old):
    text = s.get(TUBI_LIST + "/BuddyChewChew/app-m3u-generator/main/playlists/tubi_all.m3u", plain=True)
    before = {c["id"]: c for c in (old.get("t") or {}).get("data") or []}
    all_ = {}
    for i, logo, name in re.findall(r'^#EXTINF:.*?tvg-id="([0-9]+)"(?:.*?tvg-logo="([^"]*)")?.*?",(.+)$', text, re.M):
        all_.setdefault(i, {"id": i, "name": name.strip(), "logo": logo, "on": False, "about": ""})
    some(all_)

    def work(l):
        for c in s.get(TUBI + "/oz/epg/programming?content_id=" + ",".join(l))["rows"]:
            i = str(c["content_id"])
            if i not in all_:
                continue
            all_[i]["on"] = any(re.fullmatch(r"hlsv\d+", v.get("type") or "") and (v.get("manifest") or {}).get("url") for v in c.get("video_resources") or [])
            all_[i]["about"] = cut(c.get("description"))
            for p in c.get("programs") or []:
                s.add(i, seconds(p["start_time"]), seconds(p["end_time"]), p.get("title"), p.get("episode_title"), p.get("description"))
    for l in s.each(parts(list(all_), 20), work):
        for i in l:
            s.missing.add("t:" + i)
            if i in before:
                all_[i].update(on=before[i]["on"], about=before[i]["about"])
    if not any(c["on"] for c in all_.values()):
        raise Fail("not one channel is on")
    return {"t": {"data": list(all_.values())}}


def xumo(s, old):
    def work(six):
        day = datetime.fromtimestamp(six * 21600, timezone.utc).strftime("%Y%m%d")
        problem = None
        for page in range(40):
            try:
                j = s.get(f"{XUMO}/v2/epg/10006/{day}/{six % 4}.json?f=asset.title&f=asset.descriptions&limit=50&offset={page * 50}", {"Origin": "https://play.xumo.com", "Referer": "https://play.xumo.com/"})
                if not j.get("channels"):
                    break
                for c in j["channels"]:
                    if WANTED and str(c["channelId"]) not in WANTED:
                        continue
                    for p in c.get("schedule") or []:
                        a = (j.get("assets") or {}).get(p.get("assetId")) or {}
                        d = a.get("descriptions") or {}
                        s.add(str(c["channelId"]), seconds(p["start"]), seconds(p["end"]), a.get("title"), a.get("episodeTitle"), d.get("small") or d.get("tiny") or d.get("medium"))
            except Fail as e:
                if e.code == 400 and page:
                    break                 # after the last page
                problem = e
                if s.stop or e.code:
                    break
            except BAD_SHAPE as e:
                problem = Fail(f"unexpected answer ({type(e).__name__})")
        if problem:
            raise problem
    if s.each(range(FROM // 360, (TO - 1) // 360 + 1), work):
        s.missing.add("m:")               # which channels were on a lost page isn't known
    return {}


# ---- Together ----

def old_file(name):
    """The guide of the last run: {} when there is none yet, None when it can't be told."""
    if not OLD:
        return {}
    s = Service("", "Last guide")
    try:
        j = s.get(urllib.parse.urljoin(OLD, name) if name else OLD)
        return j if isinstance(j, dict) else None
    except Fail as e:
        s.say(str(e))
        return {} if e.code == 404 else None


def keep_old(rows, texts, old, notes, wanted):
    """Puts the old shows that aren't over where this run has nothing."""
    n = 0
    for key, l in (old.get("shows") or {}).items():
        if not wanted(key):
            continue
        new, said = rows.setdefault(key, {}), dict((notes.get("d") or {}).get(key) or [])
        taken = [(r[0], r[0] + r[1]) for r in new.values()]
        for r in l:
            if r[0] + r[1] > FROM and r[0] < TO and not any(r[0] < b and r[0] + r[1] > a for a, b in taken):
                new[r[0]] = r
                n += r[0] + r[1] > NOW // 60
                if r[0] in said:
                    texts.setdefault(key, {})[r[0]] = said[r[0]]
    return n


def main(folder):
    began = time.time()
    was = old_file("")
    old = was or {}
    notes = old_file("details.json") or {} if old else {}
    kinds = [(Service("p", "Pluto"), pluto, "p", "pc"), (Service("x", "Plex"), plex, "x", "xc"), (Service("t", "Tubi"), tubi, "t"), (Service("m", "Xumo"), xumo)]

    def run(k):
        s, ask = k[:2]
        try:
            part = ask(s, old)
            return part, "" if s.rows else "no shows"
        except Fail as e:
            return {}, str(e)
        except BAD_SHAPE as e:
            return {}, f"unexpected answer ({type(e).__name__})"
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(run, kinds))
    if all(error for _, error in answers):
        for (s, *_), (_, error) in zip(kinds, answers):
            s.say("FAILED, " + error)
        print("Nothing published: no service answered")
        return 1

    guide = {"v": 1, "at": NOW * 1000, "to": TO * 60000, "p": {"data": []}, "pc": {"data": []}, "x": {"MediaContainer": {"Channel": []}}, "xc": [], "t": {"data": []}}
    rows, texts = {}, {}
    for (s, _, *names), (part, error) in zip(kinds, answers):
        if error:
            if was is None and s.key in "px":
                s.say(f"FAILED, {error}")
                print("Nothing published: the last guide can't be read, so its channels would be lost")
                return 1
            s.rows, s.texts = {}, {}
            left = keep_old(s.rows, s.texts, old, notes, lambda k: k.startswith(s.key + ":"))
            # the channels of the first two stay even when their old shows are over: those lists must never go empty
            if names and old.get(names[0]) and (left or s.key in "px"):
                part = {n: old[n] for n in names if n in old}
            s.say(f"FAILED, {error}; " + (f"the old part stays, {left} shows aren't over" if left else "no old shows left to keep"))
        elif s.missing:
            left = keep_old(s.rows, s.texts, old, notes, lambda k: k in s.missing or "m:" in s.missing and k.startswith("m:"))
            s.say(f"{left} old shows fill the gaps")
        guide.update(part)
        rows.update(s.rows)
        texts.update(s.texts)
    guide["shows"] = {k: [r for _, r in sorted(l.items())] for k, l in rows.items() if l}
    details = {"at": guide["at"], "d": {k: [[a, t] for a, t in sorted(l.items())] for k, l in texts.items() if l}}

    lists = {"p": guide["p"]["data"], "x": guide["x"]["MediaContainer"]["Channel"], "t": [c for c in guide["t"]["data"] if c["on"]]}
    for s, *_ in kinds:
        mine = [l for k, l in guide["shows"].items() if k.startswith(s.key + ":")]
        s.say(f"{len(lists.get(s.key, mine))} channels, {sum(map(len, mine))} shows, {s.requests} requests")
    os.makedirs(folder, exist_ok=True)
    ready = [(os.path.join(folder, n), json.dumps(j, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace")) for n, j in (("guide.json", guide), ("details.json", details))]
    for path, body in ready:
        with open(path + ".part", "wb") as f:
            f.write(body)
    for path, body in ready:
        os.replace(path + ".part", path)
        print(f"{os.path.basename(path)}: {len(body):,} bytes, {len(gzip.compress(body, 6)):,} gzipped")
    print(f"{time.time() - began:.0f} seconds, {sum(k[0].requests for k in kinds)} requests")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("python build.py <output folder>")
    sys.exit(main(sys.argv[1]))
