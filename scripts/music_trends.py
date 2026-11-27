"""Live trend data for the music library: what comic edits use now, and what is popular.

    python scripts/music_trends.py charts            # YouTube Music charts + views per library track
    python scripts/music_trends.py tiktok            # comic/BL edits on TikTok + sound use counts (project Edge)
    python scripts/music_trends.py report            # combine -> trends.json + candidates list
    python scripts/music_trends.py add MUSIC_ID --moods sad,emotional   # register a candidate sound
    python scripts/music_trends.py all               # charts + tiktok + report

Why (the operator, 2026-11-23): tracks were chosen for variety, and some are
rarely used in short comic edits even when popular. Three live signals now
feed ``comic/video/mood.py`` (the ``trend`` bonus of ``fit``):

1. **Comic edits on TikTok** -- the strongest: the posts of comic / BL edit
   tags and channels (``EDIT_TAGS``, ``EDIT_USERS``), read from the pages the
   operator's logged-in project Edge loads (CDP 9223, the same reading as
   ``ref_fetch.py``; metadata only, no video downloads). Every post is kept
   once in ``workspace/_references/trends/edits.jsonl`` with its sound, plays
   and date, so the ledger grows run by run and recent use weighs most.
2. **How many TikTok videos use a sound** -- each library sound's TikTok music
   page (its ``videoCount``), snapshotted per run, so growth between runs
   shows a sound that is rising.
3. **YouTube Music** (``ytmusicapi``, no login) -- the chart playlists of VN,
   KR, US, JP and global, and each library song's view count.

``report`` writes ``assets/music/.analysis/trends.json`` (per track: the
signals and a 0..1 ``score``) and ``workspace/_logs/music_candidates.md`` --
sounds that comic edits use and the library lacks. Their audio is saved
during the TikTok run (``workspace/_references/sounds``), so ``add`` can
register one with its moods.

Only public pages a normal logged-in browser is served are read; nothing is
posted, liked or followed. Run it every week or two -- before a video batch.
"""

from __future__ import annotations

import argparse
import ast
import datetime as dt
import json
import math
import re
import sys
import time
import unicodedata
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from comic.console import setup_console  # noqa: E402

TRENDS = ROOT / "workspace" / "_references" / "trends"
SOUNDS = ROOT / "workspace" / "_references" / "sounds"
LEDGER = TRENDS / "edits.jsonl"
OUT = ROOT / "assets" / "music" / ".analysis" / "trends.json"
CANDIDATES = ROOT / "workspace" / "_logs" / "music_candidates.md"

#: Comic / BL edit tags (Vietnamese and international) and channels whose
#: posts say what this kind of video uses.
EDIT_TAGS = ["blmanhwa", "manhwabl", "danmei", "bledit", "truyentranhdammy", "dammy", "manhwaedit",
             "mangaedit", "reviewtruyen", "truyentranh", "boylove", "webtoonedit"]
EDIT_USERS = ["baoboidz", "jaeha_bl", "muoivungvietnam"]
#: A post must look like a comic edit (its caption), as tag pages fall back to the feed.
ON_TOPIC = re.compile(r"#?(bl|manhwa|manhua|manga|danmei|đammỹ|dammy|đam mỹ|yaoi|webtoon|boylove|truyện|truyen|"
                      r"comic|edit)", re.I)
GENERIC = re.compile(r"original sound|âm thanh gốc|nhạc nền|son original|sonido original|オリジナル楽曲|原声|오리지널|suara asli", re.I)
CHART_COUNTRIES = ["VN", "KR", "US", "JP", "ZZ"]
#: How fast an edit's weight fades with age (days).
HALF_LIFE_DAYS = 45.0


def today() -> str:
    return dt.date.today().isoformat()


def norm(text: str) -> str:
    """Comparable title: no accents, case, brackets, feat. parts or punctuation."""
    t = (text or "").replace("Đ", "D").replace("đ", "d")          # no decomposition: NFKD would drop it
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\(.*?\)|\[.*?\]|feat\.?.*|ft\..*", " ", t)
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def music_id(track) -> str | None:
    m = re.search(r"(\d{12,})", track.source or "")
    return m.group(1) if m else None


# -- YouTube Music ---------------------------------------------------------------

