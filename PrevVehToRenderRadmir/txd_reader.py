# TXD reader for DragonFF (GTA SA / VC / III, PC D3D8/D3D9 texture natives)
# Reads the texture index without decoding; decodes only the textures requested.
# Requires numpy (bundled with Blender).

import struct
import numpy as np

RW_TEXDICT  = 0x16
RW_TEXNATIVE = 0x15
RW_STRUCT   = 0x01

# Raster format (bits 8..11)
FMT_1555 = 0x100
FMT_565  = 0x200
FMT_4444 = 0x300
FMT_LUM8 = 0x400
FMT_8888 = 0x500
FMT_888  = 0x600
FMT_555  = 0xA00
FMT_PAL8 = 0x2000
FMT_PAL4 = 0x4000

# D3D formats
D3D_A8R8G8B8 = 21
D3D_X8R8G8B8 = 22
D3D_R5G6B5   = 23
D3D_X1R5G5B5 = 24
D3D_A1R5G5B5 = 25
D3D_A4R4G4B4 = 26
D3D_L8       = 50
D3D_A8L8     = 51


class TxdTexture:
    __slots__ = ('name', 'mask', 'platform', 'raster_format', 'compression',
                 'width', 'height', 'depth', 'has_alpha', 'palette',
                 'data_offset', 'data_size', 'chunk_size', '_file')

    def decode(self):
        """ Returns (width, height, rgba uint8 array of shape (h, w, 4)), top row first """
        with open(self._file, 'rb') as f:
            f.seek(self.data_offset)
            data = f.read(self.data_size)
        return self.width, self.height, decode_level(self, data)


#######################################################
def read_txd_index(path):
    """ Returns dict: lower-case texture name -> TxdTexture.
        With several textures of one name the LAST one wins: RenderWare adds each
        texture to the head of the dictionary list, so the game finds the last one. """
    textures = {}
    for tex in list_textures(path):
        textures[tex.name.lower()] = tex
    return textures


#######################################################
def duplicate_names(path):
    """ [(name, [TxdTexture, ...])] for names used by more than one texture, in file order """
    by_name = {}
    for tex in list_textures(path):
        by_name.setdefault(tex.name.lower(), []).append(tex)
    return [(texs[-1].name, texs) for texs in by_name.values() if len(texs) > 1]


#######################################################
def list_textures(path):
    """ All PC texture natives of a TXD, in file order """
    textures = []
    with open(path, 'rb') as f:
        buf = f.read()

    if len(buf) < 12:
        return textures
    ctype, csize, _ = struct.unpack_from('<III', buf, 0)
    if ctype != RW_TEXDICT:
        raise ValueError("Not a TXD file: %s" % path)

    end = min(len(buf), 12 + csize)
    off = 12
    while off + 12 <= end:
        ctype, csize, _ = struct.unpack_from('<III', buf, off)
        body = off + 12
        if ctype == RW_TEXNATIVE:
            try:
                tex = _read_native(buf, body, path)
                if tex is not None:
                    tex.chunk_size = 12 + csize
                    textures.append(tex)
            except Exception as e:
                print("DragonFF TXD: failed to read texture in %s: %s" % (path, e))
        off = body + csize
    return textures


#######################################################
def _cstr(b):
    return b.split(b'\0')[0].decode('latin1')


