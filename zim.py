"""Package the Obsidian vault as a Kiwix ZIM for phones, tablets, Raspberry Pi, kiwix-serve.

    python zim.py                   # -> data/FieldManualVault.zim
    python zim.py --no-images       # text-only "lite" build
    python zim.py --current-only    # Current Doctrine collection only

Full-text (Xapian) and title indexes are built in, so search is instant on-device.
"""
import argparse
import io
import os
import re
import shutil
import time
from pathlib import Path
from urllib.parse import quote

import markdown
from libzim.writer import Creator, FileProvider, Hint, Item, StringProvider

ROOT = Path(os.environ.get('FMV_ROOT', Path(__file__).resolve().parent / 'data'))
VAULT = ROOT / 'vault'

CSS = '''
body{font:16px/1.55 -apple-system,Segoe UI,Roboto,sans-serif;max-width:52em;margin:0 auto;padding:0 14px 40px;color:#1d1d1f;background:#fff}
@media(prefers-color-scheme:dark){body{color:#ddd;background:#111}a{color:#8ab4f8}blockquote{background:#1b1b1b!important}th,td{border-color:#333!important}}
img{max-width:100%;height:auto}h1{font-size:1.5em;line-height:1.25}h2{font-size:1.25em;margin-top:1.6em}
table{border-collapse:collapse;display:block;overflow-x:auto;font-size:.92em}th,td{border:1px solid #ccc;padding:3px 6px;vertical-align:top}
blockquote{margin:1em 0;padding:.6em 1em;background:#f4f4f6;border-left:4px solid #888}
blockquote.warning{border-color:#d33}blockquote.tip{border-color:#2a7}blockquote.abstract{border-color:#46c}
.nav{font-size:.92em;margin:10px 0;opacity:.85}hr{border:0;border-top:1px solid #8884}
'''

WIKI = re.compile(r'((?<!\\)!)?(?<!\\)\[\[([^\]|#]*)(#[^\]|]*)?(?:\|([^\]]*))?\]\]')
FM = re.compile(r'\A---\n.*?\n---\n', re.S)
CALLOUT = re.compile(r'^> \[!(\w+)\][ ]?(.*)$', re.M)


def path_for(note):
    return 'n/' + note.replace(' ', '_')


def anchor(h):
    return re.sub(r'[^a-z0-9]+', '-', h.lower()).strip('-')


class Page(Item):
    def __init__(self, path, title, html, front=True):
        super().__init__()
        self._p, self._t, self._h, self._f = path, title, html.encode('utf8'), front

    def get_path(self): return self._p
    def get_title(self): return self._t
    def get_mimetype(self): return 'text/html'
    def get_contentprovider(self): return StringProvider(self._h)
    def get_hints(self): return {Hint.FRONT_ARTICLE: self._f}


class Blob(Item):
    def __init__(self, path, mime, file=None, data=None):
        super().__init__()
        self._p, self._m, self._file, self._data = path, mime, file, data

    def get_path(self): return self._p
    def get_title(self): return ''
    def get_mimetype(self): return self._m
    def get_contentprovider(self):
        return FileProvider(str(self._file)) if self._file else StringProvider(self._data)
    def get_hints(self): return {Hint.FRONT_ARTICLE: False, Hint.COMPRESS: self._m.startswith('text/')}


def render(md_text, note_paths, depth, images):
    up = '../' * depth
    body = FM.sub('', md_text, count=1)
    # callouts -> blockquote with class marker (handled after markdown)
    body = CALLOUT.sub(lambda m: f'> **{m.group(2) or m.group(1).title()}** {{:{m.group(1).lower()}}}', body)

    def wl(m):
        bang, target, frag, text = m.groups()
        if bang:
            if not images or not target.startswith('_assets/'):
                return ''
            return f'<img src="{up}{quote(target)}" loading="lazy" alt="">'
        text = text or target
        p = note_paths.get(target)
        if not p:
            return text
        return f'<a href="{up}{quote(p)}{"#" + anchor(frag[1:]) if frag else ""}">{text}</a>'
    body = WIKI.sub(wl, body)
    html = markdown.markdown(body, extensions=['tables', 'sane_lists', 'toc'],
                             extension_configs={'toc': {'slugify': lambda v, sep: anchor(v)}})
    html = re.sub(r'<blockquote>\s*<p><strong>(.*?)</strong> \{:(\w+)\}',
                  r'<blockquote class="\2"><p><strong>\1</strong>', html)
    # first and last "nav" line (Manual · Prev · Next) get a class
    html = re.sub(r'^<p>(<a [^>]*>[^<]*</a>(?: · <a [^>]*>[^<]*</a>)+)</p>', r'<p class="nav">\1</p>', html)
    return html


