"""Full-resolution crops of the sections of a volume, for emflow's
VolumeViewer Slices tab.

The slice images of a volume are thumbnails (at most ``slice_dim`` pixels a
side, see api_viewers._volume_axis_slices), so a zoomed section only shows
enlarged thumbnail pixels. When the view needs more detail the viewer asks for
the window it shows: the real voxels of that window, binned (block means) only
when it has more voxels than the screen pixels, so no detail is made up.

Contrast: a thumbnail maps the slice from its min-max to 0-255, is scaled
down and then auto-contrasted (PIL ImageOps.autocontrast with a cutoff).
``slice_levels`` gives the two values of the volume that end up as 0 and 255.
A crop shows other values (less binned, or filtered: they spread more or
less), so these levels are widened or narrowed by the ratio of the spread of
the crop to that of the window binned as the thumbnail: the crop keeps the
brightness and contrast of the thumbnail it covers.

Z sections (contiguous in the file) are read whole once and kept in memory
(a few hundred MB at most, least recently used dropped), so moving or zooming
over them does not read the file again; X and Y sections are strided in the
file, so only the window shown is read (an X window as whole rows, and only
when they are not too many: else the viewer keeps the thumbnail).

An optional Gaussian low-pass (``sigma`` in voxels, numpy only) is applied on
the full-resolution voxels before binning; the window is read with a margin so
its edges are filtered as its center.

An X window that needs too many rows of the file (e.g. a whole X section:
every row of the volume) is cut from the whole volume. The server keeps no
copy of it: the file is read once, in order, through a memory map, so its
pages are in the file cache of the system, and the windows are cut from that
map (kept open: one volume at a time in each server process, up to
``_VOLUME_BYTES``, let go after ``_VOLUME_IDLE`` seconds without use). The
file cache is shared by all the server processes and the system takes it
back when it needs the memory, so neither the number of workers nor a change
of volume adds memory to the server; a volume not used for
``_VOLUME_FRESH`` seconds is read again before an X window (fast while its
pages are still there). While a volume is mapped, the other sections are cut
from it too. A larger volume is not mapped: such a window is skipped
(``CropTooLarge``) and the viewer keeps its slice image.

A slab (``slab`` slices, 1: none) shows the mean of the slices centred on the
section (cut at the box): less noise than a single slice, e.g. to see the
particles of a tomogram. The Z sections of a slab are those kept in memory,
unless they are too large to keep the slab there (a slab of large sections
would push its own slices out and read them all again for every view): then
only the window of each slice is read, from the file (and its file cache).
A Y slab reads the window over its rows; an X slab is cut from the same rows
as its section, so it reads nothing more. The contrast is still that of the
thumbnail of a single slice (the levels follow the spread of the values).

Sections are oriented as the thumbnails: Z (rows y, columns x), Y (rows z,
columns x) and X upright (rows y, columns z).
"""

import base64
import io
import math
import os
import threading
import time
from collections import OrderedDict

import numpy as np

# Largest output side of a crop (pixels) and largest Gaussian sigma (voxels)
MAX_OUTPUT = 4096
MAX_SIGMA = 8.0
# Most slices averaged in a slab
MAX_SLAB = 64
# Whole Z sections kept in memory (the views of one section, zoomed or
# moved, are cut from it): least recently used are dropped past this many
# bytes. Also the shape of the volumes
_SECTIONS_BYTES = 512 * 1024 ** 2
_sections = OrderedDict()
_sections_lock = threading.Lock()
# X windows are read as whole rows, up to this many bytes
_ROWS_BYTES = 64 * 1024 ** 2


# The whole volume for the X windows that need more rows than _ROWS_BYTES:
# a memory map of the file whose pages were read into the file cache of the
# system (no copy in this process). The largest one mapped (bytes of its
# data: what is read at once), the seconds without use after which the map
# is let go, and those after which the file is read again before an X window
# (the system may have taken its pages back)
_VOLUME_BYTES = 4 * 1024 ** 3
_VOLUME_IDLE = 600
_VOLUME_FRESH = 60
# Bytes read at a time into the file cache
_VOLUME_CHUNK = 64 * 1024 ** 2
_volume = {'key': None, 'data': None, 'used': 0.0}
_volume_lock = threading.Lock()
# Held while a volume is read into the file cache (not by the other requests)
_volume_load_lock = threading.Lock()