#######################################################
def _read_native(buf, off, path):
    stype, ssize, _ = struct.unpack_from('<III', buf, off)
    if stype != RW_STRUCT:
        return None
    p = off + 12

    t = TxdTexture()
    t._file = path
    t.platform, = struct.unpack_from('<I', buf, p)
    if t.platform not in (8, 9):
        return None  # PS2/Xbox/mobile natives not supported

    t.name = _cstr(buf[p + 8:p + 40])
    t.mask = _cstr(buf[p + 40:p + 72])
    t.raster_format, = struct.unpack_from('<I', buf, p + 72)
    p += 76

    if t.platform == 9:
        d3dfmt = buf[p:p + 4]
        w, h, depth, levels, rtype, flags = struct.unpack_from('<HHBBBB', buf, p + 4)
        p += 12
        t.has_alpha = bool(flags & 1)
        if d3dfmt[:3] == b'DXT':
            t.compression = d3dfmt.decode('latin1')
        else:
            t.compression = struct.unpack('<I', d3dfmt)[0]
    else:  # D3D8 (VC / III)
        alpha, = struct.unpack_from('<I', buf, p)
        w, h, depth, levels, rtype, comp = struct.unpack_from('<HHBBBB', buf, p + 4)
        p += 12
        t.has_alpha = bool(alpha)
        t.compression = ('DXT%d' % comp) if comp else 0

    t.width, t.height, t.depth = w, h, depth

    # Palette
    t.palette = None
    if t.raster_format & FMT_PAL8:
        t.palette = np.frombuffer(buf, np.uint8, 256 * 4, p).reshape(256, 4)
        p += 256 * 4
    elif t.raster_format & FMT_PAL4:
        n = 32 if t.platform == 9 else 16
        t.palette = np.frombuffer(buf, np.uint8, n * 4, p).reshape(n, 4)
        p += n * 4

    # First mip level only
    size, = struct.unpack_from('<I', buf, p)
    t.data_offset = p + 4
    t.data_size = size
    return t


#######################################################
def _rgb565(c):
    c = c.astype(np.uint32)
    r = ((c >> 11) & 31) * 255 // 31
    g = ((c >> 5) & 63) * 255 // 63
    b = (c & 31) * 255 // 31
    return np.stack([r, g, b], -1).astype(np.int32)