def _views(text) -> int | None:
    if not text:
        return None
    m = re.match(r"([\d.,]+)\s*([KMB]?)", str(text).replace(",", ""))
    if not m:
        return None
    return int(float(m.group(1)) * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[m.group(2)])


def charts() -> None:
    from ytmusicapi import YTMusic

    from comic.video import music as M

    yt = YTMusic(language="en")
    ranks: list[dict] = []
    for country in CHART_COUNTRIES:
        try:
            c = yt.get_charts(country=country)
        except Exception as exc:  # noqa: BLE001 - one country failing must not stop the rest
            print(f"x charts {country}: {exc}")
            continue
        for chart in (c.get("videos") or {}).get("items", []) if isinstance(c.get("videos"), dict) else c.get("videos") or []:
            pid = chart.get("playlistId")
            if not pid:
                continue
            try:
                pl = yt.get_playlist(pid, limit=100)
            except Exception as exc:  # noqa: BLE001
                print(f"x playlist {chart.get('title')}: {exc}")
                continue
            for i, tr in enumerate(pl.get("tracks") or [], 1):
                ranks.append({"country": country, "chart": chart.get("title"), "rank": i, "title": tr.get("title"),
                              "artist": ", ".join(a["name"] for a in tr.get("artists") or [])})
            print(f"+ {country} {chart.get('title')}: {len(pl.get('tracks') or [])} tracks")
            time.sleep(0.5)
    views: dict[str, int] = {}
    for t in M.library().values():
        if not t.title or GENERIC.search(t.title):
            continue
        try:
            r = yt.search(f"{t.title} {t.artist}".strip(), filter="songs", limit=3)
        except Exception:  # noqa: BLE001
            continue
        for hit in r[:3]:
            if norm(hit.get("title", "")) == norm(t.title) or norm(t.title) in norm(hit.get("title", "")):
                v = _views(hit.get("views"))
                if v:
                    views[t.id] = v
                break
        time.sleep(0.3)
    TRENDS.mkdir(parents=True, exist_ok=True)
    (TRENDS / f"charts_{today()}.json").write_text(json.dumps({"ranks": ranks, "views": views}, ensure_ascii=False,
                                                              indent=0), encoding="utf-8")
    print(f"charts: {len(ranks)} chart entries, views for {len(views)} library tracks")


# -- TikTok ------------------------------------------------------------------------

def _browser():
    """The project Edge on 9223 -- started (and later closed) here if it is not running."""
    from comic.browser.chrome import debug_target, launch

    started = None
    if not debug_target(9223):
        started = launch(port=9223, edge=True)
        for _ in range(30):
            if debug_target(9223):
                break
            time.sleep(1)
    return started


def _item(it: dict, source: str) -> dict:
    mu = it.get("music") or {}
    st = it.get("stats") or {}
    return {"id": str(it.get("id")), "source": source, "author": (it.get("author") or {}).get("uniqueId"),
            "created": int(it.get("createTime") or 0), "desc": (it.get("desc") or "")[:300],
            "plays": int(st.get("playCount") or 0), "likes": int(st.get("diggCount") or 0),
            "music_id": str(mu.get("id") or ""), "music": mu.get("title"), "music_author": mu.get("authorName"),
            "original": bool(mu.get("original")), "music_url": mu.get("playUrl"), "seen": today()}


def _music_page(page, mid: str) -> int | None:
    """The number of TikTok videos using sound ``mid``: from the music-detail
    request its page makes (``stats.videoCount``), else the count the page
    shows ("409.6K video")."""
    found: list[int] = []

    def walk(o):
        if isinstance(o, dict):
            v = o.get("videoCount")
            if isinstance(v, int) or (isinstance(v, str) and v.isdigit()):
                found.append(int(v))
            for x in o.values():
                walk(x)
        elif isinstance(o, list):
            for x in o:
                walk(x)

    def on_response(resp):
        if "/api/music/detail/" in resp.url:
            try:
                walk(resp.json())
            except Exception:  # noqa: BLE001 - not JSON
                pass

    page.on("response", on_response)
    try:
        page.goto(f"https://www.tiktok.com/music/x-{mid}", wait_until="domcontentloaded", timeout=60000)
        time.sleep(5)
        if not found:
            text = page.evaluate("() => document.body.innerText.slice(0, 3000)")
            m = re.search(r"([\d.,]+)\s*([KMB]?)\s*videos?(?![a-z])", text, re.I)
            if m:
                found.append(_views(m.group(1) + m.group(2).upper()) or 0)
    finally:
        page.remove_listener("response", on_response)
    return max(found) if found else None


