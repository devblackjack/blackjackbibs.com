"""Generate the public storefront site (index.html) for blackjackbibs.com from
your LIVE Poshmark closet — real photos, prices, and listing links, only the
pieces that are actually for sale right now.

    python catalog.py              # scrape the closet (niche only) and render index.html
    python catalog.py --embed      # also inline every photo as base64 (self-contained page)
    python catalog.py --no-fetch   # re-render from the last scrape (data/posh_items.json), offline
    python catalog.py --all        # don't apply the Duluth/Carhartt niche filter (show whole closet)

It is buyer-facing: NO cost / profit / comp numbers (those live in the posh
project's inventory_report.py). Poshmark requires sellers' own photos, so every
cover shot here is yours — nothing stock is republished.

This is the standalone website project (blackjackbibs.com). It writes index.html
directly; drop the folder on GitHub Pages / Netlify / Cloudflare Pages and point
the domain at it. The ops/comps engine lives in the sibling `posh` project.
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
import time
from collections import Counter

# ----------------------------------------------------------------- brand config
SITE_NAME = "Blackjack Bibs"
DOMAIN = "blackjackbibs.com"
TAGLINE = "Hand-picked Duluth bib overalls & shortalls — one of a kind, built to last."
CONTACT_EMAIL = "christina@blackjackbibs.com"   # mailto shown in hero + footer ("" to hide)
LOGO = "logo.png"                               # brand badge featured in the hero (served from repo root)

# ----------------------------------------------------------------- seasonal theme
# Flip HOLIDAY to False after the season to strip the festive banner, string
# lights and snowfall in one move (nothing else in the page changes).
HOLIDAY = True
HOLIDAY_MSG = "✝ Merry Christmas from Blackjack Bibs — remember the reason for the season ✝"

# ----------------------------------------------------------------- source config
POSH_USER = "blackjack_bibs"
VINTED_MEMBER = "3171590275"
OUT = "index.html"
CACHE = os.path.join("data", "posh_items.json")   # raw scrape cache

# "Coming soon" teasers: on-hand pairs not yet listed, read from the sibling
# posh project's latest inventory sheet. The section is omitted if it's missing,
# so this site still builds standalone.
HERE = os.path.dirname(os.path.abspath(__file__))
INVENTORY_GLOB = os.path.join(HERE, "..", "posh", "Duluth inventory-*.xlsx")
COMING_SOON_MAX = 12                            # most teaser cards to show

# Only these count as Blackjack Bibs stock (brand or words in the title).
NICHE = re.compile(r"duluth|heirloom|carhartt|fire\s*hose|akhg", re.I)

SIZE_ORDER = ["XXS", "XS", "S", "M", "L", "XL", "XXL", "2T", "3T", "4T", "5T"]


def esc(s):
    return html.escape(str(s))


# --------------------------------------------------------------- scrape + normalise
def extract_state(page_html):
    raw = re.search(r"window\.__INITIAL_STATE__\s*=\s*(\{.*)", page_html, re.S).group(1)
    depth = 0
    for i, ch in enumerate(raw):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(raw[: i + 1])
    raise ValueError("could not parse __INITIAL_STATE__")


def scrape_closet(user):
    """Return every available listing dict from the closet (all pages)."""
    from curl_cffi import requests  # imported here so --no-fetch works without it

    base = f"https://poshmark.com/closet/{user}"
    s = requests.Session(impersonate="chrome")
    items, seen, max_id, total = [], set(), None, None
    for page in range(1, 12):
        url = base if max_id is None else f"{base}?max_id={max_id}"
        r = s.get(url, timeout=30)
        if r.status_code != 200:
            print(f"  ! page {page}: HTTP {r.status_code}, stopping", file=sys.stderr)
            break
        pd = extract_state(r.text)["$_closet"]["listingsPostData"]
        more = pd.get("more") or {}
        total = more.get("total", total)
        for d in pd.get("data", []):
            iid = d.get("id")
            if iid and iid not in seen:
                seen.add(iid)
                items.append(d)
        print(f"  page {page}: {len(items)}/{total}", file=sys.stderr)
        nxt = more.get("next_max_id") if more.get("is_next_max_id_present") else None
        if not nxt or nxt == max_id:
            break
        max_id = nxt
        time.sleep(2)
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump(items, open(CACHE, "w", encoding="utf-8"))
    return items


def embed_images(items):
    """Replace each item's photo URL with an inline data: URI (self-contained page)."""
    import base64
    from curl_cffi import requests
    os.makedirs(os.path.join("data", "img"), exist_ok=True)
    s = requests.Session(impersonate="chrome")
    ok = 0
    for it in items:
        url = it.get("img") or ""
        if not url or url.startswith("data:"):
            continue
        cache = os.path.join("data", "img", re.sub(r"[^A-Za-z0-9]+", "_", url)[-90:] + ".txt")
        if os.path.exists(cache):
            it["img"] = open(cache, encoding="utf-8").read()
            ok += 1
            continue
        try:
            r = s.get(url, timeout=30)
            if r.status_code == 200 and r.content:
                mime = "image/png" if url.lower().endswith(".png") else "image/jpeg"
                data = f"data:{mime};base64," + base64.b64encode(r.content).decode()
                it["img"] = data
                open(cache, "w", encoding="utf-8").write(data)
                ok += 1
        except Exception as e:  # noqa: BLE001
            print(f"  ! image embed failed {url[:60]}: {e}", file=sys.stderr)
    print(f"embedded {ok}/{len(items)} images inline", file=sys.stderr)
    return items