class CropTooLarge(Exception):
    """ The window would take too long to read. """


def autocontrast_levels(pil_img, cutoff):
    """ The lowest and highest 0-255 values kept by
    ImageOps.autocontrast(pil_img, cutoff) of a grayscale image (the same
    algorithm): they are mapped to 0 and 255. None when it keeps the image
    as is. """
    h = list(pil_img.histogram()[:256])
    n = sum(h)
    if cutoff:
        cut = n * cutoff // 100
        for lo in range(256):
            if cut > h[lo]:
                cut -= h[lo]
                h[lo] = 0
            else:
                h[lo] -= cut
                cut = 0
            if cut <= 0:
                break
        cut = n * cutoff // 100
        for hi in range(255, -1, -1):
            if cut > h[hi]:
                cut -= h[hi]
                h[hi] = 0
            else:
                h[hi] -= cut
                cut = 0
            if cut <= 0:
                break
    lo = next((i for i in range(256) if h[i]), 0)
    hi = next((i for i in range(255, -1, -1) if h[i]), 255)
    return None if hi <= lo else (lo, hi)


def slice_levels(array, max_size, cutoff):
    """ [low, high] values of the slice array that its thumbnail (emtools
    Thumbnail: min-max to uint8, scaled to max_size, autocontrast with
    cutoff) shows as 0 and 255. """
    import PIL.Image
    a = np.asarray(array, dtype=np.float32)
    vmin, vmax = float(a.min()), float(a.max())
    if vmax <= vmin:
        return [vmin, vmax]
    img = PIL.Image.fromarray(((a - vmin) / (vmax - vmin) * 255).astype(np.uint8))
    img.thumbnail(max_size)
    lv = autocontrast_levels(img, cutoff) if cutoff is not None else None
    if not lv:
        return [vmin, vmax]
    step = (vmax - vmin) / 255
    return [vmin + lv[0] * step, vmin + lv[1] * step]


def _gaussian(a, sigma):
    """ Separable Gaussian filter of a 2D array (reflected edges). """
    r = max(1, int(math.ceil(3 * sigma)))
    x = np.arange(-r, r + 1, dtype=np.float32)
    k = np.exp(-0.5 * (x / sigma) ** 2)
    k /= k.sum()
    for ax in (0, 1):
        n = a.shape[ax]
        rr = min(r, n - 1)
        if rr <= 0:
            continue
        kk = k[r - rr:r + rr + 1]
        kk = kk / kk.sum()
        pad = [(0, 0), (0, 0)]
        pad[ax] = (rr, rr)
        p = np.pad(a, pad, mode='reflect')
        out = np.zeros_like(a)
        for j, w in enumerate(kk):
            sl = [slice(None), slice(None)]
            sl[ax] = slice(j, j + n)
            out += w * p[tuple(sl)]
        a = out
    return a