def _blocks(data, w, h, bsize):
    bw, bh = max(1, (w + 3) // 4), max(1, (h + 3) // 4)
    n = bw * bh
    arr = np.frombuffer(data, np.uint8, n * bsize)
    return arr.reshape(n, bsize), bw, bh


def _dxt_color(blk, dxt1):
    """ blk: (n, 8) color part. Returns (n, 16, 4) uint8 rgba """
    c0 = blk[:, 0].astype(np.uint16) | (blk[:, 1].astype(np.uint16) << 8)
    c1 = blk[:, 2].astype(np.uint16) | (blk[:, 3].astype(np.uint16) << 8)
    p0, p1 = _rgb565(c0), _rgb565(c1)

    n = blk.shape[0]
    pal = np.zeros((n, 4, 4), np.int32)
    pal[:, 0, :3] = p0
    pal[:, 1, :3] = p1
    pal[:, :, 3] = 255

    four = (c0 > c1) | (not dxt1)
    four = four if isinstance(four, np.ndarray) else np.full(n, True)
    pal[:, 2, :3] = np.where(four[:, None], (2 * p0 + p1) // 3, (p0 + p1) // 2)
    pal[:, 3, :3] = np.where(four[:, None], (p0 + 2 * p1) // 3, 0)
    if dxt1:
        pal[:, 3, 3] = np.where(four, 255, 0)

    bits = blk[:, 4:8].astype(np.uint32)
    idx = bits[:, 0] | (bits[:, 1] << 8) | (bits[:, 2] << 16) | (bits[:, 3] << 24)
    shifts = np.arange(16, dtype=np.uint32) * 2
    ind = (idx[:, None] >> shifts) & 3
    return np.take_along_axis(pal, ind[:, :, None].astype(np.int64), 1).astype(np.uint8)


def _dxt5_alpha(blk):
    a0 = blk[:, 0].astype(np.int32)
    a1 = blk[:, 1].astype(np.int32)
    n = blk.shape[0]
    pal = np.zeros((n, 8), np.int32)
    pal[:, 0], pal[:, 1] = a0, a1
    big = a0 > a1
    for i in range(1, 7):
        pal[:, 1 + i] = np.where(big, ((7 - i) * a0 + i * a1) // 7, 0)
    for i in range(1, 5):
        pal[:, 1 + i] = np.where(big, pal[:, 1 + i], ((5 - i) * a0 + i * a1) // 5)
    pal[:, 6] = np.where(big, pal[:, 6], 0)
    pal[:, 7] = np.where(big, pal[:, 7], 255)

    b = blk[:, 2:8].astype(np.uint64)
    bits = np.zeros(n, np.uint64)
    for i in range(6):
        bits |= b[:, i] << np.uint64(8 * i)
    shifts = (np.arange(16, dtype=np.uint64) * np.uint64(3))
    ind = ((bits[:, None] >> shifts) & np.uint64(7)).astype(np.int64)
    return np.take_along_axis(pal, ind, 1).astype(np.uint8)


def _dxt3_alpha(blk):
    b = blk[:, 0:8]
    lo = b & 0x0F
    hi = b >> 4
    a = np.stack([lo, hi], -1).reshape(blk.shape[0], 16)
    return (a * 17).astype(np.uint8)


def _assemble(px, bw, bh, w, h):
    """ px: (n, 16, 4) -> (h, w, 4) """
    img = px.reshape(bh, bw, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(bh * 4, bw * 4, 4)
    return img[:h, :w]


#######################################################
def decode_level(t, data):
    w, h = t.width, t.height
    comp = t.compression

    if comp == 'DXT1':
        blk, bw, bh = _blocks(data, w, h, 8)
        px = _dxt_color(blk, True)
        if not t.has_alpha and not (t.raster_format & 0xF00) == FMT_1555:
            px[:, :, 3] = 255
        return _assemble(px, bw, bh, w, h)

    if comp in ('DXT3', 'DXT5'):
        blk, bw, bh = _blocks(data, w, h, 16)
        px = _dxt_color(blk[:, 8:16], False)
        px[:, :, 3] = _dxt3_alpha(blk) if comp == 'DXT3' else _dxt5_alpha(blk)
        return _assemble(px, bw, bh, w, h)

    if comp in ('DXT2', 'DXT4'):
        raise ValueError("Unsupported compression %s" % comp)

    # Uncompressed
    fmt = t.raster_format & 0xF00
    if t.palette is not None:
        if t.raster_format & FMT_PAL8:
            ind = np.frombuffer(data, np.uint8, w * h)
        else:
            raw = np.frombuffer(data, np.uint8, (w * h + 1) // 2)
            ind = np.stack([raw & 15, raw >> 4], -1).reshape(-1)[:w * h]
        img = t.palette[ind].reshape(h, w, 4).copy()  # palette is RGBA
        if not t.has_alpha:
            img[:, :, 3] = 255
        return img

    if comp in (D3D_A8R8G8B8, D3D_X8R8G8B8) or fmt in (FMT_8888, FMT_888):
        bgra = np.frombuffer(data, np.uint8, w * h * 4).reshape(h, w, 4)
        img = bgra[:, :, [2, 1, 0, 3]].copy()
        if comp == D3D_X8R8G8B8 or fmt == FMT_888:
            img[:, :, 3] = 255
        return img

    if comp in (D3D_R5G6B5,) or fmt == FMT_565:
        c = np.frombuffer(data, np.uint16, w * h)
        rgb = _rgb565(c).astype(np.uint8)
        a = np.full((w * h, 1), 255, np.uint8)
        return np.concatenate([rgb, a], 1).reshape(h, w, 4)

    if comp in (D3D_A1R5G5B5, D3D_X1R5G5B5) or fmt in (FMT_1555, FMT_555):
        c = np.frombuffer(data, np.uint16, w * h).astype(np.uint32)
        r = ((c >> 10) & 31) * 255 // 31
        g = ((c >> 5) & 31) * 255 // 31
        b = (c & 31) * 255 // 31
        a = np.where((c >> 15) & 1, 255, 0) if (fmt == FMT_1555 and comp != D3D_X1R5G5B5) else np.full_like(c, 255)
        return np.stack([r, g, b, a], -1).astype(np.uint8).reshape(h, w, 4)

    if comp == D3D_A4R4G4B4 or fmt == FMT_4444:
        c = np.frombuffer(data, np.uint16, w * h).astype(np.uint32)
        a = ((c >> 12) & 15) * 17
        r = ((c >> 8) & 15) * 17
        g = ((c >> 4) & 15) * 17
        b = (c & 15) * 17
        return np.stack([r, g, b, a], -1).astype(np.uint8).reshape(h, w, 4)

    if comp == D3D_L8 or fmt == FMT_LUM8:
        l = np.frombuffer(data, np.uint8, w * h)
        return np.stack([l, l, l, np.full_like(l, 255)], -1).reshape(h, w, 4)

    if comp == D3D_A8L8:
        la = np.frombuffer(data, np.uint8, w * h * 2).reshape(-1, 2)
        l, a = la[:, 0], la[:, 1]
        return np.stack([l, l, l, a], -1).reshape(h, w, 4)

    raise ValueError("Unsupported texture format: raster 0x%x, d3d %s" % (t.raster_format, comp))


#######################################################
def read_ide_txd_names(path):
    """ Parses an IDE file. Returns (model -> txd, txd -> parent txd), lower-case """
    model_txd = {}
    txd_parent = {}
    section = None
    with open(path, 'r', encoding='latin1') as f:
        for line in f:
            line = line.split('#')[0].strip()
            if not line:
                continue
            low = line.lower()
            if section is None:
                section = low.split()[0]
                continue
            if low == 'end':
                section = None
                continue
            parts = [p.strip() for p in line.replace('\t', ' ').split(',')]
            if section in ('cars', 'objs', 'tobj', 'peds', 'weap', 'hier', 'anim') and len(parts) >= 3:
                model_txd.setdefault(parts[1].lower(), parts[2].lower())
            elif section == 'txdp' and len(parts) >= 2:
                txd_parent[parts[0].lower()] = parts[1].lower()
    return model_txd, txd_parent


#######################################################
def textures_equal(a, b):
    """ Same image: identical raw data, or the same decoded pixels of the top level """
    if a.width != b.width or a.height != b.height:
        return False
    with open(a._file, 'rb') as f:
        f.seek(a.data_offset); da = f.read(a.data_size)
    with open(b._file, 'rb') as f:
        f.seek(b.data_offset); db = f.read(b.data_size)
    if da == db and a.compression == b.compression:
        return True
    try:
        return np.array_equal(decode_level(a, da), decode_level(b, db))
    except Exception:
        return False


#######################################################
def remove_textures(path, names, out_path):
    """ Writes `path` without the textures in `names` (lower-case) to `out_path`.
        Returns the number of textures removed. """
    with open(path, 'rb') as f:
        buf = f.read()

    ctype, csize, cver = struct.unpack_from('<III', buf, 0)
    if ctype != RW_TEXDICT:
        raise ValueError("Not a TXD file: %s" % path)
    end = min(len(buf), 12 + csize)

    struct_chunk = None
    kept = []
    removed = 0
    off = 12
    while off + 12 <= end:
        t, s, v = struct.unpack_from('<III', buf, off)
        chunk = buf[off:off + 12 + s]
        if t == RW_STRUCT and struct_chunk is None:
            struct_chunk = bytearray(chunk)
        elif t == RW_TEXNATIVE:
            sp = off + 12
            name = _cstr(buf[sp + 12 + 8:sp + 12 + 40]).lower()
            if name in names:
                removed += 1
            else:
                kept.append(chunk)
        else:
            kept.append(chunk)  # extension and anything else
        off += 12 + s

    if struct_chunk is None:
        raise ValueError("TXD without a struct: %s" % path)

    count = sum(1 for c in kept if struct.unpack_from('<I', c, 0)[0] == RW_TEXNATIVE)
    struct.pack_into('<H', struct_chunk, 12, count)

    body = bytes(struct_chunk) + b''.join(kept)
    out = struct.pack('<III', RW_TEXDICT, len(body), cver) + body + buf[end:]
    with open(out_path, 'wb') as f:
        f.write(out)
    return removed