def tiktok(scrolls: int, sound_pages: bool) -> None:
    from playwright.sync_api import sync_playwright
    from ref_fetch import collect

    from comic.video import music as M

    TRENDS.mkdir(parents=True, exist_ok=True)
    seen = set()
    if LEDGER.exists():
        for line in LEDGER.read_text(encoding="utf-8").splitlines():
            try:
                seen.add(json.loads(line)["id"])
            except (ValueError, KeyError):
                continue
    known = {music_id(t) for t in M.library().values()} - {None}
    started = _browser()
    new = 0
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp("http://127.0.0.1:9223")
            ctx = browser.contexts[0]
            page = ctx.new_page()
            try:
                targets = [(f"https://www.tiktok.com/tag/{quote(t)}?lang=vi-VN", f"tag:{t}") for t in EDIT_TAGS]
                targets += [(f"https://www.tiktok.com/@{u}?lang=vi-VN", f"user:{u}") for u in EDIT_USERS]
                with LEDGER.open("a", encoding="utf-8") as led:
                    for url, source in targets:
                        try:
                            items = collect(page, url, scrolls)
                        except Exception as exc:  # noqa: BLE001 - a page that fails is skipped
                            print(f"x {source}: {exc}")
                            continue
                        kept = 0
                        for it in items:
                            if source.startswith("tag:") and not ON_TOPIC.search(it.get("desc") or ""):
                                continue
                            rec = _item(it, source)
                            if rec["id"] in seen or not rec["music_id"]:
                                continue
                            seen.add(rec["id"])
                            led.write(json.dumps(rec, ensure_ascii=False) + "\n")
                            kept += 1
                            # Keep the audio of a sound the library lacks while its URL
                            # is fresh (for ``add``); a download that fails is skipped.
                            snd = SOUNDS / f"{rec['music_id']}.mp3"
                            if rec["music_url"] and not snd.exists() and rec["music_id"] not in known:
                                try:
                                    r = ctx.request.get(rec["music_url"], headers={"Referer": "https://www.tiktok.com/"},
                                                        timeout=60000)
                                except Exception:  # noqa: BLE001 - CDN aborted: no audio, the record stays
                                    r = None
                                if r is not None and r.status in (200, 206) and len(r.body()) > 20000:
                                    SOUNDS.mkdir(parents=True, exist_ok=True)
                                    snd.write_bytes(r.body())
                                    (SOUNDS / f"{rec['music_id']}.json").write_text(json.dumps(
                                        {"id": rec["music_id"], "title": rec["music"], "author": rec["music_author"],
                                         "original": rec["original"], "used_by": rec["id"]}, ensure_ascii=False,
                                        indent=1), encoding="utf-8")
                        new += kept
                        print(f"+ {source}: {len(items)} posts, {kept} new comic edits", flush=True)
                        time.sleep(2)
                if sound_pages:
                    counts = {}
                    for t in M.library().values():
                        mid = music_id(t)
                        if not mid:
                            continue
                        try:
                            n = _music_page(page, mid)
                        except Exception:  # noqa: BLE001
                            n = None
                        if n is not None:
                            counts[t.id] = n
                        time.sleep(1.5)
                    (TRENDS / f"sounds_{today()}.json").write_text(json.dumps(counts, indent=0), encoding="utf-8")
                    print(f"sound pages: video counts for {len(counts)} library sounds")
            finally:
                page.close()
    finally:
        if started is not None:
            started.terminate()                  # we opened it; nothing left running
    print(f"tiktok: {new} new comic edits in the ledger")


# -- report --------------------------------------------------------------------------

def _latest(prefix: str, n: int = 1) -> list[Path]:
    return sorted(TRENDS.glob(f"{prefix}_*.json"))[-n:]


