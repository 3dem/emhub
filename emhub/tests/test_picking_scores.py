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

""" The table of the coordinates (TomoCoordinates) of the template matching
jobs (emw-pytom, emw-pytme), of emw-extract-coordinates and of their subsets
(emhub.data.processing.picking_scores): the scores of the particles of each
tomogram, the tomogram and its score map (a cell opened on demand), the
plot of the scores with the cut-off, and the two ways of Create subset (the
tomograms left checked, or emw-extract-coordinates with another cut-off).

    python -m unittest emhub.tests.test_picking_scores
"""

import json
import os
import tempfile
import unittest
from unittest import mock

import mrcfile
import numpy as np

from emtools.metadata import RelionStar

from emhub.blueprints.api_viewers import (
    build_tomocoordinates_table, build_tomogram_volume_slider_pane_content,
    pane_coordinates)
from emhub.data.processing.job_views import job_view_outputs
from emhub.data.processing.picking_scores import (
    SCORE_MAP_COLORS, picking_scores_of, with_score_map, build_picking_scores_pane,
    create_extract_coordinates, score_map_range)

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
SUBSET = 'Subset/job004'


class TestPickingScores(unittest.TestCase):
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

    def _job(self, job, jobtype, params, tomograms=TOMOGRAMS_STAR, particles=PARTICLES):
        os.makedirs(self._p(os.path.join(job, 'Coordinates')))
        RelionStar.write_jobstar(jobtype, params, self._p(f'{job}/job.star'))
        self._write(f'{job}/tomograms.star', tomograms)
        self._write(f'{job}/particles.star', particles)
        self._write(f'{job}/optimisation_set.star', OPTIMISATION_SET % {'job': job})

    def _subset(self):
        """ A subset of the extraction: TS_01 with 2 of its 3 particles. """
        self._job(SUBSET, 'emw-subset-particles',
                  {'input_set': f'{EXTRACT}/optimisation_set.star'},
                  tomograms='\n'.join(line for line in TOMOGRAMS_STAR.splitlines()
                                      if not line.startswith(('TS_02', 'TS_03'))) + '\n',
                  particles='\n'.join(line for line in PARTICLES.splitlines()
                                      if not line.startswith(('TS_02', 'TS_01 0 20'))) + '\n')

    @staticmethod
    def _set(job):
        return f'{job}/optimisation_set.star'

    def _table(self, job):
        return build_tomocoordinates_table(self._set(job), root=self.root)

    def _pane(self, job, action, tomo):
        """ As api.resolve_table_view_pane builds the panes of a row. """
        ps = picking_scores_of(self.root, self._set(job))
        if action != 'tomo-view':
            return build_picking_scores_pane(self.root, ps, action, tomo)
        tomogram = ps.tomogram(tomo)
        pane = build_tomogram_volume_slider_pane_content(
            self.root, tomogram['tomogram'], title=f'Tomogram — {tomo}',
            coordinates=pane_coordinates(self.root, self._set(job), tomo),
            mask=tomogram['mask'])
        return with_score_map(self.root, ps, tomo, pane)

    def test_no_job_view(self):
        # No 'Analyze Results' of these jobs: all is in their coordinates table
        for jobtype in ('emw-pytom', 'emw-pytme', 'emw-extract-coordinates'):
            self.assertEqual(job_view_outputs(PICKING, jobtype, self._p(PICKING), 'Succeeded'), [])

    def test_table(self):
        table = self._table(PICKING)
        self.assertEqual(table['title'], 'Tomo coordinates (3 items) — 4 particles; PyTom; '
                                         'cut-off: 1 false positives')
        # The scores after the number of coordinates; the STAR file of the
        # tilt series is an icon; the icons of the views in one column
        columns = {c['id']: c for c in table['columns']}
        self.assertEqual(list(columns), ['tomoName', 'starFile', 'nCoords', 'maxScore',
                                         'medianScore', 'minScore', 'tsTomo'])
        self.assertEqual(columns['tsTomo']['label'], 'View')
        self.assertNotIn('actions', columns['starFile'])
        rows = {r['id']: r for r in table['rows']}
        self.assertEqual(list(rows), ['TS_01', 'TS_02', 'TS_03'])
        cells = rows['TS_01']['cells']
        self.assertEqual((cells['nCoords'], cells['maxScore'], cells['medianScore'],
                          cells['minScore']), (3, 0.62, 0.41, 0.35))
        self.assertEqual((cells['starFile'], cells['starFilePath']), ('', 'ts/TS_01.star'))
        self.assertEqual(rows['TS_01']['cellContexts']['starFile']['actions'], [
            {'id': 'metadata', 'label': 'Metadata (STAR file)', 'icon': 'metadata'}])
        cells = rows['TS_03']['cells']
        self.assertEqual((cells['nCoords'], cells['maxScore'], cells['minScore']), (0, '', ''))
        # Three icons: tilt series, tomogram and (with particles) the scores
        actions = lambda name: [(a['id'], a.get('icon'))
                                for a in rows[name]['cellContexts']['tsTomo']['actions']]
        self.assertEqual(actions('TS_01'), [('ts-view', 'tilt-series'), ('tomo-view', 'tomogram'),
                                            ('scores-plot', 'scores')])
        self.assertEqual(actions('TS_03'), [('ts-view', 'tilt-series'), ('tomo-view', 'tomogram')])
        self.assertNotIn('links', table)
        # Create subset, after the actions of the masks: the tomograms left
        # checked, or the wizard of emw-extract-coordinates for them, with
        # the cut-off of the job
        self.assertEqual([a['id'] for a in table['editActions']],
                         ['apply-mask-menu', 'create-subset-menu'])
        menu = table['editActions'][-1]
        self.assertEqual(menu['label'], 'Create subset')
        subset, extract = menu['options']
        self.assertEqual((subset['id'], subset['requiresChanges']), ('create-subset', True))
        self.assertNotIn('wizard', subset)
        self.assertEqual((extract['id'], extract['disabled']), ('extract-coordinates', False))
        self.assertEqual(extract['wizard'], {
            'jobType': 'emw-extract-coordinates', 'wizardId': 'score_cutoff',
            'params': {'input_coordinates': self._set(PICKING), 'false_positives': '1'},
            'selectionParam': 'tomo_names'})

    def test_table_extract(self):
        # An extraction: the score maps of its picking job, its own cut-off
        # and the params a new extraction keeps
        table = self._table(EXTRACT)
        self.assertIn(f'PyTom, score maps of {PICKING}; cut-off: 50 false positives',
                      table['title'])
        self.assertEqual(table['editActions'][-1]['options'][1]['wizard']['params'], {
            'input_coordinates': self._set(EXTRACT),
            'particle_diameter': '80', 'gpus': '1', 'false_positives': '50'})

    def test_table_subset(self):
        # A subset of the extraction: still coordinates of those score maps,
        # with the cut-off and the params of the extraction
        self._subset()
        table = self._table(SUBSET)
        self.assertIn(f'— 2 particles; PyTom, score maps of {PICKING}; '
                      'cut-off: 50 false positives', table['title'])
        row, = table['rows']
        self.assertEqual((row['id'], row['cells']['nCoords'], row['cells']['minScore']),
                         ('TS_01', 2, 0.41))
        self.assertEqual(table['editActions'][-1]['options'][1]['wizard']['params'], {
            'input_coordinates': self._set(SUBSET),
            'particle_diameter': '80', 'gpus': '1', 'false_positives': '50'})
        # Its plot: without the peaks under the particles (some were left out)
        ps = picking_scores_of(self.root, self._set(SUBSET))
        self.assertTrue(ps.is_subset)
        self.assertFalse(ps.has_all('TS_01'))
        plot = self._pane(SUBSET, 'scores-plot', 'TS_01')
        self.assertEqual(len(plot['figure']['data']), 1)

    def test_table_no_maps(self):
        for name in ('TS_01', 'TS_02'):
            os.remove(self._p(f'{PICKING}/Coordinates/{name}_scores.mrc'))
        subset, extract = self._table(PICKING)['editActions'][-1]['options']
        self.assertNotIn('disabled', subset)
        self.assertTrue(extract['disabled'])
        self.assertIn('not found', extract['title'])

    def test_other_coordinates(self):
        # The coordinates of any other job: the table as it was
        self._job('Other/job009', 'emw-manual-pick', {})
        self.assertIsNone(picking_scores_of(self.root, self._set('Other/job009')))
        table = self._table('Other/job009')
        self.assertEqual([c['id'] for c in table['columns']],
                         ['tomoName', 'starFile', 'nCoords', 'tsTomo'])
        self.assertEqual([a['id'] for a in table['editActions']], ['apply-mask-menu'])
        self.assertEqual(table['rows'][0]['cells']['starFile'], 'TS_01.star')
        # Not outside a job or a project
        self.assertIsNone(picking_scores_of(self.root, '../x/optimisation_set.star'))
        self.assertIsNone(picking_scores_of(None, self._set(PICKING)))

    def test_pane(self):
        for job in (PICKING, EXTRACT):
            # The tomogram alone at first, with its particles and mask; the
            # score map is a cell the user opens (built then, by a request
            # of another pane of the table)
            pane = self._pane(job, 'tomo-view', 'TS_01')
            self.assertEqual((pane['kind'], pane['layout'], pane['linked'], pane['title']),
                             ('grid', 'cols', True, 'Tomogram — TS_01'), job)
            self.assertEqual(list(pane['cells']), ['left'])
            left = pane['cells']['left']
            self.assertEqual((left['kind'], left['title']), ('imageSlider', 'Tomogram'))
            self.assertEqual(len(left['coordinates']['x']), 3)
            self.assertIn('mask', left['viewerConfig'])
            self.assertNotIn('colorScale', left)
            self.assertNotIn('value', left)
            cell = pane['optional']['right']
            self.assertEqual((cell['label'], cell['title']), ('Open score map', 'PyTom score map'))
            request = cell['source']['payload']
            self.assertTrue(cell['source']['path'].endswith('/resolve_table_view_pane'))
            self.assertEqual(
                (request['root'], request['pointerClass'], request['outputPath'],
                 request['actionId'], request['row']),
                (self.root, 'TomoCoordinates', self._set(job), 'score-map',
                 {'cells': {'tomoName': 'TS_01'}}))

            # The score map, as that request builds it: only its slices
            # (the select tool always on, no particles), on the grid of
            # the tomogram
            right = self._pane(job, request['actionId'], 'TS_01')
            self.assertEqual((right['kind'], right['title']), ('imageSlider', 'PyTom score map'))
            self.assertEqual(right['dimensions'], left['dimensions'])
            self.assertNotIn('coordinates', right)
            config = right['viewerConfig']
            self.assertEqual(config['tabs'], {'view3d': False, 'volume3d': False})
            self.assertEqual(config['tools']['select'], 'always')
            self.assertFalse(config['tools']['ruler'] or config['tools']['particles']
                             or config['tools']['help'])
            # One scale for all its slices (from the median of the map to
            # its highest particle), in colors with their legend, and the
            # score under the cross of the viewer
            levels = {tuple(v) for a in 'xyz' for v in right['axes'][a]['levels'].values()}
            self.assertEqual(len(levels), 1)
            low, high = levels.pop()
            self.assertAlmostEqual(high, 0.62, places=4)
            self.assertTrue(0 < low < 0.1)
            self.assertEqual(right['colorScale'], {
                'colors': SCORE_MAP_COLORS, 'low': low, 'high': high, 'label': 'Score'})
            self.assertNotIn('note', right)
            # ... also in the crops of its sections (zoomed, the zoom view)
            self.assertTrue(right['crop']['payload']['fixedLevels'])
            self.assertNotIn('fixedLevels', left['crop']['payload'])
            self.assertEqual((right['value']['label'], right['value']['payload']['path']),
                             ('Score', f'{PICKING}/Coordinates/TS_01_scores.mrc'))
        # No score map: the tomogram, without the cell to open
        pane = self._pane(PICKING, 'tomo-view', 'TS_03')
        self.assertEqual((pane['kind'], pane['title']), ('imageSlider', 'Tomogram — TS_03'))
        self.assertEqual(self._pane(PICKING, 'score-map', 'TS_03')['kind'], 'empty')
        with self.assertRaises(Exception):
            self._pane(PICKING, 'score-map', 'TS_09')

    def test_voxel_value(self):
        from emhub.data.volume_crop import volume_value
        path = self._p(f'{PICKING}/Coordinates/TS_01_scores.mrc')
        with mrcfile.open(path) as mrc:
            self.assertAlmostEqual(volume_value(path, 7, 3, 2), float(mrc.data[2, 3, 7]), places=6)
            self.assertAlmostEqual(volume_value(path, '7', 3.2, 2), float(mrc.data[2, 3, 7]), places=6)
        self.assertIsNone(volume_value(path, 20, 3, 2))
        self.assertIsNone(volume_value(path, 0, 0, -1))

    def test_scores_plot(self):
        from emwrap.base.score_maps import cached_candidates

        ps = picking_scores_of(self.root, self._set(PICKING))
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
        self.assertTrue(table['title'].endswith(
            'cut-off: about 13 false positives, from the particles'), table['title'])
        self.assertEqual(table['editActions'][-1]['options'][1]['wizard']['params'], {
            'input_coordinates': self._set(PICKING), 'false_positives': '13'})
        plot = self._pane(PICKING, 'scores-plot', 'TS_02')
        line, = plot['figure']['layout']['shapes']
        self.assertLessEqual(line['y0'], 0.2)
        self.assertGreater(line['y0'], 0.19)
        text = plot['figure']['layout']['annotations'][0]['text']
        self.assertRegex(text, r'^Cut-off: score 0\.19\d\d \(about 13 false positives\)$')

    def _manager(self):
        pm = mock.Mock()
        pm.runJob.side_effect = lambda jobtype, params: mock.Mock(
            id='Subset/job005' if jobtype == 'emw-subset-particles'
            else 'ExtractCoordinates/job003')
        pm.saveJob.return_value.id = 'ExtractCoordinates/job006'
        return mock.patch('emhub.blueprints.api_viewers.processing_project_manager',
                          return_value=pm), pm

    def test_create(self):
        patch, pm = self._manager()
        with patch:
            # From the picking job: the values of the wizard, in its queue
            result = create_extract_coordinates(self.root, self._set(PICKING), {
                'false_positives': '20', 'min_score': '', 'max_particles': '', 'gpus': '1',
                'particle_diameter': '90', 'apply_mask': 'no',
                'input_coordinates': 'Other/job009/optimisation_set.star',
                # All its tomograms: no subset
                'tomo_names': 'TS_03 TS_01 TS_02'})
            # From an extraction: its params, the queue of the picking job
            create_extract_coordinates(self.root, self._set(EXTRACT), {
                'min_score': 0.3, 'false_positives': None})
            # No cut-off at all
            with self.assertRaisesRegex(Exception, 'false positives or the score'):
                create_extract_coordinates(self.root, self._set(PICKING), {
                    'false_positives': '', 'min_score': ''})
            with self.assertRaisesRegex(Exception, 'not a set of coordinates'):
                create_extract_coordinates(self.root, 'Other/optimisation_set.star', {})
        self.assertEqual(result['jobId'], 'ExtractCoordinates/job003')
        self.assertNotIn('subsetJobId', result)
        self.assertIn('false positives 20', result['message'])
        self.assertIn('gpu_queue', result['message'])
        queue = {'queue.name': 'gpu_queue', 'queue.param.gpus': '2'}
        calls = [c[0] for c in pm.runJob.call_args_list]
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0], 'emw-extract-coordinates')
        self.assertEqual({k: str(v) for k, v in calls[0][1].items()}, {
            'input_coordinates': self._set(PICKING),
            'false_positives': '20', 'min_score': '', 'max_particles': '', 'gpus': '1',
            'particle_diameter': '90', **queue})
        self.assertEqual({k: str(v) for k, v in calls[1][1].items()}, {
            'input_coordinates': self._set(EXTRACT),
            'particle_diameter': '80', 'gpus': '1',
            'false_positives': '', 'min_score': '0.3', **queue})
        pm.saveJob.assert_not_called()
        pm.scheduleJob.assert_not_called()

    def test_create_selected(self):
        # Only some tomograms (those left checked): first their subset,
        # then the extraction of it, scheduled after it
        patch, pm = self._manager()
        with patch:
            result = create_extract_coordinates(self.root, self._set(PICKING), {
                'false_positives': '20', 'tomo_names': 'TS_03 TS_01'})
            with self.assertRaisesRegex(Exception, 'None of the tomograms'):
                create_extract_coordinates(self.root, self._set(PICKING), {
                    'false_positives': '20', 'tomo_names': 'TS_09'})
        (jobtype, params), = [c[0] for c in pm.runJob.call_args_list]
        self.assertEqual(jobtype, 'emw-subset-particles')
        self.assertEqual((params['input_set'], params['subset_tomo_names']),
                         (self._set(PICKING), 'TS_01 TS_03'))
        (jobtype, params), = [c[0] for c in pm.saveJob.call_args_list]
        self.assertEqual(jobtype, 'emw-extract-coordinates')
        self.assertEqual({k: str(v) for k, v in params.items()}, {
            'input_coordinates': 'Subset/job005/optimisation_set.star',
            'false_positives': '20', 'queue.name': 'gpu_queue', 'queue.param.gpus': '2'})
        pm.scheduleJob.assert_called_once_with('ExtractCoordinates/job006', interval_minutes=1)
        self.assertEqual((result['jobId'], result['subsetJobId']),
                         ('ExtractCoordinates/job006', 'Subset/job005'))
        self.assertIn('Subset/job005 (a subset with 2 of 3 tomograms)', result['message'])
        self.assertIn('scheduled ExtractCoordinates/job006', result['message'])

    def test_create_selected_without_the_extraction(self):
        # The subset is launched and then the extraction fails: the error
        # says that the subset is there
        values = {'false_positives': '20', 'tomo_names': 'TS_03 TS_01'}
        patch, pm = self._manager()
        pm.saveJob.side_effect = OSError('no space left')
        with patch, self.assertRaisesRegex(
                Exception, r'Launched Subset/job005 \(a subset with 2 of 3 tomograms\), '
                           r'but the extraction of its coordinates was not created: '
                           r'no space left'):
            create_extract_coordinates(self.root, self._set(PICKING), values)
        pm.scheduleJob.assert_not_called()

        patch, pm = self._manager()
        pm.scheduleJob.side_effect = RuntimeError('no scheduler')
        with patch, self.assertRaisesRegex(
                Exception, r'Launched Subset/job005 .* \(ExtractCoordinates/job006\) was '
                           r'saved but not scheduled: no scheduler\. Run '
                           r'ExtractCoordinates/job006 when the subset finishes'):
            create_extract_coordinates(self.root, self._set(PICKING), values)

    def test_score_map_range(self):
        # The ends of the color scale are never the same value, also after
        # their rounding (the slices divide by their difference)
        self._mrc('range.mrc', np.full((16, 16, 16), 0.25, np.float32))
        path = self._p('range.mrc')
        self.assertEqual(score_map_range(path), [0.25, 0.251])
        self.assertEqual(score_map_range(path, top=0.25002), [0.25, 0.251])
        self.assertEqual(score_map_range(path, top=0.1), [0.25, 0.251])
        self.assertEqual(score_map_range(path, top=0.61237), [0.25, 0.6124])


if __name__ == '__main__':
    unittest.main()
