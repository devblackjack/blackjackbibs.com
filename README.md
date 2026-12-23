# blackjackbibs.com — storefront website

The public, buyer-facing catalog site for **Blackjack Bibs** (hand-picked Duluth
Heirloom bib overalls & shortalls). Self-contained static site: one `index.html`
with every product photo embedded inline, ready to drop on GitHub Pages /
Netlify / Cloudflare Pages with the domain pointed at it.

This is a **separate project from `posh`** (the sibling ops/comps/deal-scanner
project). The only shared concept is the generator, a copy of which lives here so
the site can be rebuilt without touching `posh`.

## How it's built

`catalog.py` scrapes the **live listings** and renders `index.html`:

- **Poshmark** closet `@blackjack_bibs` (the spine — photos + prices + buy links)
- **Vinted** member `3171590275` (merged in; cross-listed items get both buttons)

It keeps only the Duluth / Heirloom / Carhartt niche and only items that are
**currently available**, so sold pieces drop off automatically on each rebuild.
It is strictly buyer-facing — **no cost / profit / comp numbers** (those live in
`posh`). Poshmark requires sellers' own photos, so every cover shot is yours.

## Rebuild the site

```
pip install -r requirements.txt     # curl_cffi (TLS impersonation), openpyxl
python catalog.py --embed           # scrape live closet + inline all photos -> index.html
```

Other flags:

```
python catalog.py                   # rebuild without embedding photos (smaller, needs live image URLs)
python catalog.py --no-fetch        # re-render from the last scrape in data/ (offline)
python catalog.py --all             # drop the niche filter (show the whole closet)
python catalog.py --no-vinted       # Poshmark only
```

`curl_cffi` is essential — it impersonates Chrome's TLS fingerprint to get past
the marketplaces' bot walls (plain requests get 403/404). Scraping is low-volume
and polite; don't crank the frequency.

## Files

| File | Role |
|------|------|
| `index.html` | The published site (photos embedded). **This is what you deploy.** |
| `catalog.py` | The generator (config at the top: handles, brand, tagline, Instagram). |
| `data/posh_items.json`, `data/vinted_items.json` | Last raw scrape (used by `--no-fetch`). |
| `data/img/` | Base64 image cache, reused across rebuilds. |
| `requirements.txt` | `curl_cffi`, `openpyxl`. |
| `index-*-snapshot.html.bak` | Preserved older renders. |

## If the Poshmark scrape returns 404

The closet handle changed. On 2026-12-23 it moved from `ctina808` to
`blackjack_bibs`; update `POSH_USER` at the top of `catalog.py`. A 404 with a
"Page Not Found - Poshmark" title means the handle is wrong; a 404 with closet
data still present would instead mean a soft-block (back off and retry later).