def classify(title):
    t = title.lower()
    if "coverall" in t:
        return "Coveralls"
    if "shortall" in t or "short overall" in t:
        return "Shortalls"
    if "bib overall" in t or "overall" in t:
        return "Overalls"
    for key, lab in (("jumpsuit", "Jumpsuit"), ("jacket", "Jacket"), ("vest", "Vest"),
                     ("dress", "Dress"), ("apron", "Apron"), ("pant", "Pants")):
        if key in t:
            return lab
    return "Other"


def pattern_from(title):
    t = re.sub(r",?\s*size\s+[\w/ ]+$", "", title, flags=re.I)        # trailing ", size L"
    t = re.sub(r"\b(nwt|nwot)\b", "", t, flags=re.I)                   # tag words
    t = re.sub(r"(duluth trading co\.?|duluth trading|duluth|heirloom gardening|heirloom|carhartt)",
               "", t, flags=re.I)                                      # brand/line
    t = re.sub(r"\b(women'?s?|kids?|youth|toddler|girls?)\b", "", t, flags=re.I)
    t = re.sub(r"\b(short|long|cropped|crop|bib)\b", "", t, flags=re.I)
    t = re.sub(r"\b(overalls?|shortalls?|coveralls?|jumpsuits?|dress|jacket|vest|apron|pants?|print)\b",
               "", t, flags=re.I)                                      # garment words
    t = re.sub(r"[^A-Za-z0-9 \-]", " ", t)                            # emoji, slashes, symbols
    t = re.sub(r"\b[a-z0-9]\b", "", t, flags=re.I)                     # stray single chars
    t = re.sub(r"\s+", " ", t).strip(" -")
    return t.title() if t else "—"


def normalise_posh(raw, niche_only=True):
    out = []
    for d in raw:
        title = d.get("title") or ""
        brand = d.get("brand") or ""
        if niche_only and not (NICHE.search(title) or NICHE.search(brand)):
            continue
        if (d.get("inventory") or {}).get("status") != "available":
            continue
        iid = d.get("id")
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:80]
        price = d.get("price")
        url = (f"https://poshmark.com/listing/{slug}-{iid}" if slug
               else f"https://poshmark.com/listing/{iid}")
        out.append(dict(
            type=classify(title),
            size=((d.get("size_obj") or {}).get("display") or d.get("size") or "").strip().upper(),
            title=pattern_from(title),
            nwt=bool(re.search(r"\b(nwt|nwot)\b", title, re.I)),
            img=(d.get("cover_shot") or {}).get("url") or "",
            heirloom=bool(re.search(r"heirloom", title, re.I)),
            links=[dict(label="Poshmark", cls="p-poshmark", url=url, price=price)],
        ))
    return out


# -------------------------------------------------------------------- Vinted
_VIMG = re.compile(
    r'<img src="([^"]+)" alt="([^"]*)"[^>]*?data-testid="product-item-id-(\d+)--image--img"', re.S)


def scrape_vinted(member_id, pages=3):
    """Parse a Vinted member page's item boxes. Returns [] if blocked (polite: bails on 403)."""
    from curl_cffi import requests
    s = requests.Session(impersonate="chrome")
    try:
        s.get("https://www.vinted.com/", timeout=30)  # anon cookies
    except Exception as e:  # noqa: BLE001
        print(f"  ! Vinted session init failed: {e}", file=sys.stderr)
        return []
    raw, seen = [], set()
    for page in range(1, pages + 1):
        url = f"https://www.vinted.com/member/{member_id}" + (f"?page={page}" if page > 1 else "")
        try:
            r = s.get(url, timeout=30)
        except Exception as e:  # noqa: BLE001
            print(f"  ! Vinted page {page} error: {e}", file=sys.stderr)
            break
        if r.status_code in (403, 429):
            print(f"  ! Vinted blocked (HTTP {r.status_code}) on page {page}", file=sys.stderr)
            break
        if r.status_code != 200:
            break
        new = 0
        for src, alt, iid in _VIMG.findall(r.text):
            if iid in seen:
                continue
            seen.add(iid)
            new += 1
            raw.append((iid, alt, src))
        print(f"  Vinted page {page}: {len(raw)} items", file=sys.stderr)
        if not new:
            break
        time.sleep(6)  # pace between pages (WAF-friendly)
    return raw