def _block_mean(a, f):
    """ Block means of f x f (the last partial blocks are dropped). """
    if f <= 1:
        return a
    h, w = (a.shape[0] // f) * f, (a.shape[1] // f) * f
    return a[:h, :w].reshape(h // f, f, w // f, f).mean(axis=(1, 3))


def _file_key(path):
    st = os.stat(path)
    return os.path.abspath(path), st.st_mtime, st.st_size


def _header(path):
    """ (Z, Y, X) of the volume and the bytes of a voxel, from its header
    (kept in memory). """
    import mrcfile

    key = ('shape',) + _file_key(path)
    with _sections_lock:
        if key in _sections:
            return _sections[key]
    with mrcfile.mmap(path, mode='r', permissive=True) as mrc:
        info = tuple(int(n) for n in mrc.data.shape[-3:]), int(mrc.data.itemsize)
    with _sections_lock:
        _sections[key] = info
    return info


def _shape(path):
    """ (Z, Y, X) of the volume. """
    return _header(path)[0]


def _itemsize(path):
    """ Bytes of a voxel of the volume, as stored. """
    return _header(path)[1]


def slab_range(index, slab, n):
    """ The slices [i0, i1) of a slab of `slab` slices centred on `index`
    (an even slab has one more slice below it), cut at the box of n. """
    slab = max(1, min(MAX_SLAB, int(slab or 1)))
    i0 = index - slab // 2
    return max(0, i0), min(n, i0 + slab)


def _z_section(path, index):
    """ The whole Z section `index` as float32 (kept in memory, the least
    recently used dropped) and the seconds it took to read. """
    import mrcfile

    t0 = time.time()
    key = ('z',) + _file_key(path) + (index,)
    with _sections_lock:
        if key in _sections:
            _sections.move_to_end(key)
            return _sections[key], 0.0
    with mrcfile.mmap(path, mode='r', permissive=True) as mrc:
        a = np.array(mrc.data[index], dtype=np.float32)
    with _sections_lock:
        _sections[key] = a
        sizes = [(k, x.nbytes) for k, x in _sections.items() if isinstance(x, np.ndarray)]
        total = sum(n for _, n in sizes)
        for k, n in sizes[:-1]:
            if total <= _SECTIONS_BYTES:
                break
            del _sections[k]
            total -= n
    return a, time.time() - t0


def volume_value(path, x, y, z):
    """ The value of the voxel (x, y, z) of the volume, None outside of it
    (its Z section is kept in memory: the next values of that section are
    read at once). """
    zdim, ydim, xdim = _shape(path)
    x, y, z = (int(round(float(v))) for v in (x, y, z))
    if not (0 <= x < xdim and 0 <= y < ydim and 0 <= z < zdim):
        return None
    section, _ = _z_section(path, z)
    value = float(section[y, x])
    return value if math.isfinite(value) else None


def _drop_idle_volume(start=False):
    """ Let go the map of the volume when it was not used for _VOLUME_IDLE
    seconds, else look again later. start: begin to watch it (once: a
    volume mapped while another one is watched is watched by the same
    timer). """
    with _volume_lock:
        if start:
            if _volume.get('watched'):
                return
            _volume['watched'] = True
        left = _VOLUME_IDLE - (time.time() - _volume['used'])
        if _volume['data'] is None or left <= 0:
            _volume.update(key=None, data=None, watched=False)
            return
    timer = threading.Timer(left + 1, _drop_idle_volume)
    timer.daemon = True
    timer.start()


def _read_through(data):
    """ Read the mapped volume once, in order (a chunk at a time, nothing is
    kept): its pages are then in the file cache of the system, where the
    strided reads of the X sections find them. """
    Z = data.shape[0]
    n = max(1, min(Z, _VOLUME_CHUNK // max(1, data.nbytes // max(1, Z))))
    buf = np.empty((n,) + data.shape[1:], dtype=data.dtype)
    for i in range(0, Z, n):
        part = data[i:i + n]
        np.copyto(buf[:len(part)], part)
        # The other requests of this process go on meanwhile
        time.sleep(0)


def _whole_volume(path, load=False):
    """ The whole volume (Z, Y, X) as a memory map of its file, or None: the
    one kept (another file: let go first, then this one), mapped now with
    `load` when its data is at most _VOLUME_BYTES; and the seconds it took
    to read (0 if nothing was read). With `load` its pages are read into
    the file cache: when it is mapped, and again when it was not used for
    _VOLUME_FRESH seconds. Read once: the other requests that need it whole
    wait for it, those that do not (load False) go on reading the file. """
    import mrcfile

    key = _file_key(path)

    def kept():
        """ The map kept (now used), the seconds since it was used and when
        it was read through. """
        with _volume_lock:
            if _volume['key'] == key and _volume['data'] is not None:
                idle = time.time() - _volume['used']
                _volume['used'] = time.time()
                return _volume['data'], idle, _volume.get('read', 0.0)
        return None, 0.0, 0.0

    t0 = time.time()
    data, idle, _ = kept()
    if not load or (data is not None and idle <= _VOLUME_FRESH):
        return data, 0.0
    with _volume_load_lock:
        # Read by another request meanwhile (this one waited for it)
        data, _, read = kept()
        if data is not None and read >= t0:
            return data, time.time() - t0
        if data is None:
            with mrcfile.mmap(path, mode='r', permissive=True) as mrc:
                d = mrc.data
                if d.nbytes > _VOLUME_BYTES:
                    return None, 0.0
                shape, dtype, offset = d.shape, d.dtype, d.offset
            # The volume of another file is let go before this one is read
            with _volume_lock:
                _volume.update(key=None, data=None)
            # A map of its own: it lives as long as something uses it
            data = np.memmap(path, dtype=dtype, mode='r', offset=offset, shape=shape)
        _read_through(data)
        with _volume_lock:
            _volume.update(key=key, data=data, used=time.time(), read=time.time())
    _drop_idle_volume(start=True)
    return data, time.time() - t0


def _read(path, axis, index, h0, h1, v0, v1, slab=1):
    """ The window of a section (rows: vertical, columns: horizontal) as
    float32, the mean of its slab (the window itself without one, slab 1)
    and the seconds it took to read (0 if it was in memory). Z sections are
    contiguous in the file: they are read whole once and kept in memory. X
    and Y sections are strided, so only the window is read. """
    import mrcfile

    t0 = time.time()
    Z, Y, X = _shape(path)
    i0, i1 = slab_range(index, slab, {'z': Z, 'y': Y, 'x': X}[axis])
    single = i1 - i0 <= 1
    # An X window of too many rows of the file: from the whole volume, read
    # now into the file cache; the other sections too, while it is mapped
    rows_bytes = (h1 - h0) * (v1 - v0) * X * _itemsize(path) if axis == 'x' else 0
    whole, t_whole = _whole_volume(path, load=rows_bytes > _ROWS_BYTES)
    if whole is not None:
        block = {'z': lambda: whole[i0:i1, v0:v1, h0:h1],
                 'y': lambda: whole[v0:v1, i0:i1, h0:h1].transpose(1, 0, 2),
                 'x': lambda: whole[h0:h1, v0:v1, i0:i1].transpose(2, 1, 0)}[axis]()
        a = np.array(block[index - i0], dtype=np.float32)
        mean = a if single else block.astype(np.float32).mean(axis=0)
        return a, mean, t_whole
    if axis == 'z':
        a, t_read = _z_section(path, index)
        a = a[v0:v1, h0:h1]
        if single:
            return a, a, t_read
        mean = np.zeros(a.shape, dtype=np.float32)
        if (i1 - i0) * Y * X * 4 <= _SECTIONS_BYTES // 2:
            for i in range(i0, i1):
                s, t = _z_section(path, i)
                mean += s[v0:v1, h0:h1]
                t_read += t
        else:
            # Sections too large to keep the slab in memory (it would push
            # its own slices out and read them whole again for every view):
            # only the window of each slice, from the file
            t1 = time.time()
            with mrcfile.mmap(path, mode='r', permissive=True) as mrc:
                for i in range(i0, i1):
                    mean += mrc.data[i, v0:v1, h0:h1]
            t_read += time.time() - t1
        return a, mean / (i1 - i0), t_read
    with mrcfile.mmap(path, mode='r', permissive=True) as mrc:
        data = mrc.data
        if axis == 'y':
            block = np.array(data[v0:v1, i0:i1, h0:h1], dtype=np.float32)
            a = block[:, index - i0, :]
            mean = a if single else block.mean(axis=1)
        else:
            # x upright (rows y, columns z): each voxel is in another row of
            # the file; the whole rows of the window are much faster to read
            # (over a network file system) than one voxel of each, but only
            # a small window is worth it: a larger one was cut from the
            # whole volume above, unless that is too large to read at once
            # (then: zoom in more). The slab is cut from the same rows
            nbytes = (h1 - h0) * (v1 - v0) * data.shape[-1] * data.itemsize
            if nbytes > _ROWS_BYTES:
                raise CropTooLarge(
                    f'The X window reads {nbytes / 1024 ** 2:.0f} MB of the '
                    f'file (at most {_ROWS_BYTES / 1024 ** 2:.0f} MB): zoom in more')
            rows = np.array(data[h0:h1, v0:v1, :])
            a = np.array(rows[:, :, index].T, dtype=np.float32)
            mean = a if single else rows[:, :, i0:i1].astype(np.float32).mean(axis=2).T
    return a, mean, time.time() - t0


def volume_crop(path, axis, index, x0, y0, w, h, max_w, max_h,
                levels=None, sigma=0, thumb_binning=1, slab=1, fixed_levels=False):
    """ PNG (base64) of the window (x0, y0, w, h) of section `index` of `axis`
    (section voxels: horizontal, vertical; see the module doc), at most
    max_w x max_h pixels. levels: [low, high] mapped to 0 and 255 (the
    thumbnail's, see slice_levels), else the 1-99 percentiles of the window.
    sigma: Gaussian low-pass in voxels (0: none). thumb_binning: voxels per
    pixel of the thumbnail the levels come from. slab: slices averaged around
    the section (1: none; see slab_range). fixed_levels: the levels are
    values of the volume shown the same everywhere (one grey scale for all
    its slices, e.g. a score map): they are used as they are, not scaled by
    the spread of the crop. """
    import PIL.Image

    t0 = time.time()
    if axis not in ('x', 'y', 'z'):
        raise Exception(f'Invalid axis: {axis}')
    sigma = min(MAX_SIGMA, max(0.0, float(sigma or 0)))
    max_w = max(1, min(MAX_OUTPUT, int(max_w)))
    max_h = max(1, min(MAX_OUTPUT, int(max_h)))
    Z, Y, X = _shape(path)
    H, V, N = {'z': (X, Y, Z), 'y': (X, Z, Y), 'x': (Z, Y, X)}[axis]
    index = min(max(int(index), 0), N - 1)
    h0 = min(max(int(math.floor(x0)), 0), H - 1)
    v0 = min(max(int(math.floor(y0)), 0), V - 1)
    h1 = min(max(int(math.ceil(x0 + w)), h0 + 1), H)
    v1 = min(max(int(math.ceil(y0 + h)), v0 + 1), V)
    # Integer binning to the output size (never more pixels than voxels)
    f = max(1, math.ceil((h1 - h0) / max_w), math.ceil((v1 - v0) / max_h))
    # A margin for the filter, cut afterwards
    m = int(math.ceil(3 * sigma)) if sigma > 0 else 0
    rh0, rv0 = max(h0 - m, 0), max(v0 - m, 0)
    rh1, rv1 = min(h1 + m, H), min(v1 + m, V)
    # The section itself (the levels are those of a single slice) and what
    # is shown: the mean of its slab
    one, a, t_read = _read(path, axis, index, rh0, rh1, rv0, rv1, slab)
    i0, i1 = slab_range(index, slab, N)

    window = (slice(v0 - rv0, v1 - rv0), slice(h0 - rh0, h1 - rh0))
    raw = one[window]
    # Filtered with its margin, then cut
    a = _gaussian(a, sigma)[window] if sigma > 0 else a[window]
    lo, hi = (levels if levels and len(levels) == 2 and levels[1] > levels[0]
              else np.percentile(_block_mean(raw, f), [1, 99]))
    lo, hi = float(lo), float(hi)
    a = _block_mean(a, f)
    # The levels are the thumbnail's, whose pixels average thumb_binning
    # voxels: the values shown here (other binning, filtered) spread more or
    # less, so the levels are scaled as much around their middle and the
    # contrast looks as the thumbnail's
    tb = max(1, int(round(float(thumb_binning or 1))))
    ref = _block_mean(raw, tb) if tb > 1 and min(raw.shape) >= 2 * tb else raw
    r = float(a.std()) / max(float(ref.std()), 1e-12)
    if fixed_levels and levels:
        pass  # The grey scale of the volume: the same in every crop
    elif np.isfinite(r) and r > 0:
        mid = 0.5 * (lo + hi)
        lo, hi = mid - (mid - lo) * r, mid + (hi - mid) * r
    u8 = np.clip((a - lo) * (255.0 / max(hi - lo, 1e-12)), 0, 255).astype(np.uint8)
    buf = io.BytesIO()
    PIL.Image.fromarray(u8).save(buf, format='PNG')
    return {
        'image': base64.b64encode(buf.getvalue()).decode('utf-8'),
        'axis': axis,
        'index': index,
        # Voxels of the section covered by the image
        'x0': h0, 'y0': v0, 'w': u8.shape[1] * f, 'h': u8.shape[0] * f,
        'binning': f,
        'sigma': sigma,
        # Slices averaged (cut at the box)
        'slab': i1 - i0,
        'timing': {'read': round(t_read, 4), 'cached': t_read == 0,
                   'total': round(time.time() - t0, 4)},
    }
