"""Check that every ![[_assets/...]] embed in the vault resolves, and list asset files nothing points at.

    python verify.py                    # report only
    python verify.py --delete-orphans   # also delete unreferenced images (only if nothing is broken)
"""
import re
import sys
from concurrent.futures import ThreadPoolExecutor

from convert import VAULT

EMBED = re.compile(r'!\[\[(_assets/[^\]|]+)\]\]')


def embeds(md):
    return EMBED.findall(md.read_text(encoding='utf8'))


def main():
    notes = [p for p in VAULT.rglob('*.md') if '_assets' not in p.parts]
    refs = set()
    with ThreadPoolExecutor(16) as ex:
        for r in ex.map(embeds, notes, chunksize=256):
            refs.update(r)
    files = {p.relative_to(VAULT).as_posix() for p in (VAULT / '_assets').rglob('*') if p.is_file()}
    broken = sorted(refs - files)
    orphans = sorted(files - refs)
    size = sum((VAULT / o).stat().st_size for o in orphans)
    print(f'notes {len(notes)}  embeds {len(refs)}  files {len(files)}')
    print(f'broken {len(broken)}  orphans {len(orphans)} ({size / 1e9:.2f} GB)')
    for b in broken[:20]:
        print('  BROKEN', b)
    if '--delete-orphans' in sys.argv:
        if broken:
            sys.exit('not deleting: fix broken embeds first')
        for o in orphans:
            (VAULT / o).unlink()
        for d in {o.split('/')[1] for o in orphans}:
            p = VAULT / '_assets' / d
            if p.is_dir() and not any(p.iterdir()):
                p.rmdir()
        print('deleted', len(orphans))
    sys.exit(1 if broken else 0)


if __name__ == '__main__':
    main()
