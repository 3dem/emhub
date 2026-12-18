# **************************************************************************
# *
# * Authors:      Daniel Marchan Torres (danielmarchan3@gmail.com)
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

""" 'Analyze Results' of the template matching jobs (emw-pytom, emw-pytme)
and of emw-extract-coordinates (job_views.PickingScoresView): the table of
tomograms with their scores, the tomogram and its score map (a cell opened
on demand), the plot of the scores with the cut-off and the launch of
emw-extract-coordinates with a cut-off.

    python -m unittest emhub.tests.test_picking_scores_view
"""

import json
import os
import tempfile
import unittest
from unittest import mock

import mrcfile
import numpy as np

from emtools.metadata import RelionStar

from emhub.data.processing.job_views import (
    JOB_VIEW_CLASS,
    job_view_outputs, job_view_value, build_job_view_table, build_job_view_pane)
from emhub.data.processing.picking_scores import create_extract_coordinates

ANGPIX = 10.0
SHAPE = (10, 20, 20)  # z y x

TOMOGRAMS_STAR = """
data_global

loop_
_rlnTomoName
_rlnTomoTiltSeriesStarFile
_rlnTomoTiltSeriesPixelSize
_rlnTomoTomogramBinning
_rlnTomoSizeX
_rlnTomoSizeY
_rlnTomoSizeZ
_rlnTomoReconstructedTomogram
_emwTomoMask
_rlnParticleNumber
TS_01 ts/TS_01.star 1.0 10.0 200 200 100 Tomograms/TS_01.mrc Tomograms/TS_01_mask.mrc 3
TS_02 ts/TS_02.star 1.0 10.0 200 200 100 Tomograms/TS_02.mrc None 1
TS_03 ts/TS_03.star 1.0 10.0 200 200 100 Tomograms/TS_03.mrc None 0
"""

OPTIMISATION_SET = """
data_optimisation_set

loop_
_rlnTomoParticlesFile
_rlnTomoTomogramsFile
%(job)s/particles.star %(job)s/tomograms.star
"""

PARTICLES = """
data_particles

loop_
_rlnTomoName
_rlnCenteredCoordinateXAngst
_rlnCenteredCoordinateYAngst
_rlnCenteredCoordinateZAngst
_rlnLCCmax
TS_01 -50 0 0 0.41
TS_01 50 0 0 0.62
TS_01 0 20 0 0.35
TS_02 0 0 0 0.5
"""

PICKING = 'PyTom/job001'
EXTRACT = 'ExtractCoordinates/job002'


