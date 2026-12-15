"""Convert the mirrored EPUBs + metadata into an Obsidian vault.

    python convert.py [--only SLUG ...] [--workers N] [--no-images]

Layout (under data/vault):
    Home.md                                  entry point
    Indexes/                                 function / branch / type / collection / echelon MOCs,
                                             most-cited, gaps (cited but not in the vault)
    Manuals/<Branch>/<TYPE>/<KEY>/<KEY> <Title>.md   overview note (metadata, contents,
                                             editions, cites, cited-by, related)
    Manuals/<Branch>/<TYPE>/<KEY>/<KEY> - NN <Chapter>.md   one note per EPUB chapter
    _assets/<id>/*.avif|webp                 figures, recompressed for small devices

Also writes build/sections/<slug>.jsonl (plain text per section) for search.py.
"""
import argparse
import hashlib
import io
import json
import os
import posixpath
import re
import shutil
import sys
import time
import zipfile
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

import warnings

from bs4 import BeautifulSoup, NavigableString, Tag, XMLParsedAsHTMLWarning
from lxml import etree
from markdownify import MarkdownConverter

ROOT = Path(os.environ.get('FMV_ROOT', Path(__file__).resolve().parent / 'data'))
META = ROOT / 'raw' / 'meta'
EPUB = ROOT / 'raw' / 'epub'
VAULT = ROOT / 'vault'
ASSETS = VAULT / '_assets'
SECTIONS = ROOT / 'build' / 'sections'
DEDUPE = ROOT / 'build' / 'dedupe.json'   # image path without ext -> identical copy kept (dedupe.py)
SAME_IMG = json.loads(DEDUPE.read_text(encoding='utf8')) if DEDUPE.exists() else {}
SITE = 'https://www.trex-arms.com/field-manual-vault'

BRANCH = {'army': 'Army', 'usmc': 'Marine Corps', 'joint': 'Joint', 'af': 'Air Force', 'navy': 'Navy'}
COLLECTION = {'current': 'Current Doctrine', 'recent-archive': 'Recent Archive',
              'lessons-learned': 'Lessons Learned', 'historic': 'Historic'}
COLL_ORDER = ['current', 'recent-archive', 'lessons-learned', 'historic']
MONTHS = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()
warnings.filterwarnings('ignore', category=XMLParsedAsHTMLWarning)
SPLIT_CHARS = 150_000   # chapters longer than this are split at their H2s
IMG_MAX = 1000
IMG_QUALITIES = tuple(range(30, 95, 5))   # AVIF: lowest one that passes both gates wins
IMG_SSIM = 0.985               # ~visually lossless at reading size
IMG_SSIM_DETAIL = 0.98        # same, scored only where there are lines/text (worst cases checked by eye)
IMG_EXTS = ('.avif', '.webp')
LINEART = 0.90                 # share of near-black/white pixels that makes a gray image line art

# ---------------------------------------------------------------- titles
# Ported from the site's own title formatter so names match what it shows.
_SMALL = set('a an and as at but by for from in into nor of on or per the to vs via with'.split())
_ACR = set('''US U.S. USA USMC USAF USN NATO MTTP TTP TTPS CBRN NBC CBRNE JTF MAGTF BCT SOF ARSOF
IED ROE UAS SUAS C-SUAS MOUT OPFOR EOD CSS ISR EW IPB MDMP TLP AAR PMCS SERE NCO NCOS CTCP HUMINT
SIGINT GEOINT OSINT CI LAAD MLRS HIMARS TOW FID COIN MEDEVAC CASEVAC TCCC DSCA NEO JFC JIIM C2
C4I RSOI HQ ADA SHORAD EMS IO MISO PSYOP PSYOPS OCONUS CONUS SBCT IBCT ABCT HBCT BSB MP MI MOS UAV
LRS LRSU ATGM RPG DOD JTAC FAC CAS SOP TACSOP QRF MEU MEF MLG JAAT FARP MANPADS II III IV VI VII
VIII IX XI XII WWII POW POWS GPS MM
FM FMFM FMFRP ATP ATTP ADP ADRP AR TC TM TB ST STP GTA JP DA PAM MCDP MCRP MCWP MCTP MCIP NWP NTTP
AFDP AFDD AFH AFI AFTTP AFMAN CALL'''.split())


_LETTERED = re.compile(r"\b(Appendix|Annex|Enclosure|Tab) ([a-z])\b(?!['\u2019])")


def title_case(s):
    # "Appendix a" -> "Appendix A": the small-word rule must not touch lettered parts
    return _LETTERED.sub(lambda m: f'{m.group(1)} {m.group(2).upper()}', _title_case(s))


def _title_case(s):
    if not s:
        return ''
    n = re.sub(r'(?<![A-Z]\.[A-Z])\.$', '', str(s).strip())
    upper = n == n.upper()
    parts = re.split(r'(\s+)', n)
    last = len(parts) - 1
    key = lambda w: re.sub(r'[,:;]', '', w.lower())
    after_colon = lambda i: bool(re.search(r'[:\u2014\u2013-]$', parts[i - 2] if i >= 2 else ''))
    if not upper:
        words = [w for w in parts if re.match(r'[A-Za-z]', w) and key(w) not in _SMALL]
        if sum(1 for w in words if re.match(r'[a-z]', w)) * 2 < len(words):
            return ''.join(w.lower() if 0 < i < last and re.fullmatch(r'[A-Z][a-z]+[,:;]?', w)
                           and key(w) in _SMALL and not after_colon(i) else w
                           for i, w in enumerate(parts))
    out = []
    for i, w in enumerate(parts):
        if re.fullmatch(r'\s+', w) or (not upper and re.search(r'[A-Z].*[A-Z]|[a-z][A-Z]|\d', w)):
            out.append(w)
            continue
        lo = w.lower()
        up = lo.upper()
        if re.sub(r'[,:;()]', '', up) in _ACR or re.search(r'\d', lo):
            out.append(up)
        elif i not in (0, last) and key(lo) in _SMALL and not after_colon(i):
            out.append(lo)
        else:
            out.append(re.sub(r'(^|[-/(\u201c"])([a-z])', lambda m: m.group(1) + m.group(2).upper(), lo))
    return ''.join(out)