def normalise_vinted(raw, niche_only=True):
    out = []
    for iid, alt, src in raw:
        brand = (m.group(1).strip() if (m := re.search(r"brand:\s*([^,]+)", alt)) else "")
        if niche_only and not (NICHE.search(alt) or NICHE.search(brand)):
            continue
        name = re.sub(r",\s*size\s+[\w/ .-]+$", "", alt.split(", brand:")[0]).strip()
        size = (m.group(1).split()[0].upper() if (m := re.search(r",\s*size\s+([^,]+?),\s*brand:", alt))
                else "")
        price = (float(m.group(1)) if (m := re.search(r"\$([\d.]+)", alt)) else None)
        out.append(dict(
            type=classify(name),
            size=size,
            title=pattern_from(name),
            nwt="new with tags" in alt.lower() or bool(re.search(r"\b(nwt|nwot)\b", alt, re.I)),
            img=src,
            heirloom=bool(re.search(r"heirloom", alt, re.I)),
            links=[dict(label="Vinted", cls="p-vinted",
                        url=f"https://www.vinted.com/items/{iid}", price=price)],
        ))
    return out


def _key(it):
    """Dedup key across platforms: type + size + the set of pattern words."""
    words = frozenset(w for w in re.split(r"\s+", it["title"].lower()) if len(w) > 1)
    return (it["type"], it["size"], words)


def merge(primary, extra):
    """Merge `extra` items into `primary`: shared items gain the extra platform's link,
    extra-only items are appended as new cards. `primary` (Poshmark) keeps its photo."""
    index = {_key(it): it for it in primary}
    out = list(primary)
    for it in extra:
        hit = index.get(_key(it))
        if hit:
            hit["links"].extend(it["links"])
            if not hit.get("img"):
                hit["img"] = it["img"]
        else:
            out.append(it)
            index[_key(it)] = it
    return out


# ------------------------------------------------------------------ card render
def card(it):
    if it["img"]:
        media = (f'<div class="ph"><img loading="lazy" src="{esc(it["img"])}" '
                 f'alt="{esc(it["title"])}"></div>')
    else:
        media = (f'<div class="ph swatch"><span class="swatch-label">{esc(it["title"])}</span>'
                 f'<span class="swatch-sub">photo coming</span></div>')
    tag = '<span class="ribbon">NWT</span>' if it["nwt"] else ""
    meta = " · ".join(filter(None, [esc(it["type"]), f'Size {esc(it["size"])}' if it["size"] else ""]))
    chip = '<span class="chip">Heirloom</span>' if it.get("heirloom") else ""
    links = it.get("links", [])
    prices = [l["price"] for l in links if l.get("price")]
    if prices:
        lo = min(prices)
        price = f'<span class="price">{"from " if len(set(prices)) > 1 else ""}${lo:.0f}</span>'
    else:
        price = ""
    btn = "".join(
        f'<a class="btn {l["cls"]}" href="{esc(l["url"])}" target="_blank" rel="noopener">'
        f'{esc(l["label"])}{f" &middot; ${l["price"]:.0f}" if l.get("price") else ""}</a>'
        for l in links) or '<span class="btn ghost">Ask about this piece</span>'
    dtype = esc(it["type"].lower().replace(" ", "-"))
    dsize = esc((it["size"] or "na").lower().replace(" ", "-"))
    daud = "kids" if re.match(r"\d+T$", (it["size"] or "").upper()) else "women's"
    return (f'<article class="card" data-type="{dtype}" data-size="{dsize}" data-audience="{daud}">'
            f'{media}{tag}'
            f'<div class="body"><div class="toprow"><h3>{esc(it["title"])}</h3>{price}</div>'
            f'<p class="meta">{meta}</p>{chip}'
            f'<div class="btns">{btn}</div></div></article>')


def chip_bar(group, values, auds=None):
    chips = [f'<button class="f" data-group="{group}" data-val="all" aria-pressed="true">All</button>']
    for v in values:
        val = esc(v.lower().replace(" ", "-"))
        a = f' data-aud="{esc(auds[v])}"' if auds and v in auds else ""
        chips.append(f'<button class="f" data-group="{group}" data-val="{val}"{a}>{esc(v)}</button>')
    return f'<div class="filters" data-group="{group}">{"".join(chips)}</div>'