class TestPickingScoresView(unittest.TestCase):
    """ A PyTom job of 3 tomograms (TS_03 without particles nor score map)
    and an extraction of its score maps. """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(self._p('Tomograms'))
        for name in ('TS_01', 'TS_02', 'TS_03'):
            self._mrc(f'Tomograms/{name}.mrc', np.zeros(SHAPE, np.float32))
        mask = np.zeros(SHAPE, np.int8)
        mask[:, :, :10] = 1
        self._mrc('Tomograms/TS_01_mask.mrc', mask)
        self._job(PICKING, 'emw-pytom', {
            'pytom_extract.particle-diameter': 60, 'pytom_extract.n': 500,
            'pytom_extract.number-of-false-positives': 1,
            'queue.name': 'gpu_queue', 'queue.param.gpus': 2, 'gpus': 2})
        rng = np.random.default_rng(1)
        for name in ('TS_01', 'TS_02'):
            prefix = os.path.join(PICKING, 'Coordinates', name)
            data = np.abs(rng.normal(0, 0.05, SHAPE)).astype(np.float32)
            self._mrc(f'{prefix}_scores.mrc', data)
            with open(self._p(f'{prefix}_job.json'), 'w') as f:
                json.dump({'voxel_size': ANGPIX, 'tomo_id': name,
                           'tomo_shape': list(SHAPE[::-1]),
                           'search_x': [0, SHAPE[2]], 'search_y': [0, SHAPE[1]],
                           'search_z': [0, SHAPE[0]],
                           'job_stats': {'search_space': data.size * 100,
                                         'variance': 0.0025, 'std': 0.05}}, f)
        self._job(EXTRACT, 'emw-extract-coordinates', {
            'input_coordinates': f'{PICKING}/optimisation_set.star',
            'false_positives': '50', 'particle_diameter': '80', 'gpus': '1'})

    def tearDown(self):
        self.tmp.cleanup()

    def _p(self, rel):
        return os.path.join(self.root, rel)

    def _write(self, rel, text):
        with open(self._p(rel), 'w') as f:
            f.write(text)

    def _mrc(self, rel, data):
        with mrcfile.new(self._p(rel), overwrite=True) as mrc:
            mrc.set_data(data)
            mrc.voxel_size = ANGPIX

    def _job(self, job, jobtype, params):
        os.makedirs(self._p(os.path.join(job, 'Coordinates')))
        RelionStar.write_jobstar(jobtype, params, self._p(f'{job}/job.star'))
        self._write(f'{job}/tomograms.star', TOMOGRAMS_STAR)
        self._write(f'{job}/particles.star', PARTICLES)
        self._write(f'{job}/optimisation_set.star', OPTIMISATION_SET % {'job': job})

    def _table(self, job):
        return build_job_view_table(self.root, job_view_value(job, 'picking-scores'))

    def _pane(self, job, action, tomo):
        return build_job_view_pane(self.root, job_view_value(job, 'picking-scores'),
                                   action, {'tomoName': tomo})

    def test_outputs(self):
        # The view of the three job types, also while they run; not before
        # the first tomogram is picked
        for jobtype in ('emw-pytom', 'emw-pytme', 'emw-extract-coordinates'):
            for status in ('Succeeded', 'Running'):
                outputs = job_view_outputs(PICKING, jobtype, self._p(PICKING), status)
                self.assertEqual([o['outputName'] for o in outputs], ['Analyze Results'],
                                 (jobtype, status))
        self.assertEqual(job_view_outputs(PICKING, 'emw-subset-particles', self._p(PICKING)), [])
        os.remove(self._p(f'{PICKING}/tomograms.star'))
        self.assertEqual(job_view_outputs(PICKING, 'emw-pytom', self._p(PICKING)), [])

    def test_table(self):
        table = self._table(PICKING)
        self.assertIn('PyTom', table['title'])
        self.assertIn('3 tomograms, 4 particles; cut-off: 1 false positives', table['title'])
        rows = {r['id']: r for r in table['rows']}
        self.assertEqual(list(rows), ['TS_01', 'TS_02', 'TS_03'])
        cells = rows['TS_01']['cells']
        self.assertEqual((cells['particles'], cells['maxScore'], cells['medianScore'],
                          cells['minScore'], cells['scoreMap']),
                         (3, 0.62, 0.41, 0.35, 'yes'))
        self.assertEqual((rows['TS_03']['cells']['particles'], rows['TS_03']['cells']['scoreMap']),
                         (0, 'missing'))
        # The scores plot only with particles
        actions = lambda name: [a['id'] for a in rows[name]['cellContexts']['view']['actions']]
        self.assertEqual(actions('TS_01'), ['tomo-view', 'scores-plot'])
        self.assertEqual(actions('TS_03'), ['tomo-view'])
        self.assertEqual(table['initialAction'], {'rowId': 'TS_01', 'actionId': 'tomo-view'})
        # A 'Selected' checkbox per tomogram, in the column of the subset of
        # the coordinates table, and the link to that table: the tomograms
        # unchecked here stay unchecked there (emflow carries the edits)
        self.assertEqual(table['columns'][0], {
            'id': 'include', 'label': 'Selected', 'align': 'center', 'width': 70})
        for row in table['rows']:
            self.assertIs(row['cells']['include'], True)
            self.assertEqual(row['cellContexts']['include'],
                             {'edit': {'type': 'boolean', 'field': 'include'}})
        link, = table['links']
        self.assertEqual((link['label'], link['icon']), ('Tomograms table', 'table'))
        self.assertEqual(link['target'], {
            'pointerClass': 'TomoCoordinates', 'label': 'Coordinates',
            'path': f'{PICKING}/optimisation_set.star'})
        # ... whose rows have the same ids (the tomogram names)
        from emhub.blueprints.api_viewers import build_tomocoordinates_table
        coords = build_tomocoordinates_table(link['target']['path'], root=self.root)
        self.assertEqual({str(r['id']) for r in coords['rows']},
                         {str(r['id']) for r in table['rows']})
        # The wizard of emw-extract-coordinates, with the cut-off of the job
        action, = table['editActions']
        self.assertEqual((action['id'], action['disabled']), ('extract-coordinates', False))
        self.assertEqual(action['wizard'], {
            'jobType': 'emw-extract-coordinates', 'wizardId': 'score_cutoff',
            'params': {'input_coordinates': f'{PICKING}/optimisation_set.star',
                       'false_positives': '1'}})

    def test_table_extract(self):
        # An extraction: the score maps of its picking job, its own cut-off
        # and the params a new extraction keeps
        table = self._table(EXTRACT)
        self.assertIn(f'score maps of {PICKING}', table['title'])
        self.assertIn('cut-off: 50 false positives', table['title'])
        self.assertEqual(table['editActions'][0]['wizard']['params'], {
            'input_coordinates': f'{EXTRACT}/optimisation_set.star',
            'particle_diameter': '80', 'gpus': '1', 'false_positives': '50'})

    def test_table_no_maps(self):
        for name in ('TS_01', 'TS_02'):
            os.remove(self._p(f'{PICKING}/Coordinates/{name}_scores.mrc'))
        action, = self._table(PICKING)['editActions']
        self.assertTrue(action['disabled'])
        self.assertIn('not found', action['title'])

    def test_pane(self):
        for job in (PICKING, EXTRACT):
            # The tomogram alone at first, with its particles and mask; the
            # score map is a cell the user opens (built then, by a request
            # of another pane of this view)
            pane = self._pane(job, 'tomo-view', 'TS_01')
            self.assertEqual((pane['kind'], pane['layout'], pane['linked']),
                             ('grid', 'cols', True), job)
            self.assertEqual(list(pane['cells']), ['left'])
            left = pane['cells']['left']
            self.assertEqual((left['kind'], left['title']), ('imageSlider', 'Tomogram'))
            self.assertEqual(len(left['coordinates']['x']), 3)
            self.assertIn('mask', left['viewerConfig'])
            self.assertNotIn('note', left)
            self.assertNotIn('value', left)
            cell = pane['optional']['right']
            self.assertEqual((cell['label'], cell['title']), ('Open score map', 'PyTom score map'))
            request = cell['source']['payload']
            self.assertTrue(cell['source']['path'].endswith('/resolve_table_view_pane'))
            self.assertEqual(
                (request['pointerClass'], request['outputPath'], request['actionId'], request['row']),
                (JOB_VIEW_CLASS, job_view_value(job, 'picking-scores'), 'score-map',
                 {'cells': {'tomoName': 'TS_01'}}))

            # The score map, as that request builds it: only its slices
            # (the select tool always on, no particles), on the grid of
            # the tomogram
            right = build_job_view_pane(request['root'], request['outputPath'],
                                        request['actionId'], request['row']['cells'])
            self.assertEqual((right['kind'], right['title']), ('imageSlider', 'PyTom score map'))
            self.assertEqual(right['dimensions'], left['dimensions'])
            self.assertNotIn('coordinates', right)
            config = right['viewerConfig']
            self.assertEqual(config['tabs'], {'view3d': False, 'volume3d': False})
            self.assertEqual(config['tools']['select'], 'always')
            self.assertFalse(config['tools']['ruler'] or config['tools']['particles']
                             or config['tools']['help'])
            # One grey scale for all its slices (from the median of the map
            # to its highest particle), a note that says so, and the score
            # under the cross of the viewer
            levels = {tuple(v) for a in 'xyz' for v in right['axes'][a]['levels'].values()}
            self.assertEqual(len(levels), 1)
            low, high = levels.pop()
            self.assertAlmostEqual(high, 0.62, places=4)
            self.assertTrue(0 < low < 0.1)
            self.assertEqual(right['note'], f'Score: black ≤ {low:.2f}, white ≥ 0.62')
            # ... also in the crops of its sections (zoomed, the zoom view)
            self.assertTrue(right['crop']['payload']['fixedLevels'])
            self.assertNotIn('fixedLevels', left['crop']['payload'])
            self.assertEqual((right['value']['label'], right['value']['payload']['path']),
                             ('Score', f'{PICKING}/Coordinates/TS_01_scores.mrc'))
        # No score map: the tomogram, without the cell to open
        pane = self._pane(PICKING, 'tomo-view', 'TS_03')
        self.assertEqual(pane['cells']['left']['kind'], 'imageSlider')
        self.assertNotIn('optional', pane)
        self.assertEqual(self._pane(PICKING, 'score-map', 'TS_03')['kind'], 'empty')
        with self.assertRaises(Exception):
            self._pane(PICKING, 'tomo-view', 'TS_09')

    def test_link_from_coordinates(self):
        # The coordinates table of these jobs has a link to this view
        from emhub.blueprints.api_viewers import picking_scores_link
        for job in (PICKING, EXTRACT):
            link = picking_scores_link(self.root, f'{job}/optimisation_set.star')
            self.assertEqual((link['label'], link['icon']), ('Analyze Results', 'plots'))
            self.assertEqual(link['target'], {
                'pointerClass': JOB_VIEW_CLASS, 'label': 'Analyze Results',
                'path': job_view_value(job, 'picking-scores')})
        # Not for the coordinates of another job, or outside a job
        os.makedirs(self._p('Other/job009'))
        with open(self._p('Other/job009/tomograms.star'), 'w') as f:
            f.write('data_global\n')
        self.assertIsNone(picking_scores_link(self.root, 'Other/job009/optimisation_set.star'))
        self.assertIsNone(picking_scores_link(self.root, '../x/optimisation_set.star'))
        self.assertIsNone(picking_scores_link(None, f'{PICKING}/optimisation_set.star'))

    def test_voxel_value(self):
        from emhub.data.volume_crop import volume_value
        path = self._p(f'{PICKING}/Coordinates/TS_01_scores.mrc')
        with mrcfile.open(path) as mrc:
            self.assertAlmostEqual(volume_value(path, 7, 3, 2), float(mrc.data[2, 3, 7]), places=6)
            self.assertAlmostEqual(volume_value(path, '7', 3.2, 2), float(mrc.data[2, 3, 7]), places=6)
        self.assertIsNone(volume_value(path, 20, 3, 2))
        self.assertIsNone(volume_value(path, 0, 0, -1))

    def test_scores_plot(self):
        from emhub.data.processing.picking_scores import load_picking_scores
        from emwrap.base.score_maps import cached_candidates

        ps = load_picking_scores(self.root, self._p(PICKING))
        self.assertIsNone(cached_candidates(ps.matching, 'TS_01', ps.settings()))
        plot = self._pane(PICKING, 'scores-plot', 'TS_01')
        self.assertEqual(plot['kind'], 'plotly')
        trace = plot['figure']['data'][0]
        self.assertEqual((trace['x'], trace['y']), ([1, 2, 3], [0.62, 0.41, 0.35]))
        # The whole text of the hover (no trace name cut at its side)
        self.assertIn('<extra></extra>', trace['hovertemplate'])
        # The cut-off of the job in this tomogram, as a line at its score:
        # the peaks are found for it (no wizard needed before) and kept
        cands = cached_candidates(ps.matching, 'TS_01', ps.settings())
        self.assertIsNotNone(cands)
        cutoff = cands.cutoff(ps.settings())
        layout = plot['figure']['layout']
        line, = layout['shapes']
        self.assertEqual((line['xref'], line['x0'], line['x1']), ('paper', 0, 1))
        self.assertAlmostEqual(line['y0'], cutoff, places=6)
        self.assertEqual(line['y0'], line['y1'])
        note, = layout['annotations']
        self.assertEqual(note['text'], f'Cut-off: score {cutoff:.4f} ({ps.cutoff_text()})')
        # ... and the peaks under the particles, what a lower one would add
        if len(cands) > 3:
            below = plot['figure']['data'][1]
            self.assertEqual(below['name'], 'Peaks not extracted (lower scores)')
            self.assertIn('<extra></extra>', below['hovertemplate'])
            self.assertEqual(below['x'][0], 4)
            self.assertLessEqual(len(below['x']), 50)
        # Particles under the cut-off of the job params (e.g. the launcher
        # of the program gave another one): the cut-off they show
        with mock.patch('emhub.data.processing.picking_scores._tomogram_cutoff',
                        return_value=(cands, 0.5)):
            plot = self._pane(PICKING, 'scores-plot', 'TS_01')
        line, = plot['figure']['layout']['shapes']
        self.assertAlmostEqual(line['y0'], 0.35, places=6)
        text = plot['figure']['layout']['annotations'][0]['text']
        self.assertTrue(text.startswith('Cut-off used: about score 0.3500 (about '), text)
        # Without the score map: the particles only
        os.remove(self._p(f'{PICKING}/Coordinates/TS_02_scores.mrc'))
        plot = self._pane(PICKING, 'scores-plot', 'TS_02')
        self.assertEqual(len(plot['figure']['data']), 1)
        self.assertEqual(plot['figure']['layout']['shapes'], [])
        self.assertEqual(self._pane(PICKING, 'scores-plot', 'TS_03')['kind'], 'empty')

    def test_cutoff_of_the_particles(self):
        # Particles under the cut-off of the job params (the job ran with
        # another one, e.g. set by the launcher of the program): the cut-off
        # they show is the one of the results and where the wizard starts
        self._write(f'{PICKING}/particles.star', PARTICLES.replace('TS_02 0 0 0 0.5', 'TS_02 0 0 0 0.2'))
        table = self._table(PICKING)
        self.assertIn('cut-off: about 13 false positives, from the particles)', table['title'])
        self.assertEqual(table['editActions'][0]['wizard']['params'], {
            'input_coordinates': f'{PICKING}/optimisation_set.star', 'false_positives': '13'})
        plot = self._pane(PICKING, 'scores-plot', 'TS_02')
        line, = plot['figure']['layout']['shapes']
        self.assertLessEqual(line['y0'], 0.2)
        self.assertGreater(line['y0'], 0.19)
        text = plot['figure']['layout']['annotations'][0]['text']
        self.assertRegex(text, r'^Cut-off: score 0\.19\d\d \(about 13 false positives\)$')

    def test_create(self):
        pm = mock.Mock()
        pm.runJob.return_value.id = 'ExtractCoordinates/job003'
        with mock.patch('emhub.blueprints.api_viewers.processing_project_manager',
                        return_value=pm):
            # From the picking job: the values of the wizard, in its queue
            result = create_extract_coordinates(self.root, PICKING, {
                'false_positives': '20', 'min_score': '', 'max_particles': '', 'gpus': '1',
                'particle_diameter': '90', 'apply_mask': 'no',
                'input_coordinates': 'Other/job009/optimisation_set.star'})
            # From an extraction: its params, the queue of the picking job
            create_extract_coordinates(self.root, EXTRACT, {'min_score': 0.3,
                                                            'false_positives': None})
            # No cut-off at all
            with self.assertRaisesRegex(Exception, 'false positives or the score'):
                create_extract_coordinates(self.root, PICKING, {
                    'false_positives': '', 'min_score': ''})
        self.assertEqual(result['jobId'], 'ExtractCoordinates/job003')
        self.assertIn('false positives 20', result['message'])
        self.assertIn('gpu_queue', result['message'])
        queue = {'queue.name': 'gpu_queue', 'queue.param.gpus': '2'}
        calls = [c[0] for c in pm.runJob.call_args_list]
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0], 'emw-extract-coordinates')
        self.assertEqual({k: str(v) for k, v in calls[0][1].items()}, {
            'input_coordinates': f'{PICKING}/optimisation_set.star',
            'false_positives': '20', 'min_score': '', 'max_particles': '', 'gpus': '1',
            'particle_diameter': '90', **queue})
        self.assertEqual({k: str(v) for k, v in calls[1][1].items()}, {
            'input_coordinates': f'{EXTRACT}/optimisation_set.star',
            'particle_diameter': '80', 'gpus': '1',
            'false_positives': '', 'min_score': '0.3', **queue})


if __name__ == '__main__':
    unittest.main()
