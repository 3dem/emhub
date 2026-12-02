# **************************************************************************
# *
# * Authors:     J.M. de la Rosa Trevin (delarosatrevin@gmail.com)
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# * This program is distributed in the hope that it will be useful,
# * but WITHOUT ANY WARRANTY; without even the implied warranty of
# * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# * GNU General Public License for more details.
# *
# **************************************************************************

"""
Micrograph pane of the SPA viewers with the cached thumbnails of the
micrograph and of its CTF image (emtools Thumbnail.MicrographCache and
CtfCache), that are still shown when the .mrc files of an old project
were removed (see otf_cleanup.py).
"""

import os
import tempfile
import unittest

import numpy as np
import mrcfile

from emhub.blueprints.api_viewers_spa import build_micrograph_pane_content

JOB = 'External/job002'
MIC = f'{JOB}/Micrographs/mic_001.mrc'
CTF = f'{JOB}/CTFs/mic_001_ctf.mrc'


class TestMicrographPaneCache(unittest.TestCase):

    def _write(self, root, rel, shape):
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with mrcfile.new(path) as mrc:
            mrc.set_data(np.random.normal(size=shape).astype(np.float32))
        return path

    def test_cached_thumbnails(self):
        with tempfile.TemporaryDirectory() as root:
            open(os.path.join(root, 'default_pipeline.star'), 'w').close()
            micPath = self._write(root, MIC, (600, 1000))
            ctfPath = self._write(root, CTF, (1, 512, 512))
            row = {'rlnMicrographName': MIC, 'rlnCtfImage': CTF,
                   'rlnDefocusU': '18000', 'rlnDefocusV': '17500'}

            html = build_micrograph_pane_content(root, row)['html']
            self.assertIn('data:image/jpeg;base64,', html)
            self.assertIn('alt="PSD"', html)
            self.assertTrue(os.path.exists(os.path.join(
                root, '.emhub', 'thumbnails', JOB, 'CTFs', 'mic_001_ctf_thumb.jpg')))

            # Removed .mrc files: the cached thumbnails are shown
            os.remove(micPath)
            os.remove(ctfPath)
            self.assertEqual(build_micrograph_pane_content(root, row)['html'], html)

            # Neither the CTF image nor its thumbnail: no PSD, no error
            row['rlnCtfImage'] = f'{JOB}/CTFs/other_ctf.mrc'
            html = build_micrograph_pane_content(root, row)['html']
            self.assertNotIn('alt="PSD"', html)


if __name__ == '__main__':
    unittest.main()
