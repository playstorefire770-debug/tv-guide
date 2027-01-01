"""Makes the On Demand catalog: python movies.py <output folder>. Movies and shows of four services in one list, each title once.
Only titles that are openly playable are in it: what is copy-protected stays out. Uses build.py for its requests."""
import difflib, json, os, re, sys, threading, time, unicodedata, urllib.parse, urllib.request, uuid, zlib
from concurrent.futures import ThreadPoolExecutor
import build
from build import BAD_SHAPE, Fail, Service, NOTES, env

PLEX = env("MOVIES_PLEX", "https://vod.provider.plex.tv")
XUMO = env("MOVIES_XUMO", "https://valencia-app-mds.xumo.com")
XUMO_PAGE = env("MOVIES_XUMO_PAGE", "https://play.xumo.com")
CRAWL = int(env("MOVIES_CRAWL", "2100"))   # seconds for the long list of the third service: what a run doesn't manage, the next one does
OLD = env("MOVIES_OLD", "")
RETRY = float(env("MOVIES_RETRY", "1"))   # 0 in the test: no waiting
DAY = int(time.time() // 86400)
SHARDS, PARTS = 100, 12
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
KIND.update({"westerns": "Western", "documentaries": "Documentary", "docudrama": "Documentary", "wildlife": "Documentary", "paranormal & conspiracy": "Documentary", "animated": "Animation & Anime", "crime tv": "Crime", "crime drama": "Crime",
             "romantic comedy": "Romance", "comedy drama": "Comedy", "thriller & horror": "Horror", "auto moto": "Reality & Lifestyle", "home": "Reality & Lifestyle", "game shows": "Game & Talk Shows", "talk shows": "Game & Talk Shows", "películas en español": "En Español"})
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
    __slots__ = ("name", "year", "minutes", "rating", "poster", "refs", "kinds", "spanish", "score", "about", "show", "web", "unsure", "lang")

    def __init__(self, name, year, minutes, rating, poster, ref, kinds, spanish, score, about, show):
        self.name, self.year, self.minutes, self.rating, self.poster, self.refs = name.strip(), year, minutes, rating or "", poster, [ref]
        self.kinds, self.spanish, self.score, self.about, self.show = kinds, spanish, score, re.sub(r"\s+", " ", about or "").strip()[:320], show
        self.unsure = False
        self.lang = None                  # None: nobody says. "": English


LANGS = {"castilian": "Spanish", "mandarin": "Chinese", "cantonese": "Chinese", "tagalog": "Filipino", "creoles and pidgins": "Creole", "farsi": "Persian", "flemish": "Dutch", "greek": "Greek", "norwegian": "Norwegian", "panjabi": "Punjabi", "no linguistic content": "", "english": "", "undetermined": None, "multiple languages": None}


def language(text):
    """The language a title is in, as the third service names it: "French, English" is French, "Greek, Modern (1453-)" is Greek. English is "", unknown is None."""
    w = re.sub(r"\(.*?\)", "", str(text or "")).split(",")[0].split(";")[0].strip()
    w = re.sub(r"\s+(?:bokm.l|nynorsk|min nan|simplified|traditional|languages?)$", "", w, flags=re.I)
    if not re.fullmatch(r"[A-Za-z][A-Za-z -]{2,24}", w):
        return None
    return LANGS[w.lower()] if w.lower() in LANGS else w.title()


THIS_YEAR = time.gmtime(build.NOW).tm_year
AGAIN = [False]   # is there more of the long list to look at? Then the workflow starts the next run by itself


def number(v):
    m = re.match(r"\d{4}", str(v or ""))
    return int(m[0]) if m and 1890 < int(m[0]) < 2100 else 0


# ---- the first service ----

def first_year(name, slug, date):
    """Its dates are often a stand-in (19 February 2016, 1 January 1970) or a day too early. The year is also in the address of the title, and sometimes in its name."""
    n, a, date = re.search(r"\(((?:19|20)\d\d)\)$", name or ""), re.search(r"-((?:19|20)\d\d)-\d+-\d+", slug or ""), str(date or "")
    if n:
        return int(n[1]), True
    d = 0 if date[:10] in ("2016-02-19", "1970-01-01") else number(date) + ("-12-31T" in date and number(date) > 0)
    a = int(a[1]) if a else 0
    if a < 1910 or a > THIS_YEAR:
        a = 0
    if d > THIS_YEAR:
        d = THIS_YEAR if d == THIS_YEAR + 1 else 0
    agree = not (a and d) or abs(a - d) < 2
    return d or a if agree else min(a, d), agree


def pluto(s, old):
    def new_session():
        j = s.get(build.BOOT + "/v4/start?appName=web&appVersion=8.0.0&deviceVersion=120&deviceModel=web&deviceMake=chrome&deviceType=web"
                  "&clientModelNumber=1.0.0&serverSideAds=false&clientID=" + str(uuid.uuid4()))
        if build.region(j) not in ("", "US"):
            raise Fail(f"it answers for another country ({build.region(j)})")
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
                year, sure = first_year(i["name"], i.get("slug"), (i.get("clip") or {}).get("originalReleaseDate"))
                art = next((v["url"] for v in i.get("covers") or [] if v.get("aspectRatio") == "347:500" and v.get("url")), "")
                minutes = round((i.get("originalContentDuration") or i.get("duration") or 0) / 60000)
                if not show and minutes < 30:
                    continue
                found[ref] = Title(i["name"], year, len(i.get("seasonsNumbers") or []) if show else minutes, i.get("rating"),
                                   "p" + art.split("?")[0].replace("https://images.pluto.tv/", "") if art.startswith("https://images.pluto.tv/") else "", ref,
                                   [i.get("genre") or ""], spanish, 0, i.get("description") or i.get("summary"), show)
                found[ref].unsure = not sure
            if len(items) < 500:
                break
    s.each(list(enumerate(cats)), work)
    for ref, t in found.items():
        t.score = 30000 + lead[ref] * 2500 + max(0, t.year - 1960) * 150
    episodes = {}

    def season(t):
        rows, years = [], {}
        for x in s.ask("/v4/vod/series/" + t.refs[0][2:] + "/seasons?offset=1000&page=1").get("seasons") or []:
            for e in x.get("episodes") or []:
                y = first_year("", e.get("slug"), (e.get("clip") or {}).get("originalReleaseDate"))[0]
                if y:
                    years.setdefault(x.get("number") or e.get("season") or 1, []).append(y)
                if (e.get("stitched") or {}).get("path"):
                    rows.append([x.get("number") or e.get("season") or 1, e.get("number") or 0, e.get("name") or "", round((e.get("originalContentDuration") or e.get("duration") or 0) / 60000), "P:" + e["_id"], e.get("description") or ""])
        episodes[t.refs[0]] = rows
        if years and not t.year:   # a show is as old as its first episode
            t.year = min(years[min(years)])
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
            found[ref].lang = language(i.get("lang"))
    gone = []

    def category_page(name):              # a page that isn't there: some come and go with the season and the place. Asked again later, for now and then that answer is wrong
        try:
            listing(name)
        except Fail as e:
            if e.code != 404:
                raise
            gone.append(name)
    s.each(sorted(names), category_page)
    for wait in (20, 40):
        if gone and not s.stop:
            time.sleep(wait * RETRY)
            again, gone[:] = sorted(gone), []
            s.each(again, category_page)
    if gone:
        s.say(f"{len(gone)} of {len(names)} categories aren't there now: {', '.join(sorted(gone))}. Their titles come with the long list"[:900])
    build.some(found, "titles")
    listed = set(found)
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
    keep, more = [], tubi_more(s, old, listed, episodes)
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
    return keep + more, episodes


def tubi_more(s, old, listed, episodes):
    """All its other titles. Its sitemaps name them, and what they are is on the page of each: one request for each title, so this takes some runs. What was
    asked before is in the memory: {"M or S and the number": [day, open or not, minutes, year, rating, kinds, language, title, about, poster, (episodes)]}."""
    known, now, texts = old.get("more") or {}, {}, {}
    try:
        maps = re.findall(r"<loc>(https://[^<]+/sitemaps/(?:movies|tv-shows)-\d+\.xml)</loc>", s.get(build.TUBI + "/sitemap.xml", plain=True))
    except Fail as e:
        s.say(f"no long list ({e})")
        maps = []

    def read(url):
        page = s.get(build.TUBI + url[url.index("/sitemaps/"):], plain=True)
        for b in page.split("<url>")[1:]:
            i = re.search(r"/(movies|series|tv-shows)/(\d+)/", b)
            if i:
                now[("M" if i[1] == "movies" else "S") + i[2]] = 1
    failed = s.each(maps, read)
    if not maps or failed:   # an incomplete list may not throw anything out
        for k in known:
            now.setdefault(k, 1)
    todo = {"M": [], "S": []}
    for k in now:
        if "T:" + k[1:] in listed:
            continue
        c = known.get(k)
        if not c:
            todo[k[0]].append((0, k))
        elif DAY - c[0] >= (30 if c[1] else 45) + int(k[1:]) % 20:
            todo[k[0]].append((1, k))
    movies, shows = sorted(todo["M"], key=lambda x: x[0]), sorted(todo["S"], key=lambda x: x[0])
    line = []
    while movies or shows:   # five movies, then a show
        line += movies[:5] + shows[:1]
        del movies[:5], shows[:1]
    end, asked, lock = min(s.end - 60, time.time() + CRAWL), [0, 0], threading.Lock()

    def look(job):
        k = job[1]
        if time.time() > end or s.stop:
            return
        show = k[0] == "S"
        try:
            html = s.get(build.TUBI + ("/series/" if show else "/movies/") + k[1:], plain=True)
            by = (inside(html, "__data").get("video") or {}).get("byId") or {}
            i = by.get(k[1:]) or by.get("0" + k[1:]) or {}
            good = bool(re.search(r'"type":"hlsv\d+"', html)) and bool(i.get("title")) and not (i.get("needs_login") and i.get("login_reason") not in (None, "", "UNKNOWN"))
            rows = []
            if show and good:
                info = next((q["state"]["data"] for q in inside(html, "__REACT_QUERY_STATE__")["queries"] if q["queryKey"][0] == "seriesPaginationInfo"), None)
                for x in (info or {}).get("seasons") or []:
                    for e in x["episodes"]:
                        v = by.get(str(e["id"])) or {}
                        rows.append([int(x["number"]) if str(x["number"]).isdigit() else 1, e["num"], re.sub(r"^S\d+:E\d+\s*-\s*", "", v.get("title") or "")[:90], round((v.get("duration") or 0) / 60), "T:" + str(e["id"]), (v.get("description") or "")[:80]])
                good = bool(rows)
            elif not show:
                good = good and (i.get("duration") or 0) >= 2400
            if not good:
                c = [DAY, 0]
            else:
                art = (i.get("posterarts") or [""])[0]
                rating = ((i.get("ratings") or [{}])[0] or {}).get("value") or ""
                c = [DAY, 1, 0 if show else round(i["duration"] / 60), number(i.get("year")), rating, "|".join(i.get("tags") or []), i.get("lang") or "", i["title"], re.sub(r"\s+", " ", i.get("description") or "").strip()[:200],
                     "t" + art.split("canvas-lb.tubitv.com/")[1] if "canvas-lb.tubitv.com/" in art else ""] + ([rows] if show else [])
        except Fail as e:
            if e.code != 404:
                raise
            c = [DAY, 0]
        with lock:
            known[k] = c
            asked[0] += 1
            asked[1] += c[1]
    with ThreadPoolExecutor(20) as pool:
        def safe(job):
            try:
                look(job)
            except (Fail, *BAD_SHAPE):
                pass
        list(pool.map(safe, line))
    known = {k: v for k, v in known.items() if k in now}
    old["more"], out = known, []
    for k, c in known.items():
        if not c[1] or "T:" + k[1:] in listed:
            continue
        show, ref = k[0] == "S", "T:" + k[1:]
        kinds = sorted((x for x in c[5].split("|") if x), key=lambda x: FIRST.index(KIND[x.lower()]) if x.lower() in KIND else 99)
        # behind the titles of the other lists: many of these are small films
        out.append(Title(c[7], c[3], len({r[0] for r in c[10]}) if show else c[2], c[4], c[9], ref, kinds, c[6] == "Spanish", 1000 + max(0, c[3] - 1960) * 20 - (900 if c[6] not in ("English", "Spanish", "") else 0) + (200 if c[4] in ("PG", "PG-13", "R") else 0), c[8], show))
        out[-1].lang = language(c[6])
        if show:
            episodes[ref] = c[10]
    left = sum(k not in known for k in now if "T:" + k[1:] not in listed)
    AGAIN[0] = left > 0 and asked[0] >= 500   # one that hardly gets answers doesn't call the next
    s.say(f"long list: {len(now)} titles, {asked[0]} looked at in this run, {asked[1]} of those can be played, {left} still to look at")
    return out


# ---- the fourth service: its files have no ads in them ----

def xumo(s, old):
    was, found, rails = old.get("xumo") or {}, {}, {}
    known = {}
    for channel, show in (("99991334", False), ("9999699", True)):
        for c in s.get(f"{XUMO}/v2/channels/channel/{channel}/categories.json?f=asset.title")["categories"]:
            if c.get("hits"):
                rails[c["categoryId"]] = (c.get("title") or "", c["hits"], show)
    build.some(rails, "lists")
    lock = threading.Lock()

    def rail(job):
        name, start = job
        title, _, show = rails[name]
        for a in s.get(f"{XUMO}/v2/categories/category/{name}.json?hits=100&offset={start}&f=title").get("results") or []:
            if a.get("contentType") == ("SERIES" if show else "MOVIE") and re.fullmatch(r"XM0[0-9A-Z]{11}", a.get("id") or ""):
                with lock:
                    found.setdefault(a["id"], [show, set()])[1].add(title.strip())
    s.each([(n, i) for n, (_, hits, _) in rails.items() for i in range(0, hits, 100)], rail)
    build.some(found, "titles")
    code = lambda i: "M:" + i[3:].encode().hex()   # the TV and the page turn it back

    def asset(i, fields):
        return s.get(f"{XUMO}/v2/assets/asset/{i}.json?" + "&".join("f=" + f for f in fields.split()))

    def plays(a):
        return any(not q.get("drm") and ".m3u8" in (q.get("uri") or "") for p in a.get("providers") or [] for q in p.get("sources") or [])

    def look(i):
        c = was.get(i)
        if c and DAY - c[0] < 8 + zlib.crc32(i.encode()) % 6:
            known[i] = c
            return
        show, rows = found[i][0], []
        try:
            a = asset(i, "title providers runtime genres originalReleaseYear ratings descriptions")
            good = plays(a) and (a.get("runtime") or 0) >= 2400
            if show:
                html = s.get(f"{XUMO_PAGE}/tv-shows/{re.sub(r'[^a-z0-9]+', '-', a['title'].lower()).strip('-') or 'show'}/{i}", plain=True)
                e = json.loads(re.search(r'__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)[1])["props"]["pageProps"]["page"]["entity"]
                for q in e.get("seasons") or []:
                    for x in q.get("cards") or []:
                        if re.fullmatch(r"XM0[0-9A-Z]{11}", x.get("id") or ""):
                            n, k = str(x.get("season") or q["season"]["number"]), str(x.get("episode") or 0)
                            rows.append([int(n) if n.isdigit() else 1, int(k) if k.isdigit() else 0, x.get("title") or "", round((x.get("duration") or 0) / 60), code(x["id"]), (x.get("description") or "")[:160]])
                good = bool(rows) and all(plays(asset("XM0" + bytes.fromhex(r[4][2:]).decode(), "providers")) for r in (rows[0], rows[-1]))   # a lock is on a whole show
        except Fail as e:
            if e.code != 404:
                raise
            good = False
        if not good:
            known[i] = [DAY, 0]
            return
        rating = next((r["code"] for r in sorted(a.get("ratings") or [], key=lambda r: r.get("ratingsBody") != "MPAA") if r.get("ratingsBody") in ("MPAA", "V-Chip")), "")
        about = a.get("descriptions") or {}
        known[i] = [DAY, 1, round((a.get("runtime") or 0) / 60), number(a.get("originalReleaseYear")), rating, "|".join(g.get("value") or "" for g in a.get("genres") or []), a["title"], (about.get("medium") or about.get("large") or about.get("small") or "")[:320], rows]
    failed = s.each(sorted(found), look)
    for i in failed:
        if i in was:
            known[i] = was[i]
    old["xumo"], titles, episodes = known, [], {}
    for i, c in known.items():
        if not c[1]:
            continue
        show, names = found[i]
        kinds = [k for k in c[5].split("|") if k]
        kinds = sorted(kinds, key=lambda k: FIRST.index(KIND[k.lower()]) if k.lower() in KIND else 99) + sorted((n for n in names if n.lower() in KIND), key=lambda n: FIRST.index(KIND[n.lower()]))
        name = c[6].title() if c[6].isupper() and len(c[6]) > 4 else c[6]
        t = Title(name, c[3], len({r[0] for r in c[8]}) if show else c[2], c[4], "m" + i[3:], code(i), kinds, "Películas en Español" in names, 14000 + max(0, c[3] - 1960) * 100 + (12000 if "Most Popular" in names else 0), c[7], show)
        titles.append(t)
        if show:
            episodes[t.refs[0]] = c[8]
    s.say(f"{sum(not c[1] for c in known.values())} of {len(found)} titles are copy-protected or short and stay out")
    return titles, episodes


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
                    u.lang = u.lang if u.lang is not None else t.lang
                    u.spanish, u.score = u.spanish and t.spanish, max(u.score, t.score) + (5000 if t.refs[0][0] == "X" else 0)
                    break
            else:
                l.append(t)
                out.append(t)
    return out


# ---- the years that are missing: first the second service's big list of titles, then Wikidata, which is free for everyone ----

WIKI = env("MOVIES_WIKI", "https://query.wikidata.org/sparql")
SMALL = re.compile(r"(?<=\s)(a|an|the|of|in|on|and|to|for|with|at|by|or|from)(?=\s)", re.I)


def spellings(name):
    n = re.sub(r"\s*\([^)]*\)", "", name).strip() or name
    n = re.sub(r"^(.*), (The|A|An)$", r"\2 \1", n)
    return {n, SMALL.sub(lambda m: m[0].lower(), n), n[0] + n[1:].lower()}


def pick(t, found):
    """found: [(year, minutes, how well known)]. Remakes have the same name, so a movie also has to be as long; of the shows it's the one that is much better known."""
    if t.show:
        l = sorted(set(found), key=lambda x: -x[2])
        return l[0][0] if l and (len(l) == 1 or l[0][2] >= 2 * l[1][2] or l[0][0] == l[1][0]) else 0
    close = sorted((abs(m - t.minutes), -k, y) for y, m, k in found if m and abs(m - t.minutes) <= 8)
    if close and (close[0][0] <= 4 or not t.unsure):
        return close[0][2]
    if t.unsure:   # it has a year, so only a sure answer counts
        return 0
    return found[0][0] if len({y for y, _, _ in found}) == 1 and (abs(found[0][1] - t.minutes) <= 15 if found[0][1] else found[0][0] >= 1950) else 0


DISCOVER = env("MOVIES_DISCOVER", "https://discover.provider.plex.tv")


def parts(name):
    """The numbers in a name, so that a sequel is not taken for the first one."""
    return sorted(re.findall(r"\b(?:\d+|[ivx]+|one|two|three|four|part)\b", name.lower()))


def tail(name):
    return same(name.split(":", 1)[1]) if ":" in name else ""


def near(t, hits):
    """hits: [(name, year, minutes)] in the order of the search. The name has to be the same, or nearly the same with the same length."""
    me, best = same(t.name).replace(" ", ""), []
    for at, (name, y, m) in enumerate(hits):
        if not 1890 < y <= THIS_YEAR:
            continue
        it, off = same(name).replace(" ", ""), abs(m - t.minutes) if m and not t.show else 99
        if it == me:
            if t.show:
                best.append((0, at, y))
            elif off <= 8 and (off <= 4 or not t.unsure):
                best.append((off, at, y))
        elif not t.show and off <= 2 and (parts(t.name) == parts(name) or tail(t.name) and tail(t.name) == tail(name)) and difflib.SequenceMatcher(None, me, it).ratio() >= .86:
            best.append((20 + off, at, y))
    return min(best)[2] if best and not (t.show and len({b[2] for b in best}) > 1) else 0


def discover(ask, known):
    """One question for each title."""
    me = str(uuid.uuid4())
    head = {"Accept": "application/json", "X-Plex-Client-Identifier": me, "X-Plex-Product": "Plex Mediaverse", "User-Agent": build.AGENT}
    with urllib.request.urlopen(urllib.request.Request(build.PLEX_USER + "/api/v2/users/anonymous", b"", head), timeout=30) as f:
        head["X-Plex-Token"] = json.load(f)["authToken"]
    lock, failed, end = threading.Lock(), [0], time.time() + 900

    def one(t):
        if failed[0] > 12 or time.time() > end:
            return
        name = re.sub(r"^(.*), (The|A|An)$", r"\2 \1", re.sub(r"\s*\([^)]*\)", "", t.name).strip() or t.name)
        q = urllib.parse.urlencode({"query": name, "limit": 10, "searchTypes": "tv" if t.show else "movies", "searchProviders": "discover", "includeMetadata": 1})
        try:
            with urllib.request.urlopen(urllib.request.Request(DISCOVER + "/library/search?" + q, headers=head), timeout=30) as f:
                l = [x.get("Metadata") or {} for g in json.load(f)["MediaContainer"].get("SearchResults") or [] for x in g.get("SearchResult") or []]
            y = near(t, [(x.get("title") or "", number(x.get("year")), round((x.get("duration") or 0) / 60000)) for x in l])
            with lock:
                known[t.refs[0]] = [y, DAY]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            with lock:
                failed[0] += 1
                if failed[0] < 4:
                    print("Years, title list:", type(e).__name__, e)
        time.sleep(.3)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(one, ask))


def years(titles, known):
    """known: what was asked before, {title: [year or 0, day]}. Nothing here may stop the run."""
    want = [t for t in titles if not t.year or t.unsure and len(t.refs) == 1]
    ask = [t for t in want if t.refs[0] not in known or not known[t.refs[0]][0] and DAY - known[t.refs[0]][1] > 30]
    failed = 0
    try:
        if ask:
            discover(ask, known)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print("Years, title list:", type(e).__name__, e)
    first = sum(bool((known.get(t.refs[0]) or [0])[0]) for t in ask)
    for show in (False, True):
        l = [t for t in ask if t.show == show and not (known.get(t.refs[0]) or [0])[0]]
        for i in range(0, len(l), 40):
            part = l[i:i + 40]
            names = {n: None for t in part for n in spellings(t.name)}
            q = ("SELECT ?l ?i (MIN(YEAR(?d)) AS ?y) (SAMPLE(?m) AS ?min) (SAMPLE(?s) AS ?k) WHERE { VALUES ?l { "
                 + " ".join(f"{json.dumps(n, ensure_ascii=False)}@{g}" for n in names for g in ("en", "es", "mul"))
                 + ' } ?i rdfs:label|skos:altLabel ?l ; wdt:P345 ?t . FILTER(STRSTARTS(?t, "tt")) ?i ' + ("wdt:P580" if show else "wdt:P577")
                 + " ?d . OPTIONAL { ?i wdt:P2047 ?m } ?i wikibase:sitelinks ?s . MINUS { ?i wdt:P31 wd:Q21191270 } } GROUP BY ?l ?i")
            try:
                a = urllib.request.Request(WIKI, urllib.parse.urlencode({"query": q}).encode(), {"Accept": "application/sparql-results+json", "User-Agent": "tv-guide-catalog/1.0 (github.com/" + env("GITHUB_REPOSITORY", "tv-guide") + ")"})
                with urllib.request.urlopen(a, timeout=70) as f:
                    rows = json.load(f)["results"]["bindings"]
                by = {}
                for b in rows:
                    y = number(b.get("y", {}).get("value"))
                    if 0 < y <= THIS_YEAR:
                        by.setdefault(b["l"]["value"], {})[b["i"]["value"]] = (y, round(float(b.get("min", {}).get("value") or 0)), int(b["k"]["value"]))
                for t in part:
                    found = {}
                    for n in spellings(t.name):
                        found.update(by.get(n) or {})
                    known[t.refs[0]] = [pick(t, list(found.values())), DAY]
            except (OSError, ValueError, KeyError, TypeError) as e:
                failed += 1
                print("Years:", type(e).__name__, e)
                if failed > 2:
                    break
            time.sleep(1)
    got = 0
    for t in want:
        y = (known.get(t.refs[0]) or [0])[0]
        if y:
            t.year, got = y, got + 1
    left = sum(not t.year for t in titles)
    NOTES.append(f"Years: {got} of {len(want)} missing or doubtful ones found ({first} new in the title list), {left} titles still without")
    keep = {t.refs[0] for t in want}
    return {k: v for k, v in known.items() if k in keep}


def slug(name):
    return re.sub(r"[^a-z]+", "-", "".join(c for c in unicodedata.normalize("NFD", name.lower()) if not unicodedata.combining(c))).strip("-")


def main(folder):
    began, old = time.time(), {}
    place = build.away()
    if place:                             # its lists would have other titles, and they don't play at home. The next run gets another computer
        NOTES.append(f"Asked from another country: {place}. The last catalog stays")
        print(NOTES[-1])
        AGAIN[0] = env("GITHUB_EVENT_NAME", "") != "workflow_dispatch"   # once more right away, but only once
        return 0
    if OLD:
        try:
            last = Service("", "Last time").get(OLD + f"?{int(time.time())}")
            old = {k: last.get(k) or {} for k in ("tubi", "years", "xumo")}
            old["more"] = {}
            for n in range(last.get("parts") or 0):   # the long list is too long for one file
                old["more"].update(Service("", "Last time").get(OLD.replace("memory.json", f"more-{n}.json?{int(time.time())}")))
        except (Fail, AttributeError) as e:
            print("No memory of the last run:", e)
            if "more" in old or not (isinstance(e, Fail) and e.code == 404):   # it is there, but didn't come whole: rather no new catalog than a smaller one
                return 1
    kinds = [(Service("P", "Pluto"), pluto), (Service("X", "Plex"), plex), (Service("T", "Tubi"), tubi), (Service("M", "Xumo"), xumo)]
    for s, _ in kinds:
        s.end = time.time() + (3000 if s.key != "T" else 3000 + CRAWL)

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
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(run, kinds))
    for (s, _), (titles, _) in zip(kinds, answers):
        s.say(f"{sum(not t.show for t in titles)} movies, {sum(t.show for t in titles)} shows, {s.requests} requests")
    if not answers[0][0] or not any(a[0] for a in answers[1:]):
        print("Nothing published: too little answered, the last catalog stays")
        return 1
    for (s, _), (titles, _) in zip(kinds, answers):   # the two big ones: without them most of the catalog would be gone until the next run
        if s.key in "XT" and not titles:
            print("Nothing published:", s.name, "didn't answer, the last catalog stays")
            return 1
    episodes = {k: v for a in answers for k, v in a[1].items()}
    titles = merge([a[0] for a in answers])
    known = years(titles, old.get("years") or {})

    files, shards, find = {}, {}, []
    index = {"v": 1, "at": build.NOW * 1000, "m": [], "s": []}
    for show, letter, names in ((False, "m", MOVIES), (True, "s", SHOWS)):
        boxes, tongues = {n: [] for n in names}, {}
        for t in titles:
            if t.show != show or show and re.search(r"[-–:]\s*trailers?\s*$", t.name, re.I):   # trailers that are listed as shows
                continue
            if show:   # the episodes of all its places together, each once
                rows, web = {}, {}
                for r in t.refs:
                    for e in episodes.get(r) or []:
                        k = (e[0], e[1]) if e[1] else (e[0], same(e[2]))
                        rows.setdefault(k, e)
                        if e[4][0] in "XM":   # the copy that a browser may play, for the Watch page
                            web.setdefault(k, e[4])
                if not rows:
                    continue
                seasons = {}
                for k, e in sorted(rows.items(), key=lambda x: (x[1][0], x[1][1])):
                    seasons.setdefault(e[0], []).append([e[1], e[2], e[3], e[4], re.sub(r"\s+", " ", e[5]).strip()[:160]] + ([web[k]] if web.get(k, e[4]) != e[4] else []))
                t.web = bool(web)
                t.minutes = len(seasons)
                shards.setdefault(zlib.crc32(t.refs[0].encode()) % SHARDS, {})[t.refs[0]] = [[n, l] for n, l in seasons.items()]
            if t.lang is None and t.spanish:
                t.lang = "Spanish"
            boxes[category(t.kinds, t.spanish, t.year, show)].append(t)
        for n in names:
            l = sorted(boxes[n], key=lambda t: (-t.score, t.name))
            if not l:
                continue
            at = len(index[letter])
            for t in l:
                if not show:
                    t.web = any(r[0] in "XM" for r in t.refs)
            index[letter].append([n, slug(n), len(l), sum(t.web for t in l)])
            row = lambda t: [t.name, t.year, t.minutes, t.rating, t.poster, ";".join(t.refs)] + ([t.lang] if t.lang else [])   # the language only when it isn't English
            files[f"{letter}-{slug(n)}.json"] = [row(t) for t in l]
            for t in l:
                if t.lang:
                    tongues.setdefault(t.lang, []).append((t, row(t) + [at]))
            files[f"a-{letter}-{slug(n)}.json"] = {t.refs[0]: t.about for t in l if t.about}
            find += [[t.name, t.year, letter, at, t.refs[0]] + ([1] if t.web else []) for t in l]
        # one list for each language, all categories in it: the last number of a row says which. Those with a few titles only go together
        few = [n for n, l in tongues.items() if len(l) < 15]
        other = [x for n in few for x in tongues.pop(n)]
        index["l" + letter] = []
        for n, l in sorted(tongues.items(), key=lambda x: -len(x[1])) + ([("Other languages", other)] if other else []):
            l.sort(key=lambda x: (-x[0].score, x[0].name))
            index["l" + letter].append([n, slug(n), len(l)])
            files[f"{letter}-l-{slug(n)}.json"] = [row for _, row in l]
    index["eps"] = sum(len(l) for s in shards.values() for show in s.values() for _, l in show)
    for n in range(SHARDS):
        files[f"e-{n}.json"] = shards.get(n, {})
    index["notes"] = NOTES
    files["find.json"], files["index.json"], files["memory.json"] = find, index, {"tubi": old.get("tubi") or {}, "xumo": old.get("xumo") or {}, "years": known, "parts": PARTS}
    for n in range(PARTS):
        files[f"more-{n}.json"] = {k: v for k, v in (old.get("more") or {}).items() if int(k[1:]) % PARTS == n}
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
            json.dump({"at": build.NOW * 1000, "ok": code == 0, "again": code == 0 and AGAIN[0], "notes": NOTES, "error": repr(error)[:500] if error else ""}, f)
    sys.exit(code)
