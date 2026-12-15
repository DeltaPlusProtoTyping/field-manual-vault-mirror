# Instructions for Claude (or any coding agent)

This repo turns the T.REX ARMS Field Manual Vault into an Obsidian vault, Kiwix ZIMs and an
SQLite search DB. You can drive the whole thing with Claude Code: open it in this folder and
say "build the mirror" or "update the mirror to the latest vault". These instructions say
how to do that safely and how to check the result.

## Layout

Everything is written under `$FMV_ROOT`, or `./data` when it isn't set. Use a drive with
room: the EPUBs are about 40 GB, the vault 15–25 GB, and each full ZIM about 12 GB.

```
data/raw/meta/<slug>.json      publication metadata (one per pub)
data/raw/epub/...              EPUBs as downloaded
data/slugs.json, landing.json  catalog list and site stats
data/vault/                    Obsidian vault (Home.md, Indexes/, Manuals/, _assets/)
data/build/                    outlines.json, dedupe.json, sections/*.jsonl, error logs
data/fmv.sqlite                search DB
data/FieldManualVault*.zim     ZIMs
```

## Full build, in order

1. `python crawl.py all`: sitemap, then metadata, then EPUBs. Resumable, and safe to re-run.
2. `python convert.py`: EPUBs to notes and images. Use `--workers N` and leave a core or two
   free. This is the slow step: about a day for 6,000+ publications on 12 threads,
   almost all of it image encoding.
3. `python dedupe.py`: hash every image, keep one copy of each, rewrite the embeds.
4. `python verify.py`: must report `broken 0`. Then
   `python verify.py --delete-orphans` removes images no note points at.
5. `python search.py build`, then a smoke test: `python search.py tourniquet`.
6. `python zim.py`, then `python zim.py --no-images` for the lite ZIM. Delete an existing
   output ZIM first, because libzim will not overwrite it.
7. Check each ZIM: its checksum, an entry count, and a full-text search that returns hits:
   ```
   python -c "from libzim.reader import Archive; from libzim.search import Searcher, Query; a = Archive('data/FieldManualVault.zim'); print(a.check(), a.entry_count, Searcher(a).search(Query().set_query('tourniquet')).get_estimated_matches())"
   ```

## Updating to a newer vault

1. Run `python crawl.py all`. It runs `refresh`: it moves `raw/meta` to `raw/meta_prev`,
   re-fetches every publication page so corrections come through, and downloads only new
   EPUBs. EPUBs replaced upstream are listed in `build/epub_changed.txt`.
2. Before reconverting, diff `raw/meta` against `raw/meta_prev` so you can report what was
   added, removed and corrected.
3. Move the old `vault/Manuals`, `vault/Indexes`, `vault/Home.md` and `build/sections` aside,
   and keep `vault/_assets`. Note paths and in-text links depend on the whole catalog, so
   every note has to be regenerated.
4. Run `python convert.py --force`. It reuses every image already in `_assets`, so only new
   or replaced EPUBs get encoded. Images of replaced EPUBs are dropped first.
5. Continue from step 3 of the full build. Delete the moved-aside copies only after
   `verify.py` passes and the ZIMs check out.

## Rules

- **Respect the site.** Only fetch what `crawl.py` fetches: the sitemap, normal publication
  pages and the public file host. robots.txt disallows `/api/`, `__data.json` and
  `/field-manual-vault?…` listings; never work around that. Keep the thread counts low
  (3–4), and on 429/403 back off rather than retry harder.
- **Image size reduction comes last.** Apply lossless savings first (dedupe, re-encoding
  that passes the SSIM gates). Change `IMG_MAX` or the gates only when explicitly asked, and
  spot-check line art and small text by eye when you do.
- **Don't claim lossless.** Images are capped at 1000 px and encoded lossy, gated by SSIM.
  Say so wherever you report sizes.
- **Verify before reporting.** "Done" means `verify.py` shows 0 broken embeds,
  `convert_errors.json` is empty or explained, the search smoke test returns hits, and
  each ZIM passes step 7.
- **Run long jobs in the background at low priority** (on Windows, set the process and its
  workers to BelowNormal) and log to a file you can tail.

## Known problems

- **convert.py can stall on Windows.** Near the end of a long run the multiprocessing pool
  has stalled with every worker at 0% CPU and no progress for hours. Check worker CPU
  before assuming it is busy. If it stalled, stop it and run `python convert.py` without
  `--force`: it converts only manuals missing from `build/outlines.json`.
- **libzim on Windows writes bad offsets past 2 GiB.** `zim.py` runs `zimfix.py --write`
  automatically, then checks the archive. To check any ZIM, run `python zimfix.py FILE.zim`.
- **The site changes.** If `crawl.py list` finds 0 publications, the sitemap or page data
  format changed. `jslit.page_data(html, marker)` pulls the SvelteKit data object out of
  the page. Find the new marker in the HTML rather than fetching disallowed endpoints.

## Android app

`android/` is a Kotlin/Compose reader built on libkiwix 2.7. Build it with
`./gradlew assembleDebug` (JDK 17+), install with adb, and copy the ZIM to
`/sdcard/Android/data/com.fieldmanualvault/files/`. The app styles pages with its own
stylesheet (`Reader.kt`), so ZIM page styling changes don't affect it.