def fn_label(slug):
    s = re.sub(r'\b([a-z])', lambda m: m.group(1).upper(), (slug or 'uncategorized').replace('-', ' '))
    return re.sub(r'\b(Cbrn|Tccc)\b', lambda m: m.group(1).upper(), s)


def safe(name, limit=110):
    name = name.replace('\ufffd', '-')
    name = re.sub(r'[\\/:*?"<>|#^\[\]]', ' ', name)
    name = re.sub(r'\s+', ' ', name).strip().rstrip(' .')
    if len(name) > limit:
        name = name[:limit].rsplit(' ', 1)[0].rstrip(' .,-')
    return name


def unique(name, slug, limit=110):
    """safe(name), cut short enough to end in a tag that is unique per publication."""
    tag = f" ({hashlib.md5(slug.encode()).hexdigest()[:6]})"
    return safe(name, limit - len(tag)) + tag


def heading_ref(h):
    return re.sub(r'\s+', ' ', re.sub(r'[#|^\[\]:\\]', ' ', h)).strip()


def fix_text(s):
    return s.replace(' \ufffd ', ' \u2013 ').replace('\ufffd', '\u2013') if s else s


def nice_date(p):
    d = p.get('edition_date') or ''
    m = re.match(r'(\d{4})-(\d{2})', d)
    return f'{MONTHS[int(m.group(2)) - 1]} {m.group(1)}' if m else (str(p.get('edition_year') or 'Undated'))


def yaml_val(v):
    if isinstance(v, list):
        return '[' + ', '.join(yaml_val(x) for x in v) + ']'
    if isinstance(v, bool) or v is None:
        return json.dumps(v)
    if isinstance(v, (int, float)):
        return str(v)
    return json.dumps(str(v), ensure_ascii=False)


def frontmatter(d):
    lines = ['---']
    for k, v in d.items():
        if v is None or v == [] or v == '':
            continue
        lines.append(f'{k}: {yaml_val(v)}')
    lines.append('---')
    return '\n'.join(lines) + '\n'


def link(target, text=None):
    return f'[[{target}|{text}]]' if text and text != target else f'[[{target}]]'


# ---------------------------------------------------------------- catalog
def load_catalog():
    pubs = {}
    for p in sorted(META.glob('*.json')):
        pub = json.loads(p.read_text(encoding='utf8'))
        pubs[pub['slug']] = pub
    # note keys: "<designation> (<year>)", widened to YYYY-MM then id on collision
    groups = defaultdict(list)
    for p in pubs.values():
        groups[(p['designation'], p.get('edition_year') or 'Undated')].append(p)
    for (desig, yr), ps in groups.items():
        for p in ps:
            if len(ps) == 1:
                ed = str(yr)
            else:
                ed = (p.get('edition_date') or str(yr))[:7]
            p['_key'] = safe(f'{desig} ({ed})')
    seen = Counter(p['_key'] for p in pubs.values())
    for p in pubs.values():
        if seen[p['_key']] > 1:
            p['_key'] = safe(f"{p['designation']} ({p['id']})")
    # long names are cut at 110 characters, which can cut off what told them apart
    seen = Counter(p['_key'] for p in pubs.values())
    for p in pubs.values():
        if seen[p['_key']] > 1:
            p['_key'] = unique(p['designation'], p['slug'])
    for p in pubs.values():
        p['_title'], p['_also'] = split_title(p)
        p['_note'] = safe(f"{p['_key']} {p['_title']}")
    seen = Counter(p['_note'] for p in pubs.values())
    for p in pubs.values():
        if seen[p['_note']] > 1:
            p['_note'] = unique(f"{p['_key']} {p['_title']}", p['slug'])
    for p in pubs.values():
        p['_dir'] = f"Manuals/{BRANCH.get(p['branch'], p['branch'])}/{safe(p['pub_type'] or 'Other')}/{p['_key']}"
    # edition series: union of each pub's editions list
    series = {}
    for p in pubs.values():
        members = {e['slug'] for e in p.get('editions') or [] if e.get('slug') in pubs} | {p['slug']}
        sid = min(members)
        for s in members:
            sid = min(sid, series.get(s, s))
        for s in members:
            series[s] = sid
    by_series = defaultdict(list)
    for s, sid in series.items():
        by_series[sid].append(pubs[s])
    for ps in by_series.values():
        ps.sort(key=lambda p: (p.get('edition_date') or str(p.get('edition_year') or '0000')))
        latest = ps[-1]
        for p in ps:
            p['_series'] = [q['slug'] for q in ps]
            p['_latest'] = latest['slug']
    # designation -> preferred note (latest edition) for in-text autolinking
    desig = {}
    for p in pubs.values():
        d = norm_desig(p['designation'])
        cur = desig.get(d)
        if cur is None or pubs[p['_latest']]['slug'] == p['slug']:
            desig[d] = p['slug']
    for p in pubs.values():
        for d in p['_also']:
            desig.setdefault(norm_desig(d), p['_latest'])
    return pubs, desig


_DUAL = re.compile(r'[A-Z]{2,}(?: [A-Z]{2,})? ?\d[\w.\-]*\w')


def split_title(p):
    """'DESERT OPERATIONS {MCTP 12-10D}' -> ('Desert Operations', ['MCTP 12-10D'])"""
    raw = fix_text(p.get('title') or '').strip()
    also = []
    m = re.search(r'\s*[{(\[]\s*(?=[A-Z]{2,}(?: [A-Z]{2,})? ?\d)', raw)
    if m and m.start() > 3:
        also = [d for d in _DUAL.findall(raw[m.start():]) if norm_desig(d) != norm_desig(p['designation'])]
        if also:
            raw = raw[:m.start()].rstrip(' ,;:-')
    return title_case(raw) or p['designation'], list(dict.fromkeys(also))


