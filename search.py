"""Section-level full-text index over the converted vault (SQLite FTS5).

    python search.py build              # build/sections/*.jsonl -> fmv.sqlite
    python search.py "pace count"       # ranked hits
    python search.py tourniquet --fn medical-tccc --current -n 20

The DB is self-contained and runs anywhere Python/SQLite does. Section text is stored
zstd-compressed (shared dictionary in `zdict`); FTS5 reads it through the `sections_v` view,
so open it with connect(), which registers the `unz` decompressor.
"""
import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(os.environ.get('FMV_ROOT', Path(__file__).resolve().parent / 'data'))
DB = ROOT / 'fmv.sqlite'


def connect(path=DB):
    import zstandard
    con = sqlite3.connect(path)
    d = con.execute('SELECT d FROM zdict').fetchone()
    dctx = zstandard.ZstdDecompressor(dict_data=zstandard.ZstdCompressionDict(d[0]) if d else None)
    con.create_function('unz', 1, lambda b: None if b is None else dctx.decompress(b).decode('utf8'),
                        deterministic=True)
    return con


def build():
    import random
    import zstandard
    sys.path.insert(0, str(Path(__file__).parent))
    import convert
    pubs, _ = convert.load_catalog()
    files = sorted((ROOT / 'build' / 'sections').glob('*.jsonl'))
    random.seed(1)
    samples = [json.loads(line)['text'].encode('utf8') for f in random.sample(files, min(300, len(files)))
               for line in f.open(encoding='utf8')]
    zdict = zstandard.train_dictionary(112_640, samples)
    cctx = zstandard.ZstdCompressor(level=19, dict_data=zdict)

    tmp = DB.with_suffix('.tmp')
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript('''
        PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
        CREATE TABLE pubs(slug TEXT PRIMARY KEY, designation TEXT, title TEXT, branch TEXT, type TEXT,
                          year INT, collection TEXT, function TEXT, echelon TEXT, pages INT,
                          latest INT, note TEXT, dir TEXT, cited_by INT, purpose TEXT);
        CREATE TABLE zdict(d BLOB);
        CREATE TABLE docs(id INTEGER PRIMARY KEY, designation, title, chapter, heading, ztext BLOB, slug, note);
        CREATE VIEW sections_v AS SELECT id, designation, title, chapter, heading, unz(ztext) AS text, slug, note
                                  FROM docs;
        CREATE VIRTUAL TABLE sections USING fts5(
            designation, title, chapter, heading, text,
            slug UNINDEXED, note UNINDEXED,
            content = 'sections_v', content_rowid = 'id',
            tokenize = "porter unicode61 remove_diacritics 2");
    ''')
    con.execute('INSERT INTO zdict VALUES (?)', (zdict.as_bytes(),))
    for p in pubs.values():
        con.execute('INSERT INTO pubs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (
            p['slug'], p['designation'], p['_title'], p['branch'], p['pub_type'], p.get('edition_year'),
            p.get('collection'), p.get('functional_category'), p.get('echelon'), p.get('page_count'),
            int(p['_latest'] == p['slug']), p['_note'], p['_dir'], len(p.get('cited_by') or []),
            p.get('purpose')))
    n = 0
    for f in files:
        rows = []
        for line in f.open(encoding='utf8'):
            s = json.loads(line)
            p = pubs.get(s['slug'])
            if not p:
                continue
            n += 1
            rows.append((n, p['designation'], p['_title'], s['chapter'], s['heading'], s['text'], s['slug'], s['note']))
        con.executemany('INSERT INTO docs VALUES (?,?,?,?,?,?,?,?)',
                        [r[:5] + (cctx.compress(r[5].encode('utf8')),) + r[6:] for r in rows])
        con.executemany('INSERT INTO sections(rowid, designation, title, chapter, heading, text, slug, note) '
                        'VALUES (?,?,?,?,?,?,?,?)', rows)
    con.execute("INSERT INTO sections(sections) VALUES('optimize')")
    con.commit()
    con.close()
    tmp.replace(DB)
    print(f'{n:,} sections indexed -> {DB} ({DB.stat().st_size / 1e9:.2f} GB)')


def query(q, n=10, fn=None, current=False, latest=False):
    con = connect()
    where, args = ['sections MATCH ?'], [q]
    if fn:
        where.append('p.function = ?')
        args.append(fn)
    if current:
        where.append("p.collection = 'current'")
    if latest:
        where.append('p.latest = 1')
    # columns: designation, title, chapter, heading, text — weight titles/headings over body
    sql = f'''SELECT s.designation, p.title, p.year, s.chapter, s.heading, s.note,
                     snippet(sections, 4, '[', ']', ' … ', 18) AS snip,
                     bm25(sections, 8.0, 6.0, 3.0, 4.0, 1.0)
                       - (CASE p.collection WHEN 'current' THEN 1.5 ELSE 0 END)
                       - p.latest * 1.0 AS score
              FROM sections s JOIN pubs p ON p.slug = s.slug
              WHERE {' AND '.join(where)} ORDER BY score LIMIT ?'''
    return con.execute(sql, args + [n]).fetchall()


if __name__ == '__main__':
    if sys.argv[1:2] == ['build']:
        build()
        sys.exit()
    ap = argparse.ArgumentParser()
    ap.add_argument('q')
    ap.add_argument('-n', type=int, default=10)
    ap.add_argument('--fn')
    ap.add_argument('--current', action='store_true')
    ap.add_argument('--latest', action='store_true')
    a = ap.parse_args()
    for d, t, y, ch, h, note, snip, score in query(a.q, a.n, a.fn, a.current, a.latest):
        print(f'{d} ({y or "Undated"}) {t} \u203a {ch} \u203a {h}\n    {snip}\n    [[{note}]]\n')
