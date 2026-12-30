#!/usr/bin/env python3
"""The names of all streamers in the clip database, in one tiny file: streamers.json. The remote, the website and the TV read that one, so nobody has to
open the database itself any more. memory.json holds what each database file says, so every file is only read once.
    python streamers.py <folder with the last files> <output folder>      nothing is written when there is nothing new"""
import gzip, json, os, re, sqlite3, sys, tempfile, time, urllib.request
BASE = os.environ.get("KICKLOG", "https://huggingface.co/datasets/kickdatabase/kicklog/resolve/main/")
GOOD = re.compile(r"[a-z0-9_-]{1,40}")


def get(path):
    for n in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(BASE + path, headers={"User-Agent": "stream-remote-robot"}), timeout=60) as r:
                return r.read()
        except Exception as e:
            print(path, e); time.sleep(3 * (n + 1))
    sys.exit("The database can't be reached. The last list stays.")


def read(path):
    with tempfile.TemporaryDirectory() as t:
        f = os.path.join(t, "x.db")
        with open(f, "wb") as o: o.write(gzip.decompress(get(path)))
        c = sqlite3.connect(f); have = {r[0] for r in c.execute("select name from sqlite_master where type='table'")}
        ask = lambda table, use: sorted({n for r in c.execute(f"select * from {table}") for n in use(r) if GOOD.fullmatch(n)}) if table in have else []
        try: return {"add": ask("streamers", lambda r: [str(r[0]).lower()]), "gone": ask("_del", lambda r: [str(r[1]).lower()] if r[0] in ("slug", "streamers") else [])}
        finally: c.close()


def load(folder, name):
    try:
        with open(os.path.join(folder, name), encoding="utf-8") as f: return json.load(f)
    except (OSError, ValueError): return {}


def main(old, out):
    was, memory, index = load(old, "streamers.json"), load(old, "memory.json"), json.loads(get("kicklog.json")); known = {}
    for p in index["pieces"]:
        if not re.fullmatch(r"[\w.-]+", p["file"]): sys.exit("unknown format")
        known[p["sha256"]] = memory.get(p["sha256"]) or read("data/" + p["file"])
    seen, names = set(), set()
    for p in sorted(index["pieces"], key=lambda p: -p["last"]):      # newest first: the last word about a name counts
        k = known[p["sha256"]]; names |= set(k["add"]) - seen; seen |= set(k["add"]) | set(k["gone"])
    if not names: sys.exit("No names at all. The last list stays.")
    names, now = sorted(names), int(time.time() * 1000)
    print(len(names), "streamers,", len(index["pieces"]), "database files,", sum(s not in memory for s in known), "of them new")
    if names == was.get("names") and known.keys() == memory.keys() and now - was.get("at", 0) < 6 * 3600000: return print("Nothing new.")
    os.makedirs(out, exist_ok=True)
    for f, d in (("streamers.json", {"at": now, "names": names}), ("memory.json", known)):
        with open(os.path.join(out, f), "w", encoding="utf-8") as o: json.dump(d, o, separators=(",", ":"))


main(*sys.argv[1:3])