def norm_desig(s):
    s = s.upper().replace('\u2011', '-').replace('\u2013', '-')
    s = re.sub(r'\s+', ' ', s).strip().rstrip('.')
    s = re.sub(r'^([A-Z]+(?: [A-Z]+)?)\s*(?=\d)', r'\1 ', s)
    return s


def related(pubs):
    """Bibliographic coupling + co-citation + direct citation, across distinct series."""
    refs = {s: {r['slug'] for r in p.get('references') or [] if r.get('slug') in pubs} for s, p in pubs.items()}
    cby = {s: {c['slug'] for c in p.get('cited_by') or [] if c.get('slug') in pubs} for s, p in pubs.items()}
    citing = defaultdict(set)   # ref -> pubs citing it
    for s, rs in refs.items():
        for r in rs:
            citing[r].add(s)
    out = {}
    for s, p in pubs.items():
        score = Counter()
        mine = set(p['_series'])
        for r in refs[s]:                       # coupling: we cite the same things
            for other in citing[r]:
                score[other] += 1
        for c in cby[s]:                        # co-citation: cited together
            for other in refs.get(c, ()):
                score[other] += 1
        for d in refs[s] | cby[s]:              # direct link
            score[d] += 3
        best, used = [], set()
        for o, sc in score.most_common():
            if o in mine or sc < 3:
                continue
            sid = pubs[o]['_latest']
            if sid in used:
                continue
            same_fn = pubs[o].get('functional_category') == p.get('functional_category')
            best.append((o, sc + (2 if same_fn else 0)))
            used.add(sid)
            if len(best) >= 24:
                break
        best.sort(key=lambda t: -t[1])
        out[s] = [o for o, _ in best[:8]]
    return out


# ---------------------------------------------------------------- EPUB -> markdown
class MD(MarkdownConverter):
    def convert_figure(self, el, text, *args, **kwargs):
        return '\n\n' + text.strip() + '\n\n'

    def convert_figcaption(self, el, text, *args, **kwargs):
        t = text.strip()
        return f'\n*{t}*\n' if t else ''

    def convert_img(self, el, text, *args, **kwargs):
        src = el.get('data-vault', '')
        return f'![[{src}]]' if src else ''

    def convert_a(self, el, text, *args, **kwargs):
        href = el.get('data-wiki')
        if href:
            return f'[[{href}|{text.strip()}]]' if text.strip() else ''
        h = el.get('href') or ''
        if h.startswith(('http://', 'https://', 'mailto:')):
            return super().convert_a(el, text, *args, **kwargs)
        return text


def md(html_el):
    return MD(heading_style='ATX', bullets='-', escape_underscores=False, escape_asterisks=False,
              strip=['span', 'nav', 'sup']).convert_soup(html_el)


DESIG_RE = None
_G = {}


def init_worker(desig, notes):
    global DESIG_RE
    _G['desig'], _G['notes'] = desig, notes
    DESIG_RE = build_desig_re(desig)


def build_desig_re(desig):
    prefixes = sorted({d.split(' ')[0] for d in desig if re.match(r'[A-Z]', d)} |
                      {' '.join(d.split(' ')[:2]) for d in desig if re.match(r'[A-Z]+ [A-Z]+ \d', d)},
                      key=len, reverse=True)
    alt = '|'.join(re.escape(p) for p in prefixes if len(p) >= 2)
    return re.compile(rf'\b(?:{alt})[ \u00a0]?\d[\dA-Z]*(?:[.\-/]\d[\dA-Z]*)*(?:[ ][A-Z]\d?\b)?')


def opf_spine(z):
    c = etree.fromstring(z.read('META-INF/container.xml'))
    opf = c.find('.//{*}rootfile').get('full-path')
    o = etree.fromstring(z.read(opf))
    base = posixpath.dirname(opf)
    man = {i.get('id'): (posixpath.normpath(posixpath.join(base, i.get('href'))), i.get('media-type'),
                         i.get('properties') or '') for i in o.find('{*}manifest')}
    spine = []
    for ref in o.find('{*}spine'):
        href, mt, props = man.get(ref.get('idref'), (None, None, ''))
        if href and 'html' in (mt or '') and 'nav' not in props:
            spine.append(href)
    return spine


def _box(a, k=7):
    import numpy as np
    # float64: float32 running sums of squared pixels lose the small windowed differences
    c = np.cumsum(np.cumsum(np.pad(a, ((1, 0), (1, 0))), 0, dtype=np.float64), 1)
    return (c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]) / (k * k)


def ssim_to(a):
    """SSIM against a fixed uint8 grayscale reference (box window): f(b) -> (mean SSIM, mean SSIM over
    windows with lines/text). Blank paper scores perfectly, so on sparse diagrams the plain mean
    hides smudging at the lines."""
    import numpy as np
    if min(a.shape) < 8:
        return lambda b: (1.0, 1.0)
    a = a.astype(np.float64)
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    ma = _box(a)
    va = _box(a * a) - ma * ma
    detail = va > 25
    use_detail = detail.mean() > 0.005

    def f(b):
        b = b.astype(np.float64)
        mb = _box(b)
        vb, cov = _box(b * b) - mb * mb, _box(a * b) - ma * mb
        m = ((2 * ma * mb + c1) * (2 * cov + c2)) / ((ma * ma + mb * mb + c1) * (va + vb + c2))
        g = float(m.mean())
        return g, float(m[detail].mean()) if use_detail else g
    return f


def ssim(a, b):
    return ssim_to(a)(b)


def is_gray(im):
    import numpy as np
    rgb = np.asarray(im.convert('RGB').resize((min(256, im.width), min(256, im.height))), dtype=np.int16)
    d = np.maximum(np.abs(rgb[..., 0] - rgb[..., 1]), np.abs(rgb[..., 1] - rgb[..., 2]))
    return np.percentile(d, 99.5) <= 16 and d.mean() < 4