def load_coming_soon(limit=COMING_SOON_MAX):
    """(teasers, total) of on-hand pairs not yet listed, from the latest posh
    inventory sheet. Returns ([], 0) — section hidden — if the sheet or openpyxl
    is unavailable. Buyer-facing only: type/size/pattern, never any cost."""
    import glob
    try:
        import openpyxl
    except Exception:
        return [], 0
    files = glob.glob(INVENTORY_GLOB)
    if not files:
        print("  (coming-soon: no inventory sheet found; section hidden)", file=sys.stderr)
        return [], 0
    path = max(files, key=os.path.getmtime)
    try:
        ws = openpyxl.load_workbook(path, data_only=True, read_only=True)["Resell"]
    except Exception as e:  # noqa: BLE001
        print(f"  ! coming-soon: can't read {os.path.basename(path)}: {e}", file=sys.stderr)
        return [], 0
    out = []
    for row in ws.iter_rows(min_row=5, values_only=True):
        typ, _pd, size, _ln, style, patt, _st, _pr, _nt, status, sites = (list(row) + [None] * 11)[:11]
        status = (status or "").strip().upper()
        if status not in ("RESELL", "FOR SALE") or sites:   # keep only on-hand & unlisted
            continue
        patt = (patt or "").strip()
        if not patt:
            continue
        nwt = bool(re.search(r"\b(nwt|nwot)\b", patt, re.I))
        label = re.sub(r"\s*\((?:nwt|nwot)\)\s*", " ", patt, flags=re.I).strip(" -")
        out.append(dict(
            type=(typ or "").strip() or "Pair",
            size=(size or "").strip().upper(),
            title=label.title() if label else "—",
            nwt=nwt, printed="print" in (style or "").lower(),
        ))
    out.sort(key=lambda x: (not x["printed"], x["type"], x["title"]))   # prints (the money) first
    print(f"  coming-soon: {len(out)} unlisted on-hand pairs from "
          f"{os.path.basename(path)}", file=sys.stderr)
    return out[:limit], len(out)


def coming_card(it):
    from urllib.parse import quote
    tag = '<span class="ribbon">NWT</span>' if it["nwt"] else ""
    meta = " · ".join(filter(None, [esc(it["type"]), f'Size {esc(it["size"])}' if it["size"] else ""]))
    if CONTACT_EMAIL:
        subj = quote(f"Reserve: {it['title']} ({it['type']}"
                     + (f", {it['size']}" if it["size"] else "") + ")")
        btn = f'<a class="btn ghost" href="mailto:{esc(CONTACT_EMAIL)}?subject={subj}">Email to reserve</a>'
    else:
        btn = '<span class="btn ghost">Listing soon</span>'
    return (f'<article class="card cs">'
            f'<div class="ph swatch"><span class="swatch-label">{esc(it["title"])}</span>'
            f'<span class="swatch-sub">Coming soon</span></div>{tag}'
            f'<div class="body"><div class="toprow"><h3>{esc(it["title"])}</h3></div>'
            f'<p class="meta">{meta}</p>'
            f'<div class="btns">{btn}</div></div></article>')