def report() -> dict:
    from comic.video import music as M

    lib = M.library()
    by_mid = {music_id(t): t for t in lib.values() if music_id(t)}
    by_title = {norm(t.title): t for t in lib.values() if t.title and not GENERIC.search(t.title)}
    now = time.time()
    edits: dict[str, dict] = {}
    ledger_ids: set[str] = set()
    if LEDGER.exists():
        for line in LEDGER.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            ledger_ids.add(r["id"])
            age = max(0.0, (now - (r.get("created") or now)) / 86400)
            w = math.exp(-age * math.log(2) / HALF_LIFE_DAYS) * (0.5 + 0.5 * min(1.0, math.log10(r["plays"] + 1) / 7))
            e = edits.setdefault(r["music_id"], {"edits": 0, "plays": 0, "weight": 0.0, "title": r.get("music"),
                                                 "author": r.get("music_author"), "original": r.get("original"),
                                                 "last": 0})
            e["edits"] += 1
            e["plays"] += r["plays"]
            e["weight"] += w
            e["last"] = max(e["last"], r.get("created") or 0)
    # Older references (ref_fetch) count too.
    for f in (ROOT / "workspace" / "_references" / "tiktok").glob("*/*.json"):
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
            st = j.get("stats") or {}
            st = ast.literal_eval(st) if isinstance(st, str) else st
            plays = int(st.get("playCount", 0))
        except (OSError, ValueError, SyntaxError, AttributeError):
            continue
        mid = str(j.get("music_id") or "")
        if mid and j.get("id") and str(j["id"]) not in ledger_ids:
            e = edits.setdefault(mid, {"edits": 0, "plays": 0, "weight": 0.0, "title": j.get("music"),
                                       "author": j.get("music_author"), "original": j.get("original_sound") == "True",
                                       "last": 0})
            e["edits"] += 1
            e["plays"] += plays
            e["weight"] += 0.5 * (0.5 + 0.5 * min(1.0, math.log10(plays + 1) / 7))   # date unknown: half weight
    top_w = max((e["weight"] for e in edits.values()), default=1.0) or 1.0

    sounds = [json.loads(p.read_text(encoding="utf-8")) for p in _latest("sounds", 2)]
    charts_files = _latest("charts")
    chart = json.loads(charts_files[0].read_text(encoding="utf-8")) if charts_files else {"ranks": [], "views": {}}
    best_rank: dict[str, int] = {}
    for r in chart["ranks"]:
        t = by_title.get(norm(r["title"]))
        if t is not None:
            best_rank[t.id] = min(best_rank.get(t.id, 999), r["rank"])

    out = {}
    for t in lib.values():
        mid = music_id(t)
        sig = {}
        e = edits.get(mid) if mid else None
        if e:
            sig["comic_edits"], sig["comic_plays"] = e["edits"], e["plays"]
            sig["comic"] = round(e["weight"] / top_w, 3)
        if sounds and t.id in sounds[-1]:
            n = sounds[-1][t.id]
            sig["tiktok_videos"] = n
            sig["tiktok"] = round(min(1.0, math.log10(n + 1) / 7), 3)
            if len(sounds) == 2 and t.id in sounds[0] and sounds[0][t.id]:
                sig["tiktok_growth"] = round(n / sounds[0][t.id] - 1, 3)
        if t.id in best_rank:
            sig["chart_rank"] = best_rank[t.id]
            sig["chart"] = round(max(0.0, 1 - (best_rank[t.id] - 1) / 100), 3)
        if t.id in chart.get("views", {}):
            sig["yt_views"] = chart["views"][t.id]
            sig["views"] = round(min(1.0, math.log10(chart["views"][t.id] + 1) / 10), 3)
        parts = [(0.45, sig.get("comic")), (0.25, sig.get("tiktok")), (0.15, sig.get("chart")), (0.15, sig.get("views"))]
        have = [(w, v) for w, v in parts if v is not None]
        # A missing signal counts as 0 for comic use (no comic edit seen), and is
        # left out for the others (not measured).
        if sig.get("comic") is None and have:
            have.append((0.45, 0.0))
        if have:
            sig["score"] = round(sum(w * v for w, v in have) / sum(w for w, _ in have), 3)
            if sig.get("tiktok_growth", 0) > 0.2:
                sig["score"] = round(min(1.0, sig["score"] + 0.1), 3)     # rising on TikTok
        if sig:
            out[t.id] = sig
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"updated": today(), "tracks": out}, ensure_ascii=False, indent=0), encoding="utf-8")

    # Candidates: sounds comic edits use that the library lacks.
    cands = sorted(((mid, e) for mid, e in edits.items() if mid and mid not in by_mid),
                   key=lambda kv: -kv[1]["weight"])[:40]
    lines = [f"# Music candidates ({today()})", "",
             "Sounds that comic / BL edits on TikTok use and the library lacks, most used first.",
             "Register one with `python scripts/music_trends.py add MUSIC_ID --moods mood,mood`",
             "(audio saved: yes/no). Original sounds are often re-uploads of a song; listen first.", "",
             "| music id | title | author | edits | plays | last used | original | audio |",
             "|---|---|---|---|---|---|---|---|"]
    for mid, e in cands:
        last = dt.date.fromtimestamp(e["last"]).isoformat() if e["last"] else "?"
        audio = "yes" if (SOUNDS / f"{mid}.mp3").exists() else "no"
        lines.append(f"| {mid} | {(e['title'] or '')[:40]} | {(e['author'] or '')[:24]} | {e['edits']} | "
                     f"{e['plays']:,} | {last} | {'yes' if e['original'] else 'no'} | {audio} |")
    CANDIDATES.parent.mkdir(parents=True, exist_ok=True)
    CANDIDATES.write_text("\n".join(lines) + "\n", encoding="utf-8")
    scored = sum(1 for v in out.values() if "score" in v)
    print(f"report: {scored} tracks scored -> {OUT}; {len(cands)} candidates -> {CANDIDATES}")
    return out