def encode_image(data):
    """Smallest encoding that passes the SSIM gates vs the (resized) source -> (bytes, ext).
    AVIF: lowest passing quality found with the fast encoder, then re-encoded with the slow one.
    Gray line art may drop to 4-16 gray levels as lossless WebP, other gray images to 16-32;
    the smaller passing file wins."""
    import numpy as np
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = 400_000_000
    im = Image.open(io.BytesIO(data))
    if im.mode in ('P', 'LA', 'PA', '1'):
        im = im.convert('RGBA' if im.mode != '1' else 'L')
    elif im.mode not in ('RGB', 'RGBA', 'L'):
        im = im.convert('RGB')
    im.thumbnail((IMG_MAX, IMG_MAX))
    if im.mode != 'L' and 'A' not in im.mode and is_gray(im):
        im = im.convert('L')
    ref = np.asarray(im.convert('L'))

    def enc(img, fmt, **kw):
        buf = io.BytesIO()
        img.save(buf, fmt, **kw)
        return buf.getvalue()

    score = ssim_to(ref)

    def passes(b):
        g, d = score(np.asarray(Image.open(io.BytesIO(b)).convert('L')))
        return g >= IMG_SSIM and d >= IMG_SSIM_DETAIL

    # lowest passing quality, scanning up (passing isn't monotonic in quality, so no bisection);
    # the top one stands if none passes
    for hi, q in enumerate(IMG_QUALITIES):
        avif = enc(im, 'AVIF', quality=q, speed=8)
        if passes(avif):
            break
    for q in IMG_QUALITIES[max(0, hi - 1):hi + 1]:   # the slow encoder often passes a step lower
        b = enc(im, 'AVIF', quality=q, speed=4)
        if len(b) < len(avif) and passes(b):
            avif = b
            break
    picks = [(avif, '.avif')]
    if im.mode == 'L':
        line = ((ref < 48) | (ref > 207)).mean() >= LINEART
        for levels in ((4, 8, 16) if line else (16, 32)):
            step = 255 / (levels - 1)
            q_im = im.point(lambda v: int(round(round(v / step) * step)))
            ll = enc(q_im, 'WEBP', lossless=True, quality=50, method=4)
            if passes(ll):
                picks.append((ll, '.webp'))
                break
    return min(picks, key=lambda p: len(p[0]))


def save_image(data, stem):
    """Encode and write <stem>.<ext>; returns the ext."""
    best, ext = encode_image(data)
    tmp = Path(str(stem) + '.tmp')
    tmp.write_bytes(best)
    tmp.replace(str(stem) + ext)
    return ext


def heading_text(el):
    return fix_text(re.sub(r'\s+', ' ', el.get_text(' ', strip=True)))


