"""Keep one copy of each identical image and point every note at it.

    python dedupe.py [--dry-run]

Byte-identical files under vault/_assets are grouped by md5; the first path (sorted) is
kept as the master, `![[...]]` embeds of the others are rewritten to it, then they are
deleted. The dup (path without ext) -> master map is saved to build/dedupe.json so convert.py reuses the
master instead of writing the copy again. Safe to re-run after any reconversion.
"""
import argparse
import hashlib
import json
import re
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from convert import ASSETS, DEDUPE, VAULT

EMBED = re.compile(r'!\[\[(_assets/[^\]|]+)\]\]')


def stem(rel):
    return rel.rsplit('.', 1)[0]


def md5(f):
    h = hashlib.md5()
    with open(f, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()
    t0 = time.time()

    by_size = defaultdict(list)
    for d in ASSETS.iterdir():
        if d.is_dir():
            for f in d.iterdir():
                by_size[f.stat().st_size].append(f)
    cands = [f for fs in by_size.values() if len(fs) > 1 for f in fs]
    print(f'{sum(map(len, by_size.values())):,} images, {len(cands):,} share a size ({time.time() - t0:.0f}s)', flush=True)

    with ThreadPoolExecutor(8) as ex:
        digests = list(ex.map(md5, cands))
    groups = defaultdict(list)
    for f, h in zip(cands, digests):
        groups[h].append(f.relative_to(VAULT).as_posix())

    same = json.loads(DEDUPE.read_text(encoding='utf8')) if DEDUPE.exists() else {}
    new = {}
    for paths in groups.values():
        if len(paths) > 1:
            master, *dups = sorted(paths)
            new.update((d, master) for d in dups)
    same.update((stem(d), m) for d, m in new.items())
    for k, v in same.items():   # a master that was itself deduped -> follow to the survivor
        while stem(v) in same:
            v = same[stem(v)]
        same[k] = v
    saved = sum((VAULT / d).stat().st_size for d in new)
    print(f'{len(new):,} duplicate copies = {saved / 1e9:.2f} GB ({time.time() - t0:.0f}s)', flush=True)
    if a.dry_run or not new:
        return

    def repoint(f):
        text = f.read_text(encoding='utf8')
        if '![[_assets/' not in text:
            return 0
        out = EMBED.sub(lambda m: f'![[{same.get(stem(m.group(1)), m.group(1))}]]', text)
        if out == text:
            return 0
        f.write_text(out, encoding='utf8')
        return 1
    with ThreadPoolExecutor(8) as ex:
        n = sum(ex.map(repoint, VAULT.joinpath('Manuals').rglob('*.md')))
    print(f'{n:,} notes repointed ({time.time() - t0:.0f}s)', flush=True)

    tmp = DEDUPE.with_suffix('.tmp')
    tmp.write_text(json.dumps(same, indent=0, sort_keys=True), encoding='utf8')
    tmp.replace(DEDUPE)
    for d in new:
        (VAULT / d).unlink()
    for d in ASSETS.iterdir():
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    print(f'removed {len(new):,} copies, freed {saved / 1e9:.2f} GB ({time.time() - t0:.0f}s)')


if __name__ == '__main__':
    main()