# -- add ---------------------------------------------------------------------------------

def add(mid: str, moods: list[str]) -> None:
    """Register a saved candidate sound in assets/music/library.yaml."""
    import shutil

    import yaml
    from sound_fetch import slug

    meta_f, snd = SOUNDS / f"{mid}.json", SOUNDS / f"{mid}.mp3"
    if not snd.exists():
        raise SystemExit(f"x {mid}: no saved audio -- run `music_trends.py tiktok` while it is still in use")
    meta = json.loads(meta_f.read_text(encoding="utf-8")) if meta_f.exists() else {"title": mid, "author": ""}
    lib_f = ROOT / "assets" / "music" / "library.yaml"
    data = yaml.safe_load(lib_f.read_text(encoding="utf-8")) or {}
    if any(mid in (t.get("source") or "") for t in data.get("tracks", [])):
        raise SystemExit(f"x {mid}: already in the library")
    tid = f"tt_{slug(meta.get('title') or mid)}_{mid[-4:]}"
    dst = ROOT / "assets" / "music" / "trending" / f"{tid}.mp3"
    shutil.copy2(snd, dst)
    data.setdefault("tracks", []).append({
        "id": tid, "file": f"trending/{tid}.mp3", "title": meta.get("title") or mid,
        "artist": meta.get("author") or "", "source": f"https://www.tiktok.com/music/x-{mid}",
        "license": "TikTok sound (operator's choice, non-monetized)", "moods": moods + ["trending"]})
    lib_f.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"+ {tid} ({meta.get('title')}) moods={moods}; now run: python scripts/music_moods.py --only {tid}")


def main() -> int:
    setup_console()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("charts")
    t = sub.add_parser("tiktok")
    t.add_argument("--scrolls", type=int, default=6)
    t.add_argument("--no-sound-pages", action="store_true")
    sub.add_parser("report")
    a = sub.add_parser("add")
    a.add_argument("music_id")
    a.add_argument("--moods", default="")
    al = sub.add_parser("all")
    al.add_argument("--scrolls", type=int, default=6)
    args = ap.parse_args()
    if args.cmd == "charts":
        charts()
    elif args.cmd == "tiktok":
        tiktok(args.scrolls, not args.no_sound_pages)
    elif args.cmd == "report":
        report()
    elif args.cmd == "add":
        add(args.music_id, [m for m in args.moods.split(",") if m])
    else:
        charts()
        tiktok(args.scrolls, True)
        report()
    return 0


if __name__ == "__main__":
    sys.exit(main())
