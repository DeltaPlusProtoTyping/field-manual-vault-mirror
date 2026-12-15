"""Repair a ZIM whose offsets past 2 GiB were lost by the Windows libzim writer.

    python zimfix.py FILE.zim            # check only: recompute offsets, compare with stored
    python zimfix.py FILE.zim --write    # rewrite header, pointer lists and MD5 in place

The Windows build of libzim records -1 for every file position beyond 2^31, so the
header's pathPtrPos/clusterPtrPos/checksumPos and the pointer lists come out as
0xFF.. while the cluster and dirent bytes themselves are intact. Clusters start at a
known offset and run back to back, followed by the dirents, so every position can
be recovered by walking the file.
"""
import hashlib
import struct
import sys

import zstandard

BAD = 2 ** 64 - 1
HDR = struct.Struct('<IHH16sIIQQQQIIQ')


def cluster_len(f, pos):
    f.seek(pos)
    info = f.read(1)[0]
    comp, ext = info & 0x0F, bool(info & 0x10)
    if comp in (0, 1):
        osz = 8 if ext else 4
        first = int.from_bytes(f.read(osz), 'little')
        f.seek(pos + 1 + first - osz)
        last = int.from_bytes(f.read(osz), 'little')
        return 1 + last
    if comp == 5:
        f.seek(pos + 1)
        d = zstandard.ZstdDecompressor().decompressobj()
        used = 0
        while not d.eof:
            chunk = f.read(1 << 20)
            if not chunk:
                raise ValueError(f'truncated zstd cluster at {pos}')
            d.decompress(chunk)
            used += len(chunk)
        return 1 + used - len(d.unused_data)
    raise ValueError(f'unsupported compression {comp} at {pos}')


def read_cstr(buf, i):
    j = buf.index(b'\0', i)
    return buf[i:j], j + 1


def walk_dirents(f, pos, count):
    """Return [(key, offset)] and the end position; reads in large blocks."""
    out, buf, base = [], b'', pos
    i = 0
    for _ in range(count):
        if len(buf) - i < 65536:
            f.seek(base + i)
            buf, base, i = f.read(1 << 24), base + i, 0
        start = base + i
        mime = struct.unpack_from('<H', buf, i)[0]
        plen, ns = buf[i + 2], buf[i + 3:i + 4]
        i += 4 + 4 + (4 if mime == 0xFFFF else 8)
        path, i = read_cstr(buf, i)
        _title, i = read_cstr(buf, i)
        i += plen
        out.append((ns + path, start))
    return out, base + i


def main():
    fn, write = sys.argv[1], '--write' in sys.argv
    f = open(fn, 'r+b' if write else 'rb')
    h = list(HDR.unpack(f.read(HDR.size)))
    (magic, _maj, _min, _uuid, n_entries, n_clusters, path_pos, _title_pos,
     cl_pos, mime_pos, _main, _layout, cks_pos) = h
    assert magic == 72173914, 'not a ZIM file'
    f.seek(0, 2)
    size = f.tell()

    # clusters start where the first stored pointer says (always < 2 GiB)
    if cl_pos != BAD:
        f.seek(cl_pos)
        stored_cl = list(struct.unpack(f'<{n_clusters}Q', f.read(8 * n_clusters)))
    else:
        f.seek(size - 16 - 8 * n_clusters)
        stored_cl = list(struct.unpack(f'<{n_clusters}Q', f.read(8 * n_clusters)))
    pos = stored_cl[0]
    clusters = []
    for k in range(n_clusters):
        clusters.append(pos)
        pos += cluster_len(f, pos)
        if k % 1000 == 0:
            print(f'  cluster {k}/{n_clusters} @ {pos / 1e9:.2f} GB', flush=True)
    dirent_start = pos
    dirents, dirent_end = walk_dirents(f, dirent_start, n_entries)
    path_ptrs = [o for _k, o in sorted(dirents)]
    new_path_pos = dirent_end
    new_cl_pos = new_path_pos + 8 * n_entries
    new_cks = new_cl_pos + 8 * n_clusters

    good = [(a, b) for a, b in zip(clusters, stored_cl) if b != BAD]
    print(f'clusters: {sum(a == b for a, b in good)}/{len(good)} valid stored pointers match')
    if path_pos != BAD:
        f.seek(path_pos)
        stored_pp = struct.unpack(f'<{n_entries}Q', f.read(8 * n_entries))
        print(f'dirents: {sum(a == b for a, b in zip(path_ptrs, stored_pp))}/{n_entries} stored pointers match')
    print(f'layout: pathPtrPos {path_pos} -> {new_path_pos}, clusterPtrPos {cl_pos} -> {new_cl_pos}, '
          f'checksumPos {cks_pos} -> {new_cks}, file {size} (expect {new_cks + 16})')
    assert new_cks + 16 == size, 'recomputed layout does not match file size'
    if not write:
        return
    f.seek(new_path_pos)
    f.write(struct.pack(f'<{n_entries}Q', *path_ptrs))
    f.seek(new_cl_pos)
    f.write(struct.pack(f'<{n_clusters}Q', *clusters))
    h[6], h[8], h[12] = new_path_pos, new_cl_pos, new_cks
    f.seek(0)
    f.write(HDR.pack(*h))
    f.flush()
    md5 = hashlib.md5()
    f.seek(0)
    left = new_cks
    while left:
        b = f.read(min(1 << 24, left))
        md5.update(b)
        left -= len(b)
    f.seek(new_cks)
    f.write(md5.digest())
    f.close()
    print('repaired', fn)


if __name__ == '__main__':
    main()
