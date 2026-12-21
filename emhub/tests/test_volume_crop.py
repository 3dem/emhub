"""
Full-resolution crops of the sections of a volume (emhub.data.volume_crop):
any slice of the three axes, the mean of a slab of slices around it, and
the X sections cut from the whole volume (a memory map, no copy).

    python -m unittest emhub.tests.test_volume_crop
"""

import base64
import io
import os
import tempfile
import unittest

import mrcfile
import numpy as np
import PIL.Image

from emhub.data import volume_crop as vc
from emhub.data.volume_crop import CropTooLarge, slab_range, volume_crop, _read


class TestVolumeCrop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        rng = np.random.default_rng(1)
        # (Z, Y, X) = (12, 20, 16)
        cls.data = rng.normal(size=(12, 20, 16)).astype(np.float32)
        cls.path = os.path.join(cls.folder.name, 'tomo.mrc')
        with mrcfile.new(cls.path) as mrc:
            mrc.set_data(cls.data)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def _section(self, axis, i):
        """ The section as the crops orient it. """
        d = self.data
        return {'z': lambda: d[i], 'y': lambda: d[:, i, :], 'x': lambda: d[:, :, i].T}[axis]()

    def test_slab_range(self):
        self.assertEqual(slab_range(5, 1, 12), (5, 6))
        self.assertEqual(slab_range(5, 3, 12), (4, 7))
        # An even slab has one more slice below
        self.assertEqual(slab_range(5, 4, 12), (3, 7))
        # Cut at the box
        self.assertEqual(slab_range(0, 5, 12), (0, 3))
        self.assertEqual(slab_range(11, 5, 12), (9, 12))
        self.assertEqual(slab_range(5, 0, 12), (5, 6))

    def test_read_any_slice(self):
        # Every slice of the three axes (not only those with a thumbnail)
        for axis, n in (('z', 12), ('y', 20), ('x', 16)):
            for i in (0, 3, n - 1):
                s = self._section(axis, i)
                one, mean, _ = _read(self.path, axis, i, 0, s.shape[1], 0, s.shape[0])
                np.testing.assert_allclose(one, s, rtol=1e-6)
                np.testing.assert_allclose(mean, s, rtol=1e-6)

    def test_slab_is_the_mean(self):
        for axis, n in (('z', 12), ('y', 20), ('x', 16)):
            for i, slab in ((5, 3), (5, 4), (0, 5), (n - 1, 6)):
                i0, i1 = slab_range(i, slab, n)
                expected = np.mean([self._section(axis, k) for k in range(i0, i1)], axis=0)
                s = self._section(axis, i)
                # A window of the section
                h0, h1, v0, v1 = 2, s.shape[1] - 1, 1, s.shape[0] - 2
                one, mean, _ = _read(self.path, axis, i, h0, h1, v0, v1, slab)
                np.testing.assert_allclose(one, s[v0:v1, h0:h1], rtol=1e-6)
                np.testing.assert_allclose(mean, expected[v0:v1, h0:h1], rtol=1e-5, atol=1e-6)

    def test_crop_with_slab(self):
        levels = [-2.0, 2.0]
        for axis, (w, h) in (('z', (16, 20)), ('y', (16, 12)), ('x', (12, 20))):
            one = volume_crop(self.path, axis, 5, 0, 0, w, h, 64, 64, levels=levels)
            slab = volume_crop(self.path, axis, 5, 0, 0, w, h, 64, 64, levels=levels, slab=5)
            self.assertEqual(one['slab'], 1)
            self.assertEqual(slab['slab'], 5)
            for c in (one, slab):
                img = PIL.Image.open(io.BytesIO(base64.b64decode(c['image'])))
                self.assertEqual(img.size, (w, h))
                self.assertEqual((c['x0'], c['y0'], c['w'], c['h'], c['binning']), (0, 0, w, h, 1))
            # Another picture, with the contrast of the single slice (the
            # levels follow the lower spread of the mean)
            a = np.asarray(PIL.Image.open(io.BytesIO(base64.b64decode(one['image']))), dtype=float)
            b = np.asarray(PIL.Image.open(io.BytesIO(base64.b64decode(slab['image']))), dtype=float)
            self.assertFalse(np.array_equal(a, b))
            self.assertLess(abs(a.std() - b.std()), 0.25 * a.std())

    def test_crop_fixed_levels(self):
        # One grey scale for the whole volume (e.g. a score map): the crop
        # maps the levels to black and white as they are, at any binning
        levels = [-1.0, 1.5]
        s = self._section('z', 5)
        c = volume_crop(self.path, 'z', 5, 0, 0, 16, 20, 64, 64, levels=levels, fixed_levels=True)
        img = np.asarray(PIL.Image.open(io.BytesIO(base64.b64decode(c['image']))))
        expected = np.clip((s - levels[0]) * (255.0 / (levels[1] - levels[0])), 0, 255).astype(np.uint8)
        np.testing.assert_array_equal(img, expected)
        # Without it the levels follow the spread of the crop (binned here)
        a = volume_crop(self.path, 'z', 5, 0, 0, 16, 20, 8, 10, levels=levels, thumb_binning=1)
        b = volume_crop(self.path, 'z', 5, 0, 0, 16, 20, 8, 10, levels=levels, thumb_binning=1,
                        fixed_levels=True)
        self.assertNotEqual(a['image'], b['image'])

    def test_large_x_window_from_memory(self):
        # An X window of more rows than the limit: the whole volume is read
        # once and mapped; the sections are then cut from it, the same values
        rows, kept = vc._ROWS_BYTES, vc._VOLUME_BYTES
        vc._volume.update(key=None, data=None)
        try:
            vc._ROWS_BYTES = 64
            for axis, n in (('x', 16), ('y', 20), ('z', 12)):
                for i, slab in ((5, 1), (5, 4), (n - 1, 6)):
                    i0, i1 = slab_range(i, slab, n)
                    expected = np.mean([self._section(axis, k) for k in range(i0, i1)], axis=0)
                    s = self._section(axis, i)
                    one, mean, _ = _read(self.path, axis, i, 0, s.shape[1], 0, s.shape[0], slab)
                    np.testing.assert_allclose(one, s, rtol=1e-6)
                    np.testing.assert_allclose(mean, expected, rtol=1e-5, atol=1e-6)
                    self.assertIsNotNone(vc._volume['data'])
            # No copy of the volume in the server: a map of the file
            self.assertIsInstance(vc._volume['data'], np.memmap)
            # A volume too large to keep: the window is skipped, as before
            vc._volume.update(key=None, data=None)
            vc._VOLUME_BYTES = 64
            with self.assertRaises(CropTooLarge):
                _read(self.path, 'x', 5, 0, 12, 0, 20)
            self.assertIsNone(vc._volume['data'])
            # ... but not the small windows, nor the other sections
            _read(self.path, 'x', 5, 0, 1, 0, 1)
            _read(self.path, 'y', 5, 0, 16, 0, 12)
        finally:
            vc._ROWS_BYTES, vc._VOLUME_BYTES = rows, kept
            vc._volume.update(key=None, data=None)

    def test_idle_volume_is_dropped(self):
        idle = vc._VOLUME_IDLE
        try:
            self.assertIsNotNone(vc._whole_volume(self.path, load=True)[0])
            # Kept: the next one reads nothing
            self.assertEqual(vc._whole_volume(self.path)[1], 0.0)
            vc._VOLUME_IDLE = 0
            vc._drop_idle_volume()
            self.assertIsNone(vc._whole_volume(self.path)[0])
        finally:
            vc._VOLUME_IDLE = idle
            vc._volume.update(key=None, data=None)

    def test_another_volume_replaces_the_one_kept(self):
        # The volume kept is let go before another one is read (never two)
        other = os.path.join(self.folder.name, 'other.mrc')
        with mrcfile.new(other) as mrc:
            mrc.set_data(self.data[::-1].copy())
        seen = []
        read_through = vc._read_through
        try:
            vc._whole_volume(self.path, load=True)
            vc._read_through = lambda data: (seen.append(vc._volume['data']), read_through(data))
            data, _ = vc._whole_volume(other, load=True)
            self.assertEqual(seen, [None])
            np.testing.assert_array_equal(np.asarray(data), self.data[::-1])
            self.assertEqual(vc._volume['key'], vc._file_key(other))
        finally:
            vc._read_through = read_through
            vc._volume.update(key=None, data=None)

    def test_volume_read_again_when_not_fresh(self):
        # Not used for a while: read again before an X window (its pages
        # may be gone), not for the other sections
        fresh, reads = vc._VOLUME_FRESH, []
        read_through = vc._read_through
        try:
            vc._read_through = lambda data: (reads.append(1), read_through(data))
            vc._whole_volume(self.path, load=True)
            vc._whole_volume(self.path, load=True)
            self.assertEqual(len(reads), 1)
            vc._VOLUME_FRESH = -1
            self.assertIsNotNone(vc._whole_volume(self.path)[0])
            self.assertEqual(len(reads), 1)
            vc._whole_volume(self.path, load=True)
            self.assertEqual(len(reads), 2)
        finally:
            vc._VOLUME_FRESH, vc._read_through = fresh, read_through
            vc._volume.update(key=None, data=None)

    def test_slab_of_large_sections(self):
        # Sections too large to keep the slab in memory: the window of each
        # slice is read from the file, the same mean, and they are not kept
        kept = vc._SECTIONS_BYTES
        try:
            vc._SECTIONS_BYTES = 4 * self.data[0].nbytes
            with vc._sections_lock:
                for k in [k for k in vc._sections if k[0] == 'z']:
                    del vc._sections[k]
            i0, i1 = slab_range(5, 6, 12)
            one, mean, _ = _read(self.path, 'z', 5, 2, 15, 1, 18, 6)
            np.testing.assert_allclose(one, self.data[5][1:18, 2:15], rtol=1e-6)
            np.testing.assert_allclose(mean, self.data[i0:i1].mean(axis=0)[1:18, 2:15], rtol=1e-5, atol=1e-6)
            with vc._sections_lock:
                self.assertEqual([k[-1] for k in vc._sections if k[0] == 'z'], [5])
        finally:
            vc._SECTIONS_BYTES = kept

    def test_slab_at_the_box_edge(self):
        c = volume_crop(self.path, 'z', 0, 0, 0, 16, 20, 64, 64, slab=9)
        self.assertEqual(c['slab'], 5)


if __name__ == '__main__':
    unittest.main()