# Festive overlay — injected into the page only when HOLIDAY is True. Pure CSS:
# a red/green banner, a twinkling string-lights strip under the hero, and three
# drifting layers of snow. Honours prefers-reduced-motion.
HOLIDAY_CSS = """
 /* ---- Holiday overlay (brand palette; set HOLIDAY=False to remove) ---- */
 .xbanner{background:linear-gradient(90deg,var(--barn),#8f3626);color:#fff;text-align:center;
   font-size:13.5px;font-weight:600;padding:9px 14px;letter-spacing:.02em;
   border-bottom:2px solid var(--wheat)}
 .lights{height:17px;background:var(--navy-d);position:relative;overflow:hidden;
   border-bottom:3px solid var(--wheat)}
 .lights::before,.lights::after{content:"";position:absolute;inset:0;
   background-repeat:repeat-x;background-size:64px 17px}
 .lights::before{background-image:
   radial-gradient(circle at 12px 6px,#ff5a5a 3.5px,rgba(255,90,90,0) 5px),
   radial-gradient(circle at 44px 6px,#6fd08a 3.5px,rgba(111,208,138,0) 5px);
   animation:twinkle 1.5s ease-in-out infinite alternate}
 .lights::after{background-image:
   radial-gradient(circle at 28px 6px,#ffd24a 3.5px,rgba(255,210,74,0) 5px),
   radial-gradient(circle at 60px 6px,#79b5ff 3.5px,rgba(121,181,255,0) 5px);
   animation:twinkle 1.5s ease-in-out infinite alternate-reverse}
 @keyframes twinkle{from{opacity:.35}to{opacity:1}}
 .snow,.snow::before,.snow::after{content:"";position:fixed;top:-60px;left:0;right:0;bottom:0;
   pointer-events:none;z-index:60}
 .snow{background-image:
   radial-gradient(2px 2px at 20px 30px,#fff,transparent),
   radial-gradient(2px 2px at 120px 90px,#fff,transparent),
   radial-gradient(1.5px 1.5px at 180px 150px,#fff,transparent),
   radial-gradient(2px 2px at 70px 200px,#fff,transparent);
   background-size:260px 260px;opacity:.85;animation:snow1 9s linear infinite}
 .snow::before{background-image:
   radial-gradient(2px 2px at 60px 50px,#fff,transparent),
   radial-gradient(1.5px 1.5px at 150px 120px,#fff,transparent),
   radial-gradient(2.5px 2.5px at 220px 190px,#fff,transparent);
   background-size:320px 320px;opacity:.7;animation:snow2 14s linear infinite}
 .snow::after{background-image:
   radial-gradient(1px 1px at 40px 80px,#fff,transparent),
   radial-gradient(1.5px 1.5px at 190px 40px,#fff,transparent),
   radial-gradient(1px 1px at 110px 170px,#fff,transparent);
   background-size:200px 200px;opacity:.55;animation:snow3 20s linear infinite}
 @keyframes snow1{to{background-position:0 260px}}
 @keyframes snow2{to{background-position:0 320px}}
 @keyframes snow3{to{background-position:0 200px}}
 @media(prefers-reduced-motion:reduce){
   .snow,.snow::before,.snow::after,.lights::before,.lights::after{animation:none}}
"""


def render(items, coming=None, coming_total=0, out=OUT):
    items = sorted(items, key=lambda x: (x["type"], SIZE_ORDER.index(x["size"])
                                         if x["size"] in SIZE_ORDER else 99, x["title"]))
    types = [t for t, _ in Counter(i["type"] for i in items if i["type"]).most_common()]
    present = {i["size"] for i in items if i["size"]}
    sizes = [s for s in SIZE_ORDER if s in present] + sorted(present - set(SIZE_ORDER))
    cards = "\n".join(card(i) for i in items)

    def _kid(i):
        return bool(re.match(r"\d+T$", (i["size"] or "").upper()))
    audiences = [a for a, ok in (("Women's", any(not _kid(i) for i in items)),
                                 ("Kids", any(_kid(i) for i in items))) if ok]
    aud_row = (f'<div class="filters-row"><span class="flabel">For</span>'
               f'{chip_bar("audience", audiences)}</div>' if len(audiences) > 1 else "")
    size_aud = {s: ("kids" if re.match(r"\d+T$", s.upper()) else "women's") for s in sizes}

    tm = time.localtime()
    updated = time.strftime("%B ", tm) + str(tm.tm_mday) + time.strftime(", %Y", tm)

    contact = (f'<a class="contact" href="mailto:{esc(CONTACT_EMAIL)}">Contact Us</a>'
               if CONTACT_EMAIL else "")

    holiday_css = HOLIDAY_CSS if HOLIDAY else ""
    xbanner = f'<div class="xbanner">{esc(HOLIDAY_MSG)}</div>' if HOLIDAY else ""
    lights = '<div class="lights" aria-hidden="true"></div>' if HOLIDAY else ""
    snow = '<div class="snow" aria-hidden="true"></div>' if HOLIDAY else ""

    coming = coming or []
    if coming:
        more = coming_total - len(coming)
        more_line = (f'<p class="csub">plus {more} more pair{"s" if more != 1 else ""} being '
                     f'photographed &amp; listed' + (f' — <a href="mailto:{esc(CONTACT_EMAIL)}">'
                     f'email {esc(CONTACT_EMAIL)}</a> for first dibs' if CONTACT_EMAIL else "")
                     + '.</p>') if more > 0 else ""
        coming_section = (
            '\n<section class="coming"><div class="wrap">'
            '<h2 class="cs-h">Coming Soon</h2>'
            '<p class="csub">Fresh pairs on hand, not yet listed — a peek at what drops next.</p>'
            f'<div class="grid cs-grid">{"".join(coming_card(c) for c in coming)}</div>'
            f'{more_line}</div></section>')
    else:
        coming_section = ""

    doc = f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(SITE_NAME)} — {esc(DOMAIN)}</title>
