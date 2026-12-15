"""Mirror the T.REX ARMS Field Manual Vault: catalog metadata + EPUB files.

    python crawl.py list    # vault sitemap -> data/slugs.json (+ landing.json)
    python crawl.py meta    # detail pages  -> raw/meta/<slug>.json
    python crawl.py refresh # move raw/meta aside to raw/meta_prev, then meta (picks up corrections)
    python crawl.py epub    # EPUB files    -> raw/epub/<branch>/<type>/<id>.epub
    python crawl.py all

Every phase is resumable: finished items are skipped on re-run.
Only the sitemap, normal HTML pages and the public file host are fetched (robots.txt
disallows /api/, __data.json and /field-manual-vault?..., so those are never touched).
EPUBs replaced by a newer upload are listed in build/epub_changed.txt so convert.py can
re-encode their images.
"""
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

import jslit

ROOT = Path(os.environ.get('FMV_ROOT', Path(__file__).resolve().parent / 'data'))
META = ROOT / 'raw' / 'meta'
EPUB = ROOT / 'raw' / 'epub'
SITE = 'https://www.trex-arms.com/field-manual-vault'
PAGES = {'all', 'faq', 'download', 'ai', 'citations'}   # sitemap entries that aren't publications
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) FieldManualVault-offline-mirror/1.0'

_local = threading.local()
_log_lock = threading.Lock()


def log(msg):
    line = f'{time.strftime("%H:%M:%S")} {msg}'
    with _log_lock:
        print(line, flush=True)
        with open(ROOT / 'crawl.log', 'a', encoding='utf8') as f:
            f.write(line + '\n')


def session():
    if not hasattr(_local, 's'):
        s = requests.Session()
        s.headers['User-Agent'] = UA
        _local.s = s
    return _local.s


def get(url, stream=False, tries=6):
    for n in range(tries):
        try:
            r = session().get(url, timeout=(20, 120), stream=stream)
            if r.status_code == 200:
                return r
            if r.status_code == 404:
                return None
            wait = 30 if r.status_code in (429, 403, 503) else 2 ** n
            log(f'HTTP {r.status_code} {url}; retry in {wait}s')
        except requests.RequestException as e:
            wait = 2 ** n
            log(f'{type(e).__name__} {url}; retry in {wait}s')
        time.sleep(wait)
    raise RuntimeError(f'gave up on {url}')


def phase_list():
    # the query-string listings are disallowed by robots.txt since the Dec 2026 expansion;
    # the vault sitemap lists every publication instead
    xml = get('https://www.trex-arms.com/sitemap-vault.xml').text
    slugs = [u.rsplit('/', 1)[1] for u in re.findall(r'<loc>(https://www\.trex-arms\.com/field-manual-vault/[^<]+)</loc>', xml)]
    slugs = [s for s in slugs if s not in PAGES]
    (ROOT / 'slugs.json').write_text(json.dumps(slugs, indent=0), encoding='utf8')
    landing = (jslit.page_data(get(SITE).text, '{type:"data",data:{landing:') or {}).get('landing')
    if landing:
        (ROOT / 'landing.json').write_text(json.dumps(landing, ensure_ascii=False), encoding='utf8')
    log(f'list done: {len(slugs)} slugs; site says {(landing or {}).get("stats", {}).get("total")}')


def phase_refresh():
    prev = ROOT / 'raw' / 'meta_prev'
    if META.exists() and not prev.exists():
        META.rename(prev)
    phase_meta()


def fetch_meta(slug):
    out = META / f'{slug}.json'
    if out.exists():
        return 'skip'
    r = get(f'{SITE}/{slug}')
    if r is None:
        return 'missing'
    data = jslit.page_data(r.text, '{type:"data",data:{pub:')
    if not data or not data.get('pub'):
        raise RuntimeError(f'no pub data in {slug}')
    tmp = out.with_suffix('.tmp')
    tmp.write_text(json.dumps(data['pub'], ensure_ascii=False), encoding='utf8')
    tmp.replace(out)
    time.sleep(0.3)
    return 'ok'


def phase_meta():
    META.mkdir(parents=True, exist_ok=True)
    slugs = list(json.loads((ROOT / 'slugs.json').read_text(encoding='utf8')))
    run_pool(fetch_meta, slugs, workers=3, label='meta')
    # also pick up editions/references that point at slugs the listing missed
    known = set(slugs)
    extra = set()
    for p in META.glob('*.json'):
        pub = json.loads(p.read_text(encoding='utf8'))
        for e in pub.get('editions') or []:
            extra.add(e.get('slug'))
        for r in pub.get('references') or []:
            extra.add(r.get('slug'))
        for c in pub.get('cited_by') or []:
            extra.add(c.get('slug'))
    extra = sorted(s for s in extra - known if s)
    if extra:
        log(f'meta: {len(extra)} extra slugs found via links')
        run_pool(fetch_meta, extra, workers=3, label='meta-extra')


def epub_path(pub):
    url = pub['epub_url']
    rel = url.split('/epub/', 1)[1]
    return EPUB / rel


def fetch_epub(pub):
    if not pub.get('epub_url'):
        return 'no-epub'
    dest = epub_path(pub)
    want = next((a.get('file_size') for a in pub.get('assets') or [] if a.get('format') == 'epub'), None)
    # served files run a few KB larger than the listed size, so allow 2% slack
    if dest.exists() and (not want or abs(dest.stat().st_size - want) <= max(16384, want * 0.02)):
        return 'skip'
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix('.part')
    r = get(pub['epub_url'], stream=True)
    if r is None:
        return 'missing'
    with open(tmp, 'wb') as f:
        for chunk in r.iter_content(1 << 20):
            f.write(chunk)
    replaced = dest.exists()
    tmp.replace(dest)
    if replaced:
        with _log_lock, open(ROOT / 'build' / 'epub_changed.txt', 'a', encoding='utf8') as f:
            f.write(pub['id'] + '\n')
    return 'ok'


def phase_epub():
    pubs = [json.loads(p.read_text(encoding='utf8')) for p in sorted(META.glob('*.json'))]
    # one file per unique epub URL
    seen, todo = set(), []
    for p in pubs:
        u = p.get('epub_url')
        if u and u not in seen:
            seen.add(u)
            todo.append(p)
    total = sum(next((a.get('file_size') or 0 for a in p.get('assets') or [] if a.get('format') == 'epub'), 0) for p in todo)
    log(f'epub: {len(todo)} files, {total / 1e9:.1f} GB expected')
    run_pool(fetch_epub, todo, workers=4, label='epub')


def run_pool(fn, items, workers, label):
    done, stats, t0 = 0, {}, time.time()
    with ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(fn, it): it for it in items}
        for f in as_completed(futs):
            done += 1
            try:
                k = f.result()
            except Exception as e:
                k = 'error'
                log(f'{label} ERROR {futs[f] if isinstance(futs[f], str) else futs[f].get("slug")}: {e}')
            stats[k] = stats.get(k, 0) + 1
            if done % 100 == 0 or done == len(items):
                log(f'{label} {done}/{len(items)} {stats} {time.time() - t0:.0f}s')


if __name__ == '__main__':
    ROOT.mkdir(parents=True, exist_ok=True)
    phase = sys.argv[1] if len(sys.argv) > 1 else 'all'
    for name in (['list', 'refresh', 'epub'] if phase == 'all' else [phase]):
        globals()[f'phase_{name}']()