def convert_one(job):
    """Worker: one manual -> chapter notes, images, section text. Returns chapter outline."""
    p, images = job['pub'], job['images']
    desig_map, notes = _G['desig'], _G['notes']
    src = EPUB / p['epub_url'].split('/epub/', 1)[1]
    out_dir = VAULT / p['_dir']
    out_dir.mkdir(parents=True, exist_ok=True)
    asset_dir = ASSETS / p['id']
    ref_slugs = {norm_desig(r['designation']): r['slug'] for r in p.get('references') or [] if r.get('slug')}
    self_series = set(p['_series'])

    z = zipfile.ZipFile(src)
    names = set(z.namelist())
    img_done = {}

    def vault_img(doc_href, src_attr):
        path = posixpath.normpath(posixpath.join(posixpath.dirname(doc_href), src_attr.split('#')[0]))
        if path in img_done:
            return img_done[path]
        if path not in names:
            img_done[path] = ''
            return ''
        stem = posixpath.splitext(posixpath.basename(path))[0]
        key = f'_assets/{p["id"]}/{stem}'
        rel = SAME_IMG.get(key) or next((key + e for e in IMG_EXTS if (VAULT / (key + e)).exists()), None)
        if images and not rel:
            asset_dir.mkdir(parents=True, exist_ok=True)
            try:
                rel = key + save_image(z.read(path), VAULT / key)
            except Exception:
                rel = key + posixpath.splitext(path)[1]
                (VAULT / rel).write_bytes(z.read(path))
        img_done[path] = rel if images else ''
        return img_done[path]

    # ---- parse spine docs
    docs = []
    for href in opf_spine(z):
        if href not in names:
            continue
        soup = BeautifulSoup(z.read(href), 'lxml')
        body = soup.body
        if body is None:
            continue
        docs.append((href, body))

    # ---- chapter units: one per spine doc, oversized ones split at H2/H3/H4, then by size
    units = []   # (title, [elements], doc_href)
    for href, body in docs:
        h = body.find(['h1', 'h2', 'h3'])
        title = heading_text(h) if h else ''
        if text_size([body]) > SPLIT_CHARS:
            units += [(t, els, href) for t, els in chunk_units(title, flatten_sections(body))]
        else:
            units.append((title, [body], href))
    units = [u for u in units if not is_boilerplate(u[1])] or units
    # merge tiny front-matter units (cover, title page) into the next one
    merged = []
    for u in units:
        prev = merged[-1] if merged else None
        if prev and text_size(prev[1]) < 400 and (not prev[0] or len(merged) <= 2) \
                and not prev[0].lower().startswith(('chapter', 'appendix')):
            merged.pop()
            merged.append((u[0] or prev[0], prev[1] + u[1], u[2]))
        else:
            merged.append(u)
    units = merged or [('Text', [], '')]

    # ---- names for chapter notes
    chapter_names = []
    for i, (title, _, _) in enumerate(units, 1):
        t = title_case(title) if title and title == title.upper() else title
        if t and norm_desig(t).startswith(norm_desig(p['designation'])):
            t = 'Title Page'
        t = t or ('Front Matter' if i == 1 else f'Part {i}')
        chapter_names.append((safe(f"{p['_key']} - {i:02d} {t}", 140), t))
    doc_to_note = {}
    for (title, els, href), (nm, _) in zip(units, chapter_names):
        doc_to_note.setdefault(href, nm)

    overview = p['_note']
    outline, sections_out = [], []
    for idx, ((title, els, href), (nm, disp)) in enumerate(zip(units, chapter_names)):
        holder = BeautifulSoup('<div></div>', 'lxml').div
        for el in els:
            holder.append(el.extract() if el.parent else el)
        # images
        for img in holder.find_all('img'):
            img['data-vault'] = vault_img(href, img.get('src') or '')
        for fc in holder.find_all('figcaption'):
            img = fc.find_previous_sibling('img')
            if img is not None and (img.get('alt') or '').strip() == fc.get_text(strip=True):
                img['alt'] = ''
        # internal links between chapters
        for a in holder.find_all('a', href=True):
            h = a['href']
            if h.startswith(('http', 'mailto')):
                continue
            target = posixpath.normpath(posixpath.join(posixpath.dirname(href), h.split('#')[0])) if h.split('#')[0] else href
            if target in doc_to_note and doc_to_note[target] != nm:
                a['data-wiki'] = doc_to_note[target]
        # autolink designations (first mention per target per note)
        linked = set()
        for tn in list(holder.find_all(string=True)):
            if not isinstance(tn, NavigableString) or tn.parent.name in ('a', 'h1', 'script', 'style'):
                continue
            s = str(tn)
            if not DESIG_RE.search(s):
                continue
            pieces, last = [], 0
            for m in DESIG_RE.finditer(s):
                d = norm_desig(m.group())
                slug = ref_slugs.get(d) or desig_map.get(d)
                if not slug and ' ' in d and re.search(r' [A-Z]\d?$', d):
                    d2 = d.rsplit(' ', 1)[0]
                    slug = ref_slugs.get(d2) or desig_map.get(d2)
                if not slug or slug in self_series or slug in linked or slug not in notes:
                    continue
                linked.add(slug)
                pieces.append(s[last:m.start()])
                a = holder.new_tag('a')
                a['data-wiki'] = notes[slug]
                a.string = m.group()
                pieces.append(a)
                last = m.end()
            if pieces:
                pieces.append(s[last:])
                new = []
                for piece in pieces:
                    new.append(NavigableString(piece) if isinstance(piece, str) else piece)
                tn.replace_with(*new)
        # first heading becomes the note title
        first_h = holder.find(['h1', 'h2', 'h3'])
        if first_h is not None and heading_text(first_h) == title:
            first_h.decompose()
        body_md = fix_text(md(holder))
        body_md = re.sub(r'\n{3,}', '\n\n', body_md).strip()
        # "[FM 3-21.8]" in the source would otherwise become "[[[...]]]"
        body_md = body_md.replace('[[[', '\\[[[').replace(']]]', ']]\\]')
        # a literal "!" right before an autolink would turn it into an embed
        body_md = re.sub(r'!(?=\[\[(?!_assets/))', r'\\!', body_md)
        prev_nm = chapter_names[idx - 1][0] if idx > 0 else None
        next_nm = chapter_names[idx + 1][0] if idx + 1 < len(chapter_names) else None
        nav = [link(overview, p['designation'])]
        if prev_nm:
            nav.append(link(prev_nm, '\u2190 Prev'))
        if next_nm:
            nav.append(link(next_nm, 'Next \u2192'))
        fm = frontmatter({
            'manual': p['designation'], 'edition': nice_date(p), 'chapter': idx + 1,
            'collection': p.get('collection'),
            'tags': ['fmv/chapter', f"function/{p.get('functional_category') or 'uncategorized'}"],
        })
        text = f"{fm}\n{' \u00b7 '.join(nav)}\n\n# {disp}\n\n{body_md}\n\n---\n{' \u00b7 '.join(nav)}\n"
        (out_dir / f'{nm}.md').write_text(text, encoding='utf8')
        subs = [heading_text(h) for h in holder.find_all('h2')] if holder else []
        outline.append({'note': nm, 'title': disp, 'subs': [s for s in subs if s][:40]})
        # section text for search index
        for sec_title, sec_text in split_sections(body_md, disp):
            sections_out.append({'slug': p['slug'], 'note': nm, 'chapter': disp, 'heading': sec_title,
                                 'text': sec_text})
    SECTIONS.mkdir(parents=True, exist_ok=True)
    with open(SECTIONS / f"{p['slug']}.jsonl", 'w', encoding='utf8') as f:
        for s in sections_out:
            f.write(json.dumps(s, ensure_ascii=False) + '\n')
    return p['slug'], outline


def text_size(els):
    return sum(len(e.get_text()) if isinstance(e, Tag) else len(str(e)) for e in els)


def chunk_units(title, blocks):
    """Split a list of block elements into note-sized units, preferring heading boundaries."""
    if text_size(blocks) <= SPLIT_CHARS:
        return [(title, blocks)]
    for tag in ('h2', 'h3', 'h4'):
        parts, cur_t, cur = [], title, []
        for e in blocks:
            if isinstance(e, Tag) and e.name == tag and cur and text_size(cur) > 2000:
                parts.append((cur_t, cur))
                ht = heading_text(e)
                cur_t, cur = (f'{title} – {ht}' if title and ht != title else ht or title), []
            cur.append(e)
        if cur:
            parts.append((cur_t, cur))
        if len(parts) > 1:
            return [u for t, els in parts for u in chunk_units(t, els)]
    # no usable headings: cut at block boundaries
    parts, cur, k = [], [], 1
    for e in blocks:
        cur.append(e)
        if text_size(cur) > SPLIT_CHARS * 0.7:
            parts.append((f'{title} (part {k})' if title else f'Part {k}', cur))
            cur, k = [], k + 1
    if cur:
        parts.append((f'{title} (part {k})' if title and k > 1 else title or f'Part {k}', cur))
    return parts