<meta name="description" content="{esc(TAGLINE)}">
<link rel="icon" href="{esc(LOGO)}">
<link rel="apple-touch-icon" href="{esc(LOGO)}">
<meta property="og:type" content="website">
<meta property="og:title" content="{esc(SITE_NAME)}">
<meta property="og:description" content="{esc(TAGLINE)}">
<meta property="og:url" content="https://{esc(DOMAIN)}/">
<meta property="og:image" content="https://{esc(DOMAIN)}/{esc(LOGO)}">
<meta name="twitter:card" content="summary_large_image">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,600;9..144,700&family=Work+Sans:wght@400;500;600&display=swap" rel="stylesheet">
<style>
 :root{{
   --paper:#f4ecd9; --paper2:#fbf6ea; --card:#fffdf6; --ink:#2b2922; --muted:#6b6454;
   --fir:#2f5d3a; --fir-d:#214a2b; --denim:#38597a; --barn:#a8432f; --wheat:#c99a3b;
   --navy:#243355; --navy-d:#192843;
   --line:#e2d7bd; --stitch:#c6a24a;
 }}
 *{{box-sizing:border-box}}
 body{{margin:0;background:var(--paper);color:var(--ink);
   font-family:"Work Sans",-apple-system,Segoe UI,sans-serif;line-height:1.5;
   background-image:radial-gradient(var(--line) 0.6px,transparent 0.6px);background-size:22px 22px;}}
 a{{color:inherit}}
 .wrap{{max-width:1080px;margin:0 auto;padding:0 18px}}

 header.hero{{background:linear-gradient(180deg,var(--navy),var(--navy-d));color:var(--paper2);
   border-bottom:5px solid var(--wheat);position:relative;overflow:hidden}}
 header.hero::after{{content:"";position:absolute;inset:0;opacity:.07;
   background:repeating-linear-gradient(135deg,#fff 0 2px,transparent 2px 11px)}}
 .hero .wrap{{padding:28px 18px 24px;position:relative;z-index:1;text-align:center}}
 .brandrow{{margin:0;display:flex;justify-content:center}}
 .logo{{width:clamp(130px,30vw,168px);height:auto;aspect-ratio:1;border-radius:50%;
   object-fit:cover;transform:scale(1.04);background:#fff;
   border:4px solid var(--wheat);box-shadow:0 6px 22px rgba(0,0,0,.33)}}
 .tag{{font-family:"Fraunces",serif;font-style:italic;font-size:clamp(14px,2.4vw,18px);
   color:#e9dcb6;margin:14px auto 0;max-width:620px}}
 .herometa{{margin:15px 0 0;display:flex;gap:10px 14px;justify-content:center;
   align-items:center;flex-wrap:wrap}}
 .contact{{display:inline-block;padding:7px 16px;border:1.5px solid var(--wheat);
   border-radius:999px;color:var(--paper2);text-decoration:none;font-weight:600;font-size:14px}}
 .contact:hover{{background:var(--wheat);color:var(--navy-d)}}
 .updated{{display:inline-flex;align-items:center;gap:7px;font-size:13px;color:#cdd6e6}}
 .updated::before{{content:"";width:8px;height:8px;border-radius:50%;background:#6fd08a;
   box-shadow:0 0 0 3px rgba(111,208,138,.25)}}

 .toolbar{{position:sticky;top:0;z-index:5;background:var(--paper2);border-bottom:1px solid var(--line);
   padding:10px 0;box-shadow:0 2px 10px rgba(0,0,0,.04)}}
 .filters-row{{display:flex;align-items:flex-start;gap:4px;flex-wrap:wrap}}
 .flabel{{font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:var(--muted);
   margin:9px 8px 2px 0;font-weight:600;min-width:38px}}
 .filters{{display:flex;flex-wrap:wrap;gap:7px;align-items:center;margin:4px 0}}
 .f{{font:inherit;font-size:13px;padding:5px 13px;border:1.5px solid var(--line);background:#fff;
   border-radius:999px;cursor:pointer;color:var(--muted);transition:.12s}}
 .f:hover{{border-color:var(--navy)}}
 .f[aria-pressed="true"]{{background:var(--navy);border-color:var(--navy);color:#fff;font-weight:600}}

 .count{{color:var(--muted);font-size:13px;margin:16px 0 4px}}
 .grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:18px;
   padding:8px 0 48px}}
 .card{{position:relative;background:var(--card);border:1px solid var(--line);border-radius:12px;
   overflow:hidden;box-shadow:0 1px 0 #fff inset,0 2px 8px rgba(43,41,34,.06);
   transition:transform .14s,box-shadow .14s;display:flex;flex-direction:column}}
 .card:hover{{transform:translateY(-3px);box-shadow:0 10px 24px rgba(43,41,34,.13)}}
 .ph{{aspect-ratio:4/5;background:var(--paper);display:flex;align-items:center;justify-content:center;
   overflow:hidden}}
 .ph img{{width:100%;height:100%;object-fit:cover}}
 .swatch{{flex-direction:column;gap:4px;text-align:center;padding:16px;
   background:repeating-linear-gradient(45deg,rgba(56,89,122,.07) 0 10px,transparent 10px 20px),
     linear-gradient(135deg,#ede3cb,#e3d7ba);border-bottom:2px dashed var(--stitch)}}
 .swatch-label{{font-family:"Fraunces",serif;font-weight:600;font-size:19px;color:var(--fir-d);line-height:1.15}}
 .swatch-sub{{font-size:11px;letter-spacing:.1em;text-transform:uppercase;color:#9a8f76}}
 .ribbon{{position:absolute;top:12px;right:-30px;transform:rotate(45deg);background:var(--barn);
   color:#fff;font-size:11px;font-weight:700;letter-spacing:.1em;padding:3px 34px;
   box-shadow:0 1px 4px rgba(0,0,0,.25);z-index:2}}
 .body{{padding:13px 14px 15px;display:flex;flex-direction:column;gap:7px;flex:1}}
 .toprow{{display:flex;justify-content:space-between;align-items:baseline;gap:8px}}
 .body h3{{font-family:"Fraunces",serif;font-weight:600;font-size:18px;margin:0;color:var(--ink)}}
 .price{{font-family:"Fraunces",serif;font-weight:700;font-size:17px;color:var(--fir);white-space:nowrap}}
 .meta{{margin:0;color:var(--muted);font-size:13px}}
 .chip{{align-self:flex-start;font-size:11px;letter-spacing:.06em;text-transform:uppercase;
   color:var(--denim);background:rgba(56,89,122,.1);padding:2px 9px;border-radius:5px;font-weight:600}}
 .btns{{display:flex;gap:7px;margin-top:auto;padding-top:6px}}
 .btn{{flex:1 1 auto;text-align:center;text-decoration:none;font-weight:600;font-size:13px;
   padding:9px 10px;border-radius:8px;background:var(--fir);color:#fff;border:1px solid var(--fir-d);
   cursor:pointer;transition:.12s}}
 .btn:hover{{filter:brightness(1.08)}}
 .btn.p-poshmark{{background:var(--barn);border-color:#7f3222}}
 .btn.p-vinted{{background:#0b7b82;border-color:#075a5f}}
 .btn.ghost{{background:transparent;color:var(--muted);border:1.5px dashed var(--line);font-weight:500}}

 footer{{background:var(--navy-d);color:#cfd8e8;border-top:5px solid var(--wheat);margin-top:20px}}
 footer .wrap{{padding:26px 18px;text-align:center;font-size:13px}}
 footer b{{color:var(--paper2);font-family:"Fraunces",serif}}
 footer a{{color:#e9dcb6}}
 .empty{{display:none;text-align:center;color:var(--muted);padding:40px 0;font-style:italic}}

 /* Coming soon (unlisted on-hand pairs) */
 .coming{{background:linear-gradient(180deg,#ece2c9,#f4ecd9);
   border-top:1px solid var(--line);border-bottom:1px solid var(--line)}}
 .coming .wrap{{padding:32px 18px 42px}}
 .cs-h{{font-family:"Fraunces",serif;font-weight:700;font-size:clamp(22px,4vw,30px);
   color:var(--navy-d);margin:0;text-align:center}}
 .csub{{text-align:center;color:var(--muted);font-size:14px;margin:8px auto 18px;max-width:640px}}
 .csub a{{color:var(--navy);font-weight:600}}
 .cs-grid{{padding:0}}
 .card.cs .swatch{{background:
   repeating-linear-gradient(45deg,rgba(36,51,85,.07) 0 10px,transparent 10px 20px),
   linear-gradient(135deg,#e7ddc3,#dccfb0)}}
 .card.cs .swatch-label{{color:var(--navy-d)}}
 @media(max-width:460px){{.grid{{grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:12px}}
   .body h3{{font-size:16px}} .price{{font-size:15px}} .btn{{font-size:12px}}}}
{holiday_css}</style></head>
<body>
{xbanner}{snow}
<header class="hero"><div class="wrap">
  <h1 class="brandrow"><img class="logo" src="{esc(LOGO)}" alt="{esc(SITE_NAME)}" width="160" height="160"></h1>
  <p class="tag">{esc(TAGLINE)}</p>
  <div class="herometa">{contact}<span class="updated">Live catalog · updated {updated}</span></div>
</div></header>
{lights}

<div class="toolbar"><div class="wrap">
  {aud_row}
  <div class="filters-row"><span class="flabel">Type</span>{chip_bar("type", types)}</div>
  <div class="filters-row"><span class="flabel">Size</span>{chip_bar("size", sizes, size_aud)}</div>
</div></div>

<main class="wrap">
  <p class="count"><span id="n">{len(items)}</span> pieces available · each one-of-a-kind · updated {updated} · tap to buy on Poshmark or Vinted</p>
  <div class="grid" id="grid">
{cards}
  </div>
  <p class="empty" id="empty">No pieces match those filters — try “All”.</p>
</main>
{coming_section}
<footer><div class="wrap">
  <b>{esc(SITE_NAME)}</b> · {esc(DOMAIN)}<br>
  Every piece is second-hand or new-with-tags and one-of-a-kind — when it’s gone, it’s gone.<br>
  Live from the closet; sold pieces drop off automatically.{f'<br>Questions? <a href="mailto:{esc(CONTACT_EMAIL)}">{esc(CONTACT_EMAIL)}</a>' if CONTACT_EMAIL else ''}<br>
  <span style="opacity:.7">Updated {updated}</span>
</div></footer>

<script>
 const sel = {{type:"all", size:"all", audience:"all"}};
 const cards = [...document.querySelectorAll("#grid .card")];
 const n = document.getElementById("n"), empty = document.getElementById("empty");
 function apply(){{
   let shown = 0;
   for (const c of cards){{
     const ok = (sel.type==="all"||c.dataset.type===sel.type)
             && (sel.size==="all"||c.dataset.size===sel.size)
             && (sel.audience==="all"||c.dataset.audience===sel.audience);
     c.style.display = ok ? "" : "none"; if (ok) shown++;
   }}
   n.textContent = shown; empty.style.display = shown ? "none" : "block";
 }}
 function syncSizes(){{
   document.querySelectorAll('.f[data-group="size"]').forEach(x => {{
     const a = x.dataset.aud;   // undefined on the "All" chip -> always shown
     x.style.display = (sel.audience==="all" || !a || a===sel.audience) ? "" : "none";
   }});
 }}
 document.querySelectorAll(".f").forEach(b => b.addEventListener("click", () => {{
   const g = b.dataset.group; sel[g] = b.dataset.val;
   document.querySelectorAll('.f[data-group="'+g+'"]').forEach(x =>
     x.setAttribute("aria-pressed", x===b ? "true" : "false"));
   if (g === "audience"){{                 // audience change: reset size, show only its sizes
     sel.size = "all";
     document.querySelectorAll('.f[data-group="size"]').forEach(x =>
       x.setAttribute("aria-pressed", x.dataset.val==="all" ? "true" : "false"));
     syncSizes();
   }}
   apply();
 }}));
 syncSizes();
</script>
</body></html>"""

    with open(out, "w", encoding="utf-8") as f:
        f.write(doc)
    withpix = sum(1 for i in items if i["img"])
    print(f"wrote {out}: {len(items)} pieces ({withpix} with photos). "
          f"types={dict(Counter(i['type'] for i in items))}")


VCACHE = os.path.join("data", "vinted_items.json")


def build():
    args = sys.argv[1:]
    niche_only = "--all" not in args

    # --- Poshmark (the spine) ---
    if "--no-fetch" in args:
        raw = json.load(open(CACHE, encoding="utf-8"))
        print(f"loaded {len(raw)} cached Poshmark listings", file=sys.stderr)
    else:
        print(f"scraping Poshmark closet /{POSH_USER} ...", file=sys.stderr)
        raw = scrape_closet(POSH_USER)
    items = normalise_posh(raw, niche_only=niche_only)

    # --- Vinted (merged in, unless disabled) ---
    if "--no-vinted" not in args:
        if "--no-fetch" in args and os.path.exists(VCACHE):
            vraw = json.load(open(VCACHE, encoding="utf-8"))
            print(f"loaded {len(vraw)} cached Vinted items", file=sys.stderr)
        else:
            print(f"scraping Vinted member /{VINTED_MEMBER} ...", file=sys.stderr)
            vraw = scrape_vinted(VINTED_MEMBER)
            if vraw:
                os.makedirs(os.path.dirname(VCACHE), exist_ok=True)
                json.dump(vraw, open(VCACHE, "w", encoding="utf-8"))
        vitems = normalise_vinted(vraw, niche_only=niche_only)
        before = len(items)
        items = merge(items, vitems)
        dual = sum(1 for i in items if len(i["links"]) > 1)
        print(f"merged Vinted: +{len(items) - before} new cards, {dual} listed on both", file=sys.stderr)

    if "--embed" in args:
        embed_images(items)

    coming, coming_total = load_coming_soon()
    render(items, coming=coming, coming_total=coming_total)


if __name__ == "__main__":
    build()