def wrap(title, body, depth):
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{title}</title><link rel="stylesheet" href="{"../" * depth}s/style.css"></head>'
            f'<body>{body}</body></html>')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--no-images', action='store_true')
    ap.add_argument('--current-only', action='store_true')
    ap.add_argument('-o', '--out')
    a = ap.parse_args()
    suffix = ('_current' if a.current_only else '') + ('_lite' if a.no_images else '')
    out = Path(a.out) if a.out else ROOT / f'FieldManualVault{suffix}.zim'

    files = [VAULT / 'Home.md'] + sorted((VAULT / 'Indexes').rglob('*.md')) + sorted((VAULT / 'Manuals').rglob('*.md'))
    if a.current_only:
        keep = set()
        for f in (VAULT / 'Manuals').rglob('*.md'):
            if ' - ' not in f.stem:
                head = f.read_text(encoding='utf8')[:1500]
                if 'collection: "Current Doctrine"' in head:
                    keep.add(f.parent)
        files = [f for f in files if 'Manuals' not in f.parts or f.parent in keep]
    note_paths = {f.stem: path_for(f.stem) for f in files}
    print(f'{len(files):,} notes -> {out}', flush=True)

    t0 = time.time()
    out.unlink(missing_ok=True)
    with Creator(str(out)).config_indexing(True, 'eng').config_clustersize(2 << 20) as c:
        c.set_mainpath(note_paths['Home'])
        from PIL import Image
        ico = io.BytesIO()
        img = Image.new('RGB', (48, 48), (40, 44, 36))
        img.save(ico, 'PNG')
        c.add_illustration(ico.getvalue(), 48)
        for k, v in {'Name': 'trex-field-manual-vault', 'Title': 'Field Manual Vault',
                     'Creator': 'U.S. Armed Forces', 'Publisher': 'Offline mirror (T.REX ARMS source)',
                     'Description': 'U.S. military field manuals and doctrine, offline',
                     'Language': 'eng', 'Date': time.strftime('%Y-%m-%d'),
                     'Tags': 'military;manuals;survival;doctrine'}.items():
            c.add_metadata(k, v)
        c.add_item(Blob('s/style.css', 'text/css', data=CSS.encode()))
        imgs = set()
        for i, f in enumerate(files, 1):
            md_text = f.read_text(encoding='utf8')
            depth = 1
            body = render(md_text, note_paths, depth, not a.no_images)
            m = re.search(r'^# (.+)$', md_text, re.M)
            title = f.stem if ' - ' in f.stem else (m.group(1) if m else f.stem)
            c.add_item(Page(note_paths[f.stem], title, wrap(title, body, depth)))
            if not a.no_images:
                imgs.update(re.findall(r'!\[\[(_assets/[^\]|]+)\]\]', md_text))
            if i % 5000 == 0:
                print(f'  {i:,}/{len(files):,} pages ({time.time() - t0:.0f}s)', flush=True)
        for j, rel in enumerate(sorted(imgs), 1):
            src = VAULT / rel
            if src.exists():
                mime = 'image/webp' if rel.endswith('.webp') else 'image/' + rel.rsplit('.', 1)[-1].replace('jpg', 'jpeg')
                c.add_item(Blob(rel, mime, file=src))
            if j % 50000 == 0:
                print(f'  {j:,}/{len(imgs):,} images ({time.time() - t0:.0f}s)', flush=True)
        print('finalizing (building search index)...', flush=True)
    for p in out.parent.glob(out.name + '_*.idx*'):   # index scratch libzim leaves behind
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    if os.name == 'nt' and out.stat().st_size > 2 ** 31:
        # Windows libzim loses every offset past 2 GiB; recover them from the file
        import subprocess, sys
        subprocess.run([sys.executable, str(Path(__file__).with_name('zimfix.py')), str(out), '--write'], check=True)
    print(f'done: {out} {out.stat().st_size / 1e9:.2f} GB in {time.time() - t0:.0f}s')


if __name__ == '__main__':
    main()