def is_boilerplate(els):
    t = ' '.join(e.get_text(' ') for e in els)
    return len(t) < 1200 and 'This EPUB was converted from the original PDF' in t


def flatten_sections(body):
    """Yield top-level block elements, unwrapping pandoc <section> wrappers."""
    out = []

    def walk(node):
        for c in list(node.children):
            if isinstance(c, Tag) and c.name in ('section', 'div', 'article', 'main'):
                walk(c)
            elif isinstance(c, Tag) or (isinstance(c, NavigableString) and c.strip()):
                out.append(c)
    walk(body)
    return out


def split_sections(body_md, chapter):
    parts = re.split(r'^(#{1,3} .+)$', body_md, flags=re.M)
    cur_h, buf = chapter, parts[0]
    out = []
    for i in range(1, len(parts), 2):
        if buf.strip():
            out.append((cur_h, plain(buf)))
        cur_h, buf = parts[i].lstrip('# ').strip(), parts[i + 1] if i + 1 < len(parts) else ''
    if buf.strip():
        out.append((cur_h, plain(buf)))
    return out


def plain(s):
    s = re.sub(r'!\[\[[^\]]*\]\]', '', s)
    s = re.sub(r'\[\[[^\]|]*\|([^\]]*)\]\]', r'\1', s)
    s = re.sub(r'\[\[([^\]]*)\]\]', r'\1', s)
    s = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', s)
    s = re.sub(r'[*_`|>#]+', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


# ---------------------------------------------------------------- overview + index notes
def pub_line(p, purpose=True):
    bits = f"{link(p['_note'], p['designation'])} \u2014 {p['_title']} ({nice_date(p)}, {p.get('page_count') or '?'} pp)"
    if purpose and p.get('purpose'):
        pur = fix_text(p['purpose'])
        pur = pur if len(pur) < 180 else pur[:180].rsplit(' ', 1)[0] + '\u2026'
        bits += f' \u2014 {pur}'
    return '- ' + bits


def write_overview(p, pubs, outline, rel):
    fn = p.get('functional_category') or 'uncategorized'
    latest = pubs[p['_latest']]
    is_latest = latest['slug'] == p['slug']
    aliases = [p['designation'], p['_title']] + p['_also'] if is_latest else [f"{p['designation']} ({p.get('edition_year') or 'undated'})"]
    tags = ['fmv/manual', f"branch/{p['branch']}", f"type/{(p['pub_type'] or 'other').lower()}",
            f"function/{fn}", f"collection/{p.get('collection')}"]
    if p.get('echelon'):
        tags.append(f"echelon/{p['echelon']}")
    if is_latest:
        tags.append('fmv/latest-edition')
    fm = frontmatter({
        'aliases': aliases, 'designation': p['designation'], 'title': p['_title'], 'also': p['_also'],
        'branch': BRANCH.get(p['branch'], p['branch']), 'type': p['pub_type'],
        'edition': p.get('edition_date') or p.get('edition_year'), 'year': p.get('edition_year'),
        'change': p.get('change_level'), 'collection': COLLECTION.get(p.get('collection'), p.get('collection')),
        'status': p.get('status'), 'function': fn_label(fn), 'echelon': p.get('echelon'),
        'proponent': p.get('proponent'), 'pages': p.get('page_count'),
        'cited_by_count': len(p.get('cited_by') or []), 'latest_edition': is_latest,
        'source': f"{SITE}/{p['slug']}", 'pdf': p.get('pdf_url'), 'tags': tags,
    })
    L = [fm, f"# {p['designation']} \u2014 {p['_title']}", '']
    meta = [f"**{BRANCH.get(p['branch'], p['branch'])}** {p['pub_type']}", nice_date(p),
            f"{p.get('page_count') or '?'} pages", link(f'Collection - {COLLECTION.get(p.get("collection"), p.get("collection"))}', COLLECTION.get(p.get('collection'), p.get('collection'))),
            link(f'Function - {fn_label(fn)}', fn_label(fn))]
    if p.get('echelon'):
        meta.append(link(f"Echelon - {fn_label(p['echelon'])}", fn_label(p['echelon'])))
    if p.get('proponent'):
        meta.append(f"Proponent: {p['proponent']}")
    L += [' \u00b7 '.join(meta), '']
    if not is_latest:
        L += [f"> [!warning] Superseded\n> A newer edition is in the vault: {link(latest['_note'], latest['designation'] + ' (' + nice_date(latest) + ')')}", '']
    if p.get('purpose'):
        L += ['> [!abstract] Purpose', '> ' + fix_text(p['purpose']).replace('\n', '\n> '), '']
    L += ['## Contents', '']
    if outline:
        for ch in outline:
            L.append(f"- {link(ch['note'], ch['title'])}")
            for s in ch['subs'][:15]:
                L.append(f"    - {link(ch['note'] + '#' + heading_ref(s), s)}")
    else:
        L.append(f"*No EPUB text available.* [PDF]({p.get('pdf_url')})")
    L.append('')
    if len(p['_series']) > 1:
        L += ['## Editions', '']
        for s in p['_series'][::-1]:
            q = pubs[s]
            mark = ' \u2190 this note' if s == p['slug'] else (' (latest)' if s == p['_latest'] else '')
            L.append(f"- {link(q['_note'], q['designation'] + ' \u2014 ' + nice_date(q))} \u00b7 {COLLECTION.get(q.get('collection'), '')}{mark}")
        L.append('')
    rel_pubs = [pubs[s] for s in rel if s in pubs]
    if rel_pubs:
        L += ['## Related', '*Manuals that cite, are cited by, or share references with this one.*', '']
        L += [pub_line(q, purpose=False) for q in rel_pubs] + ['']
    refs = p.get('references') or []
    if refs:
        L += ['## References', f'*Publications this manual cites ({len(refs)}), most-cited first.*', '']
        for r in sorted(refs, key=lambda r: -(r.get('count') or 0)):
            n = f" \u00d7{r['count']}" if (r.get('count') or 0) > 1 else ''
            if r.get('slug') in pubs:
                q = pubs[r['slug']]
                L.append(f"- {link(q['_note'], r['designation'])} \u2014 {q['_title']}{n}")
            else:
                L.append(f"- {r['designation']}{' \u2014 ' + title_case(r['title']) if r.get('title') else ''}{n} *(not in vault)*")
        L.append('')
    cby = [c for c in p.get('cited_by') or [] if c.get('slug') in pubs]
    if cby:
        L += ['## Cited by', f'*{len(cby)} publications in the vault cite this one.*', '']
        for c in sorted(cby, key=lambda c: c['designation']):
            q = pubs[c['slug']]
            L.append(f"- {link(q['_note'], c['designation'])} \u2014 {q['_title']} ({q.get('edition_year') or 'undated'})")
        L.append('')
    L += ['---', f"[Source]({SITE}/{p['slug']}) \u00b7 [PDF]({p.get('pdf_url')})", '']
    d = VAULT / p['_dir']
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{p['_note']}.md").write_text('\n'.join(L), encoding='utf8')


def write_indexes(pubs, landing):
    ix = VAULT / 'Indexes'
    if ix.exists():
        shutil.rmtree(ix)
    def group_note(folder, name, title, members, blurb=''):
        (ix / folder).mkdir(parents=True, exist_ok=True)
        L = [frontmatter({'tags': ['fmv/index']}), f'# {title}', '']
        if blurb:
            L += [blurb, '']
        L.append(f'{len(members)} publications.')
        by_coll = defaultdict(list)
        for p in members:
            by_coll[p.get('collection')].append(p)
        for c in COLL_ORDER:
            ps = sorted(by_coll.get(c, []), key=lambda p: (p['designation'], p.get('edition_date') or ''))
            if ps:
                L += ['', f'## {COLLECTION[c]} ({len(ps)})', ''] + [pub_line(p) for p in ps]
        (ix / folder / f'{name}.md').write_text('\n'.join(L) + '\n', encoding='utf8')

    facets = [('Functions', 'Function', lambda p: fn_label(p.get('functional_category') or 'uncategorized')),
              ('Branches', 'Branch', lambda p: BRANCH.get(p['branch'], p['branch'])),
              ('Types', 'Type', lambda p: p['pub_type'] or 'Other'),
              ('Collections', 'Collection', lambda p: COLLECTION.get(p.get('collection'), p.get('collection'))),
              ('Echelons', 'Echelon', lambda p: fn_label(p['echelon']) if p.get('echelon') else None)]
    facet_lists = {}
    for folder, label, keyf in facets:
        groups = defaultdict(list)
        for p in pubs.values():
            k = keyf(p)
            if k:
                groups[k].append(p)
        for k, ps in groups.items():
            group_note(folder, safe(f'{label} - {k}'), f'{label}: {k}', ps)
        facet_lists[folder] = sorted(groups.items(), key=lambda kv: -len(kv[1]))

    # most cited (latest edition per series)
    latest = [p for p in pubs.values() if p['_latest'] == p['slug']]
    def cites(p):
        return len({c['slug'] for s in p['_series'] for c in pubs[s].get('cited_by') or [] if c.get('slug')})
    top = sorted(latest, key=lambda p: -cites(p))[:250]
    L = [frontmatter({'tags': ['fmv/index']}), '# Most Cited', '',
         'The publications other manuals lean on most (all editions counted, newest shown). '
         'Start here to learn the core of each body of doctrine.', '']
    L += [f"{i}. {link(p['_note'], p['designation'])} \u2014 {p['_title']} ({nice_date(p)}) \u00b7 cited by {cites(p)}"
          for i, p in enumerate(top, 1)]
    (ix / 'Most Cited.md').write_text('\n'.join(L) + '\n', encoding='utf8')

    # gaps: cited but not in the vault
    gap = Counter()
    gap_title = {}
    for p in pubs.values():
        for r in p.get('references') or []:
            if not r.get('slug') or r['slug'] not in pubs:
                gap[r['designation']] += 1
                if r.get('title'):
                    gap_title[r['designation']] = title_case(r['title'])
    L = [frontmatter({'tags': ['fmv/index']}), '# Not in the Vault', '',
         'Publications cited by vault manuals but not held (often restricted-distribution). Count = citing manuals.', '']
    L += [f"- {d}{' \u2014 ' + gap_title[d] if d in gap_title else ''} \u00b7 {n}" for d, n in gap.most_common(500)]
    (ix / 'Not in the Vault.md').write_text('\n'.join(L) + '\n', encoding='utf8')

    # home
    feat = [pubs[f['slug']] for f in (landing.get('featured') or {}).get('pubs', []) if f.get('slug') in pubs]
    H = [frontmatter({'tags': ['fmv/home'], 'cssclasses': ['fmv-home']}), '# Field Manual Vault', '',
         f"{len(pubs):,} U.S. military publications \u00b7 {sum(p.get('page_count') or 0 for p in pubs.values()):,} pages \u00b7 "
         'mirrored from the T.REX ARMS Field Manual Vault (public domain).', '',
         '> [!tip] Finding things',
         '> - **Quick switcher** (Ctrl/Cmd+O): type a designation (`FM 3-25.26`) or title (`land navigation`).',
         '> - **Search** (Ctrl/Cmd+Shift+F): `"pace count"` exact phrase \u00b7 `tag:#function/medical-tccc tourniquet` \u00b7 '
         '`path:Manuals/Marine` \u00b7 `tag:#fmv/latest-edition` to skip superseded editions.',
         '> - Every manual note links its chapters, other editions, what it cites, what cites it, and related manuals.', '',
         '## Start here', '', *[pub_line(p, purpose=False) for p in feat], '',
         f"## Browse", '',
         '- ' + link('Most Cited') + ' \u00b7 ' + link('Not in the Vault'), '']
    for folder, label in [('Functions', 'Function'), ('Collections', 'Collection'), ('Branches', 'Branch'),
                          ('Echelons', 'Echelon'), ('Types', 'Type')]:
        items = facet_lists[folder]
        H.append(f'### By {label}')
        H.append('')
        H.append(' \u00b7 '.join(f"{link(safe(f'{label} - {k}'), k)} ({len(v)})" for k, v in items))
        H.append('')
    (VAULT / 'Home.md').write_text('\n'.join(H) + '\n', encoding='utf8')


def write_obsidian_config():
    cfg = VAULT / '.obsidian'
    cfg.mkdir(parents=True, exist_ok=True)
    app = cfg / 'app.json'
    if not app.exists():
        app.write_text(json.dumps({
            'userIgnoreFilters': ['_assets/'],
            'attachmentFolderPath': '_assets',
            'newLinkFormat': 'shortest',
            'showUnsupportedFiles': False,
            'readableLineLength': True,
        }, indent=2), encoding='utf8')
    ws = cfg / 'workspace.json'
    if not ws.exists():
        (cfg / 'core-plugins.json').write_text(json.dumps(
            ['file-explorer', 'global-search', 'switcher', 'graph', 'backlink', 'outgoing-link',
             'tag-pane', 'page-preview', 'outline', 'bookmarks', 'properties']), encoding='utf8')


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', nargs='*')
    ap.add_argument('--workers', type=int, default=max(1, (os.cpu_count() or 4) - 2))
    ap.add_argument('--no-images', action='store_true')
    ap.add_argument('--force', action='store_true', help='reconvert manuals already done')
    a = ap.parse_args()

    t0 = time.time()
    forget_changed_epubs()
    pubs, desig = load_catalog()
    rel = related(pubs)
    notes = {s: p['_note'] for s, p in pubs.items()}
    print(f'catalog: {len(pubs)} pubs, {len(desig)} designations ({time.time() - t0:.0f}s)', flush=True)

    outline_file = ROOT / 'build' / 'outlines.json'
    outlines = json.loads(outline_file.read_text(encoding='utf8')) if outline_file.exists() else {}
    todo = [p for p in pubs.values() if p.get('epub_url')]
    if a.only:
        todo = [p for p in todo if p['slug'] in a.only]
    if not a.force:
        todo = [p for p in todo if p['slug'] not in outlines]
    todo = [p for p in todo if (EPUB / p['epub_url'].split('/epub/', 1)[1]).exists()]
    print(f'converting {len(todo)} manuals with {a.workers} workers', flush=True)

    jobs = [{'pub': p, 'images': not a.no_images} for p in todo]
    errors = []
    done = 0
    with Pool(a.workers, initializer=init_worker, initargs=(desig, notes), maxtasksperchild=50) as pool:
        for res in pool.imap_unordered(safe_convert, jobs, chunksize=1):
            done += 1
            if isinstance(res, tuple):
                outlines[res[0]] = res[1]
            else:
                errors.append(res)
            if done % 50 == 0 or done == len(jobs):
                print(f'  {done}/{len(jobs)} ({time.time() - t0:.0f}s, {len(errors)} errors)', flush=True)
                outline_file.parent.mkdir(parents=True, exist_ok=True)
                outline_file.write_text(json.dumps(outlines, ensure_ascii=False), encoding='utf8')
    outline_file.parent.mkdir(parents=True, exist_ok=True)
    outline_file.write_text(json.dumps(outlines, ensure_ascii=False), encoding='utf8')
    (ROOT / 'build' / 'convert_errors.json').write_text(json.dumps(errors, indent=1), encoding='utf8')

    for p in pubs.values():
        write_overview(p, pubs, outlines.get(p['slug'], []), rel.get(p['slug'], []))
    landing = json.loads((ROOT / 'landing.json').read_text(encoding='utf8')) if (ROOT / 'landing.json').exists() else {}
    write_indexes(pubs, landing)
    write_obsidian_config()
    print(f'done in {time.time() - t0:.0f}s; {len(errors)} errors', flush=True)


def forget_changed_epubs():
    """Drop images and outlines of manuals whose EPUB crawl.py replaced, so they are rebuilt."""
    changed_file = ROOT / 'build' / 'epub_changed.txt'
    if not changed_file.exists():
        return
    ids = set(changed_file.read_text(encoding='utf8').split())
    for i in ids:
        shutil.rmtree(ASSETS / i, ignore_errors=True)
    owner = lambda rel: rel.split('/')[1]
    kept = {k: v for k, v in SAME_IMG.items() if owner(k) not in ids and owner(v) not in ids}
    DEDUPE.write_text(json.dumps(kept), encoding='utf8')   # workers load the map from disk
    SAME_IMG.clear()
    SAME_IMG.update(kept)
    outline_file = ROOT / 'build' / 'outlines.json'
    if outline_file.exists():
        slugs = {json.loads(f.read_text(encoding='utf8'))['slug'] for f in META.glob('*.json')
                 if json.loads(f.read_text(encoding='utf8')).get('id') in ids}
        outlines = json.loads(outline_file.read_text(encoding='utf8'))
        outline_file.write_text(json.dumps({k: v for k, v in outlines.items() if k not in slugs},
                                           ensure_ascii=False), encoding='utf8')
    changed_file.unlink()
    print(f'forgot {len(ids)} replaced EPUBs', flush=True)


def safe_convert(job):
    try:
        return convert_one(job)
    except Exception as e:
        import traceback
        return {'slug': job['pub']['slug'], 'error': f'{type(e).__name__}: {e}',
                'trace': traceback.format_exc()[-1500:]}


if __name__ == '__main__':
    main()
