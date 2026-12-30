"""Makes the On Demand catalog: python movies.py <output folder>. Movies and shows of three services in one list, each title once.
Only titles that are openly playable are in it: what is copy-protected stays out. Uses build.py for its requests."""
import json, os, re, sys, time, unicodedata, urllib.parse, uuid, zlib
from concurrent.futures import ThreadPoolExecutor
import build
from build import BAD_SHAPE, Fail, Service, NOTES, env

PLEX = env("MOVIES_PLEX", "https://vod.provider.plex.tv")
OLD = env("MOVIES_OLD", "")
DAY = int(time.time() // 86400)
SHARDS = 100
MOVIES = ["Action", "Comedy", "Drama", "Romance", "Thriller & Mystery", "Crime", "Horror", "Sci-Fi & Fantasy", "Western", "Kids & Family", "Animation & Anime", "Documentary", "Music", "Faith", "Classics", "En Español"]
SHOWS = ["Action", "Comedy", "Drama", "Romance", "Thriller & Mystery", "Crime", "Horror", "Sci-Fi & Fantasy", "Western", "Kids & Family", "Animation & Anime", "Documentary", "Reality & Lifestyle", "Game & Talk Shows", "Music", "Sports", "En Español"]
KIND = {}   # what the services call it -> our category
for ours, theirs in {
    "Action": "action|action & adventure|adventure|war|martial arts|war & politics", "Comedy": "comedy|stand-up|sitcom|variety show", "Drama": "drama|history|independent|lgbt|entertainment|young adult|biography|foreign/international|soap",
    "Romance": "romance", "Thriller & Mystery": "thriller|mystery|suspense|film noir", "Crime": "crime|true crime", "Horror": "horror|paranormal", "Sci-Fi & Fantasy": "sci-fi & fantasy|science fiction|sci-fi|fantasy",
    "Western": "western", "Kids & Family": "kids & family|children & family|family|children|kids", "Animation & Anime": "animation|anime|adult animation",
    "Documentary": "documentary|instructional & educational|science & nature|nature|news & information|news|educational|ambient", "Reality & Lifestyle": "reality|food & cooking|home & lifestyle|lifestyle|food|travel|home & garden",
    "Game & Talk Shows": "game show|talk show|talk", "Music": "music|musical|musicals|concert", "Faith": "faith & spirituality|faith", "Sports": "sports|sport", "En Español": "telenovela|telenovelas"}.items():
    for t in theirs.split("|"):
        KIND[t] = ours
FIRST = ["En Español", "Kids & Family", "Animation & Anime", "Documentary", "Western", "Horror", "Faith", "Game & Talk Shows", "Reality & Lifestyle", "Sci-Fi & Fantasy", "Music", "Sports", "Crime", "Romance", "Action", "Thriller & Mystery", "Comedy", "Drama"]
SPANISH = re.compile(r"pel[ií]culas|español|novelas|series de |series adictivas|documentales|m[uú]sica latina|deportes|nuestros mundos|peques|sobre ruedas|telemundo|tibur[oó]n", re.I)


def same(title):
    t = unicodedata.normalize("NFD", title.lower())
    t = "".join(c for c in t if not unicodedata.combining(c)).replace("&", " and ").replace("'", "").replace("’", "")
    t = re.sub(r"\((?:dubbed|subtitled|subbed|sub|dub|english dub(?:bed)?|unrated|remastered|restored|us|u\.s\.|\d{4})\)", " ", t)
    t = re.sub(r"[^\w]+", " ", t).strip()
    return re.sub(r"^(?:the|a|an) ", "", t) or title.lower()


def category(kinds, spanish, year, show):
    """One category for each title, so nothing is there twice. The first kind a service names counts most."""
    names = SHOWS if show else MOVIES
    got = [KIND[k.lower()] for k in kinds if k.lower() in KIND]
    if spanish or "En Español" in got:
        return "En Español"
    for special in ("Kids & Family", "Animation & Anime", "Documentary", "Western"):
        if special in got[:3]:
            return special
    if not show and year and year < 1960:
        return "Classics"
    for g in got:
        if g in names:
            return g
        if g == "Reality & Lifestyle" or g == "Game & Talk Shows" or g == "Sports":
            return "Documentary"
        if g == "Faith":
            return "Drama"
    return "Drama"


class Title:
    __slots__ = ("name", "year", "minutes", "rating", "poster", "refs", "kinds", "spanish", "score", "about", "show", "web")

    def __init__(self, name, year, minutes, rating, poster, ref, kinds, spanish, score, about, show):
        self.name, self.year, self.minutes, self.rating, self.poster, self.refs = name.strip(), year, minutes, rating or "", poster, [ref]
        self.kinds, self.spanish, self.score, self.about, self.show = kinds, spanish, score, re.sub(r"\s+", " ", about or "").strip()[:320], show


def number(v):
    m = re.match(r"\d{4}", str(v or ""))
    return int(m[0]) if m and 1890 < int(m[0]) < 2100 else 0


# ---- the first service ----

def pluto(s, old):
    def new_session():
        j = s.get(build.BOOT + "/v4/start?appName=web&appVersion=8.0.0&deviceVersion=120&deviceModel=web&deviceMake=chrome&deviceType=web"
                  "&clientModelNumber=1.0.0&serverSideAds=false&clientID=" + str(uuid.uuid4()))
        return j["servers"]["vod"], {"Authorization": "Bearer " + j["sessionToken"]}
    s.new_session = new_session
    cats = build.some(s.ask("/v4/vod/categories?includeItems=false&offset=1000&page=1")["categories"], "categories")
    found, lead = {}, {}

    def work(job):
        n, c = job
        for page in range(1, 9):
            items = s.ask(f"/v4/vod/categories/{c['_id']}/items?offset=500&page={page}").get("items") or []
            for at, i in enumerate(items):
                ref, show = "P:" + i["_id"], i.get("type") == "series"
                if i.get("type") not in ("movie", "series") or not show and not (i.get("stitched") or {}).get("path"):
                    continue
                spanish = bool(SPANISH.search(c["name"])) and "in English" not in c["name"]
                lead[ref] = max(lead.get(ref, 0), 40 - n if n < 40 and at < 40 else 0)
                if ref in found:
                    found[ref].spanish = found[ref].spanish or spanish
                    continue
                slug = re.search(r"-((?:19|20)\d\d)-\d+-\d+", i.get("slug") or "")
                year = number((i.get("clip") or {}).get("originalReleaseDate")) or (int(slug[1]) if slug else 0)
                art = next((v["url"] for v in i.get("covers") or [] if v.get("aspectRatio") == "347:500" and v.get("url")), "")
                minutes = round((i.get("originalContentDuration") or i.get("duration") or 0) / 60000)
                if not show and minutes < 30:
                    continue
                found[ref] = Title(i["name"], year, len(i.get("seasonsNumbers") or []) if show else minutes, i.get("rating"),
                                   "p" + art.split("?")[0].replace("https://images.pluto.tv/", "") if art.startswith("https://images.pluto.tv/") else "", ref,
                                   [i.get("genre") or ""], spanish, 0, i.get("description") or i.get("summary"), show)
            if len(items) < 500:
                break
    s.each(list(enumerate(cats)), work)
    for ref, t in found.items():
        t.score = 30000 + lead[ref] * 2500 + max(0, t.year - 1960) * 150
    episodes = {}

    def season(t):
        rows = []
        for x in s.ask("/v4/vod/series/" + t.refs[0][2:] + "/seasons?offset=1000&page=1").get("seasons") or []:
            for e in x.get("episodes") or []:
                if (e.get("stitched") or {}).get("path"):
                    rows.append([x.get("number") or e.get("season") or 1, e.get("number") or 0, e.get("name") or "", round((e.get("originalContentDuration") or e.get("duration") or 0) / 60000), "P:" + e["_id"], e.get("description") or ""])
        episodes[t.refs[0]] = rows
    s.each([t for t in found.values() if t.show], season)
    return found.values(), episodes


# ---- the second service ----

def plex(s, old):
    def new_session():
        me = str(uuid.uuid4())
        h = {"Accept": "application/json", "X-Plex-Client-Identifier": me, "X-Plex-Product": "Plex Mediaverse", "X-Plex-Provider-Version": "7.2"}
        try:
            j = s.get(build.PLEX_USER + "/api/v2/users/anonymous", {**h, "Content-Type": "application/json"}, b"")
        except Fail as e:
            raise Fail(f"guest pass: {e}")
        return PLEX, {**h, "X-Plex-Token": j["authToken"]}
    s.new_session = new_session

    def page(path, start):
        with s.pass_lock:
            if not s.session:
                s.passes += 1
                s.session = s.new_session()
            base, h = s.session
        return s.get(base + path, {**h, "X-Plex-Container-Start": str(start), "X-Plex-Container-Size": "100"})["MediaContainer"]
    cats = [d["key"] for d in page("/library/sections/categories/all", 0).get("Directory") or [] if not re.search("descriptive", d["key"])]
    jobs, found, shows = [], {}, set()

    def take(path, box):
        for i in box.get("Metadata") or []:
            show = i.get("type") == "show"
            if i.get("type") not in ("movie", "show") or not i.get("thumb") or not i.get("title"):
                continue
            count = i.get("imdbRatingCount") or 0
            if not show and (count < 100 or (i.get("duration") or 0) < 40 * 60000 or not any(m.get("protocol") == "hls" and not m.get("drm") for m in i.get("Media") or [])):
                continue
            ref = "X:" + i["ratingKey"]
            if ref not in found:
                found[ref] = Title(i["title"], number(i.get("year")), 0 if show else round(i["duration"] / 60000), "" if i.get("contentRating") == "Not Rated" else i.get("contentRating"),
                                   "x" + i["thumb"], ref, [g.get("tag") or "" for g in i.get("Genre") or []], path.endswith("en-espanol"), count, i.get("summary"), show)

    def first(path):
        box = page(path, 0)
        take(path, box)
        jobs.extend((path, a) for a in range(100, box.get("totalSize") or 0, 100))
    s.each(build.some(cats, "categories"), first)
    s.each(jobs, lambda j: take(j[0], page(*j)))
    episodes = {}

    def season(t):
        rows, start = [], 0
        while start < 3000:
            box = page("/library/metadata/" + t.refs[0][2:] + "/grandchildren", start)
            l = box.get("Metadata") or []
            for e in l:
                if any(m.get("protocol") == "hls" and not m.get("drm") for m in e.get("Media") or []):
                    rows.append([e.get("parentIndex") or 1, e.get("index") or 0, e.get("title") or "", round((e.get("duration") or 0) / 60000), "X:" + e["ratingKey"], e.get("summary") or ""])
            start += len(l)
            if not l or start >= (box.get("totalSize") or 0):
                break
        if rows:
            episodes[t.refs[0]] = rows
            t.minutes = len({r[0] for r in rows})
    s.each([t for t in found.values() if t.show], season)
    return [t for t in found.values() if not t.show or t.refs[0] in episodes], episodes


# ---- the third service: its pages have everything a visitor sees ----

PAGES = """black_cinema holiday_hits most_popular recently_added tubi_originals action adult_animation anime classics comedy crime_tv documentary docuseries drama family_movies family_series horror indie_films
lgbt lifestyle_tv music mystery reality_tv romance sci_fi_and_fantasy sports_movies_and_tv thrillers true_crime westerns award_winners_and_nominees mystery_tv cult_favorites foreign_films martial_arts art_house
based_on_true_events black_independent_cinema erotic_thrillers espanol stand_up_comedy faith k_drama tv_comedies tv_dramas lifestyle most_popular_horror 2000s_hits""".split()
TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|\bundefined\b|new Date\(("(?:[^"\\]|\\.)*")\)')


def inside(html, name):
    i = html.find("window." + name + "=")
    if i < 0:
        raise Fail("their page looks different")
    text = html[i + len(name) + 8:html.index("</script>", i)].strip().rstrip(";")
    return json.loads(TOKEN.sub(lambda m: m[1] or ("null" if m[0] == "undefined" else m[0]), text))


def tubi(s, old):
    found, episodes, known = {}, {}, old.get("tubi") or {}
    names = set(PAGES)
    try:
        names |= {n for n in re.findall(r"/category/([a-z0-9_]+)", s.get(build.TUBI + "/categories", plain=True)) if not re.search(r"^(?:creators|creatorverse|podcast|recommended|yule|leaving)", n)}
    except Fail as e:
        s.say(f"no list of categories ({e})")

    def listing(name):
        for i in (inside(s.get(build.TUBI + "/category/" + name, plain=True), "__data").get("video") or {}).get("byId", {}).values():
            show = i.get("type") == "s"
            if i.get("type") not in ("v", "s") or i.get("needs_login") and i.get("login_reason") not in (None, "", "UNKNOWN") or not show and (i.get("duration") or 0) < 1800:
                continue
            ref = "T:" + str(i["id"])
            if ref in found:
                continue
            art = (i.get("posterarts") or [""])[0]
            art = "t" + art.split("canvas-lb.tubitv.com/")[1] if "canvas-lb.tubitv.com/" in art else ""
            rating = ((i.get("ratings") or [{}])[0] or {}).get("value") or ""
            kinds = sorted((k for k in i.get("tags") or []), key=lambda k: FIRST.index(KIND[k.lower()]) if k.lower() in KIND else 99)
            year = number(i.get("year"))
            found[ref] = Title(i["title"], year, 0 if show else round(i["duration"] / 60), rating, art, ref, kinds, i.get("lang") == "Spanish" or name == "espanol", 24000 + max(0, year - 1960) * 150 + (15000 if name == "most_popular" else 0), i.get("description"), show)
    s.each(sorted(names), listing)
    build.some(found, "titles")
    checked = {}

    def check(t):
        i = t.refs[0][2:]
        was = known.get(i)
        if was and DAY - was[0] < 10 + int(i) % 6:
            checked[i] = was
            return
        try:
            html = s.get(build.TUBI + ("/series/" if t.show else "/movies/") + i, plain=True)
        except Fail as e:
            if e.code != 404:
                raise
            checked[i] = [DAY, 0]
            return
        plain = bool(re.search(r'"type":"hlsv\d+"', html))
        if not t.show or not plain:
            checked[i] = [DAY, int(plain)]
            return
        info, rows = None, []
        for q in inside(html, "__REACT_QUERY_STATE__")["queries"]:
            if q["queryKey"][0] == "seriesPaginationInfo":
                info = q["state"]["data"]
        titles = {k: (v.get("title") or "", v.get("duration") or 0, v.get("description") or "") for k, v in ((inside(html, "__data").get("video") or {}).get("byId") or {}).items()}
        for x in (info or {}).get("seasons") or []:
            for e in x["episodes"]:
                name, sec, about = titles.get(str(e["id"]), ("", 0, ""))
                rows.append([int(x["number"]) if str(x["number"]).isdigit() else 1, e["num"], re.sub(r"^S\d+:E\d+\s*-\s*", "", name), round(sec / 60), "T:" + str(e["id"]), about[:160]])
        checked[i] = [DAY, int(bool(rows)), rows]
    lost = {t.refs[0] for t in s.each(list(found.values()), check)}
    keep = []
    for ref, t in found.items():
        c = checked.get(ref[2:]) or (known.get(ref[2:]) if ref in lost else None)
        if not c or not c[1]:
            continue
        if t.show:
            episodes[ref] = c[2]
            t.minutes = len({r[0] for r in c[2]})
        keep.append(t)
    old["tubi"] = {**{k: v for k, v in known.items() if DAY - v[0] < 40}, **checked}
    s.say(f"{len(found) - len(keep)} of {len(found)} titles are copy-protected and stay out")
    return keep, episodes


# ---- together ----

def alike(t, u):
    """The same name: also the same title? A service often gives the year of its copy or of the last season, so the length counts more than the year."""
    exact = same(t.name) == same(u.name)
    if t.show:   # a remake with its own number of seasons, from the same service, stays apart
        return exact or not (t.year and u.year) or abs(t.year - u.year) < 3
    far, off = abs(t.year - u.year) if t.year and u.year else 0, abs(t.minutes - u.minutes)
    return off <= 2 or exact and (far < 2 or far <= 6 and off <= 6 or not (t.year and u.year) and off < 10)


def merge(lists):
    """Every title once."""
    by, out = {}, []
    for titles in lists:
        for t in sorted(titles, key=lambda t: -t.score):
            l = by.setdefault((same(t.name).replace(" ", ""), t.show), [])
            for u in l:
                if alike(t, u):
                    if t.refs[0][0] not in [r[0] for r in u.refs]:
                        u.refs.append(t.refs[0])
                    u.year, u.rating, u.poster, u.about = min(t.year or 9999, u.year or 9999) % 9999, u.rating or t.rating, u.poster or t.poster, u.about or t.about
                    u.spanish, u.score = u.spanish and t.spanish, max(u.score, t.score) + (5000 if t.refs[0][0] == "X" else 0)
                    break
            else:
                l.append(t)
                out.append(t)
    return out


def slug(name):
    return re.sub(r"[^a-z]+", "-", "".join(c for c in unicodedata.normalize("NFD", name.lower()) if not unicodedata.combining(c))).strip("-")


def main(folder):
    began, old = time.time(), {}
    if OLD:
        try:
            old = {"tubi": Service("", "Last time").get(OLD).get("tubi") or {}}
        except (Fail, AttributeError) as e:
            print("No memory of the last run:", e)
    kinds = [(Service("P", "Pluto"), pluto), (Service("X", "Plex"), plex), (Service("T", "Tubi"), tubi)]
    for s, _ in kinds:
        s.end = time.time() + 3000

    def run(k):
        s, ask = k
        try:
            return ask(s, old)
        except Fail as e:
            s.say(f"FAILED, {e}")
        except BAD_SHAPE as e:
            t = e.__traceback__
            while t.tb_next:
                t = t.tb_next
            s.say(f"FAILED, unexpected answer ({type(e).__name__}: {e}, line {t.tb_lineno})"[:200])
        return [], {}
    with ThreadPoolExecutor(3) as pool:
        answers = list(pool.map(run, kinds))
    for (s, _), (titles, _) in zip(kinds, answers):
        s.say(f"{sum(not t.show for t in titles)} movies, {sum(t.show for t in titles)} shows, {s.requests} requests")
    if not answers[0][0] or not any(a[0] for a in answers[1:]):
        print("Nothing published: too little answered, the last catalog stays")
        return 1
    episodes = {k: v for a in answers for k, v in a[1].items()}
    titles = merge([a[0] for a in answers])

    files, shards, find = {}, {}, []
    index = {"v": 1, "at": build.NOW * 1000, "m": [], "s": []}
    for show, letter, names in ((False, "m", MOVIES), (True, "s", SHOWS)):
        boxes = {n: [] for n in names}
        for t in titles:
            if t.show != show:
                continue
            if show:   # the episodes of all its places together, each once
                rows, web = {}, {}
                for r in t.refs:
                    for e in episodes.get(r) or []:
                        k = (e[0], e[1]) if e[1] else (e[0], same(e[2]))
                        rows.setdefault(k, e)
                        if e[4][0] == "X":   # the copy that a browser may play, for the Watch page
                            web.setdefault(k, e[4])
                if not rows:
                    continue
                seasons = {}
                for k, e in sorted(rows.items(), key=lambda x: (x[1][0], x[1][1])):
                    seasons.setdefault(e[0], []).append([e[1], e[2], e[3], e[4], re.sub(r"\s+", " ", e[5]).strip()[:160]] + ([web[k]] if web.get(k, e[4]) != e[4] else []))
                t.web = bool(web)
                t.minutes = len(seasons)
                shards.setdefault(zlib.crc32(t.refs[0].encode()) % SHARDS, {})[t.refs[0]] = [[n, l] for n, l in seasons.items()]
            boxes[category(t.kinds, t.spanish, t.year, show)].append(t)
        for n in names:
            l = sorted(boxes[n], key=lambda t: (-t.score, t.name))
            if not l:
                continue
            at = len(index[letter])
            for t in l:
                if not show:
                    t.web = any(r[0] == "X" for r in t.refs)
            index[letter].append([n, slug(n), len(l), sum(t.web for t in l)])
            files[f"{letter}-{slug(n)}.json"] = [[t.name, t.year, t.minutes, t.rating, t.poster, ";".join(t.refs)] for t in l]
            files[f"a-{letter}-{slug(n)}.json"] = {t.refs[0]: t.about for t in l if t.about}
            find += [[t.name, t.year, letter, at, t.refs[0]] + ([1] if t.web else []) for t in l]
    for n in range(SHARDS):
        files[f"e-{n}.json"] = shards.get(n, {})
    index["notes"] = NOTES
    files["find.json"], files["index.json"], files["memory.json"] = find, index, {"tubi": old.get("tubi") or {}}
    os.makedirs(folder, exist_ok=True)
    size = 0
    for name, j in files.items():
        body = json.dumps(j, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace")
        size += len(body)
        with open(os.path.join(folder, name), "wb") as f:
            f.write(body)
    print(f"{sum(x[2] for x in index['m'])} movies and {sum(x[2] for x in index['s'])} shows, each once, in {len(files)} files, {size:,} bytes, {time.time() - began:.0f} seconds")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("python movies.py <output folder>")
    code = 1
    try:
        code = main(sys.argv[1])
    finally:   # so that anybody can see how it went, also when nothing is published
        os.makedirs(sys.argv[1], exist_ok=True)
        error = sys.exc_info()[1]
        with open(os.path.join(sys.argv[1], "log.json"), "w") as f:
            json.dump({"at": build.NOW * 1000, "ok": code == 0, "notes": NOTES, "error": repr(error)[:500] if error else ""}, f)
    sys.exit(code)
