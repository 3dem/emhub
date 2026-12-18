# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
""" The stages of a tomo OTF dashboard, by the tilt series its tilt analysis
(emw-tilt-analyze) is of: motion corrected ones, the aligned ones of an
alignment job, or those of a job that does every stage (Warp OTF, the
AreTomo3 pipeline).  On synthetic projects (make_tomo_otf_project):

    python -m unittest emhub.tests.test_tomo_otf_stages
"""

import os
import shutil
import tempfile
import unittest

from emhub.data.processing.tomo_otf import OtfSession, NO_JOB, COL_IMAGE_QC
from emhub.tests.make_tomo_otf_project import (write_project, write_multi_stage_project,
                                               N_TILTS)

MCTF, ALIGN, TOMO = 'WarpMctf/job003', 'WarpTsAlign/job004', 'WarpCtfRec/job005'


class TestTomoOtfStages(unittest.TestCase):
    def setUp(self):
        self.path = tempfile.mkdtemp(prefix='emhub_tomo_otf_stages_')

    def tearDown(self):
        shutil.rmtree(self.path, ignore_errors=True)

    @staticmethod
    def _stageIds(session):
        return {key: job.id if job else None for key, job in session.stages().items()}

    @staticmethod
    def _options(session, key):
        return [o['id'] for o in session.downstream()[key]['options']]

    @staticmethod
    def _counts(session):
        return {c['key']: (c['jobId'], c['done']) for c in session.summary()['stages']}

    def _checkAligned(self, session, n, tomograms=True):
        """ Every tilt series has its alignment, aligned stack and tomogram. """
        series = session.tilt_series()
        self.assertEqual(len(series), n)
        for ts in series:
            self.assertTrue(ts.alignedStack and ts.alignedStack != 'None', ts.tomoName)
            self.assertEqual(bool(ts.tomogram), tomograms, ts.tomoName)
            self.assertIn('align', ts.stagesSeen)
            # The alignment of its tilts, and their motion and CTF
            self.assertIsNotNone(ts.shift, ts.tomoName)
            self.assertIsNotNone(ts.tiltAxis, ts.tomoName)
            self.assertIsNotNone(ts.motion, ts.tomoName)
            self.assertIsNotNone(ts.defocus, ts.tomoName)
            self.assertEqual(len(ts.tilts), N_TILTS)

    # -- one job per stage --------------------------------------------------
    def test_motion_corrected_input(self):
        write_project(self.path, n_ts=4, image_qc=True)
        session = OtfSession(self.path)
        self.assertEqual(session.analysis()['input'], f'{MCTF}/tilt_series.star')
        self.assertEqual(self._stageIds(session),
                         {'import': 'EMwrap/job001', 'motioncorr': MCTF, 'ctf': MCTF,
                          'align': ALIGN, 'tomogram': TOMO})
        self._checkAligned(session, 4)

    def test_alignment_input(self):
        """ The analysis of the aligned tilt series of an alignment job:
        that job is the alignment, with the reconstructions made of it. """
        write_project(self.path, n_ts=4, image_qc=True, analysis_stage=2)
        session = OtfSession(self.path)
        self.assertEqual(session.analysis()['input'], f'{ALIGN}/aligned_tilt_series.star')
        # The import, through the motion correction the alignment read
        self.assertEqual(self._stageIds(session),
                         {'import': 'EMwrap/job001', 'motioncorr': ALIGN, 'ctf': ALIGN,
                          'align': ALIGN, 'tomogram': TOMO})
        self.assertEqual(self._options(session, 'align'), [ALIGN])
        self.assertEqual(self._options(session, 'tomogram'), [TOMO])
        self._checkAligned(session, 4)
        counts = self._counts(session)
        self.assertEqual(counts['align'], (ALIGN, 4))
        self.assertEqual(counts['tomogram'], (TOMO, 4))
        self.assertTrue(all(COL_IMAGE_QC in t for ts in session.tilt_series() for t in ts.tilts))

        # Without the alignment, neither its reconstructions
        session = OtfSession(self.path, align_job=NO_JOB)
        self.assertEqual((self._stageIds(session)['align'], self._stageIds(session)['tomogram']),
                         (None, None))

    # -- one job for every stage --------------------------------------------
    def _checkMultiStage(self, jobtype, **kwargs):
        ids = write_multi_stage_project(self.path, jobtype, n_ts=3, **kwargs)
        session = OtfSession(self.path)
        multi = ids['multi']
        self.assertEqual(session.analysis()['input'], f'{multi}/aligned_tilt_series.star')
        self.assertEqual(self._stageIds(session),
                         {'import': ids['import'], 'motioncorr': multi, 'ctf': multi,
                          'align': multi, 'tomogram': multi})
        self.assertEqual(session.stages()['align'].output_star(),
                         f'{multi}/aligned_tilt_series.star')
        self.assertEqual(session.stages()['tomogram'].output_star(), f'{multi}/tomograms.star')
        self.assertEqual(self._options(session, 'align'), [multi])
        self.assertEqual(self._options(session, 'tomogram'), [multi])
        self._checkAligned(session, 3)
        self.assertEqual(self._counts(session),
                         {'import': (ids['import'], 3), 'motioncorr': (multi, 3),
                          'ctf': (multi, 3), 'align': (multi, 3), 'tomogram': (multi, 3)})
        return session, ids

    def test_warp_otf_input(self):
        session, ids = self._checkMultiStage('emw-warp-otf')
        ts = session.tilt_series()[0]
        self.assertEqual(ts.tomogram, f"{ids['multi']}/tomograms/{ts.tomoName}.mrc")

    def test_aretomo3_input(self):
        """ The same, with the tilts as images of the tilt series stack:
        their jpegs and image measures go by the stack and their number. """
        session, ids = self._checkMultiStage('emw-aretomo3', stack_tilts=True)
        ts = session.tilt_series()[0]
        thumbnails = session.analysis()['thumbnails']
        tilts = sorted(ts.tilts, key=lambda t: t['index'])
        for number in (1, 2, N_TILTS):
            open(session.join(thumbnails, f'{ts.tomoName}_s{number:03d}.jpg'), 'w').close()
        for i, tilt in enumerate(tilts):
            # Every tilt has its own measures, not those of another one
            self.assertIn(COL_IMAGE_QC, tilt)
            thumbnail = session.tilt_thumbnail(tilt)
            if i + 1 in (1, 2, N_TILTS):
                self.assertEqual(thumbnail['path'],
                                 os.path.join(thumbnails, f'{ts.tomoName}_s{i + 1:03d}.jpg'))
            else:
                self.assertIsNone(thumbnail)
        self.assertEqual(len({session._tilt_name(t) for t in tilts}), N_TILTS)

    def test_no_reconstruction(self):
        """ A job that ended without tomograms did not reconstruct. """
        ids = write_multi_stage_project(self.path, 'emw-aretomo3', n_ts=3, tomograms=False)
        session = OtfSession(self.path)
        stages = self._stageIds(session)
        self.assertEqual((stages['align'], stages['tomogram']), (ids['multi'], None))
        self.assertEqual(self._options(session, 'tomogram'), [])
        self._checkAligned(session, 3, tomograms=False)
        self.assertEqual(self._counts(session)['tomogram'], (None, 0))

    def test_running_before_tomograms(self):
        """ While it runs, the job may still write its tomograms. """
        ids = write_multi_stage_project(self.path, 'emw-warp-otf', n_ts=3,
                                        status='Running', tomograms=False)
        session = OtfSession(self.path)
        self.assertEqual(self._stageIds(session)['tomogram'], ids['multi'])
        self.assertEqual(self._counts(session)['tomogram'], (ids['multi'], 0))
        self._checkAligned(session, 3, tomograms=False)

    def test_reconstruction_of_multi_stage(self):
        """ Another reconstruction of the job's aligned tilt series is
        offered beside the job's own, and shown as the newest. """
        ids = write_multi_stage_project(self.path, 'emw-warp-otf', n_ts=3, reconstruct=True)
        multi, rec = ids['multi'], ids['reconstruct']
        session = OtfSession(self.path)
        self.assertEqual(self._options(session, 'tomogram'), [multi, rec])
        self.assertEqual(self._stageIds(session)['tomogram'], rec)
        self.assertTrue(all(ts.tomogram.startswith(rec) for ts in session.tilt_series()))
        session = OtfSession(self.path, tomo_job=multi)
        self.assertEqual(self._stageIds(session)['tomogram'], multi)
        self.assertTrue(all(ts.tomogram.startswith(multi) for ts in session.tilt_series()))
        # The job's own tomograms do not depend on showing its alignment
        session = OtfSession(self.path, align_job=NO_JOB)
        self.assertEqual(self._options(session, 'tomogram'), [multi])


if __name__ == '__main__':
    unittest.main()
