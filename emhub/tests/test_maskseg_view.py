""" The Analyze Results view of emw-maskseg (emhub.data.processing.maskseg):
the training of the folds from the nnU-Net logs, also while it runs, the
validation, the training set and the predictions.

    python -m unittest emhub.tests.test_maskseg_view
"""

import json
import os
import tempfile
import unittest

from emhub.data.processing.job_views import (job_view_outputs, build_job_view_table,
                                             build_job_view_pane)
from emhub.data.processing.maskseg import parse_training_log, load_maskseg

MODEL = 'nnUNet_results/Dataset501_TomoMask/nnUNetTrainer_250epochs__nnUNetPlans__3d_fullres'


def _log(epochs, last_done=True):
    """ An nnU-Net training log of the epochs [(train, val, dice)]; the last
    one still running if not last_done. """
    lines = ['2026-12-01 14:56:26.496285: This split has 19 training and 6 validation cases. ']
    for i, (train, val, dice) in enumerate(epochs):
        lines += [f'2026-12-01 14:56:32.307373: Epoch {i} ',
                  f'2026-12-01 14:56:32.307628: Current learning rate: {0.01 - i * 0.0001:.5f} ']
        if i == len(epochs) - 1 and not last_done:
            break
        lines += [f'2026-12-01 14:58:25.946593: train_loss {train} ',
                  f'2026-12-01 14:58:25.946967: val_loss {val} ',
                  f'2026-12-01 14:58:25.947116: Pseudo dice [np.float32({dice})] ',
                  '2026-12-01 14:58:25.947294: Epoch time: 22.5 s ',
                  f'2026-12-01 14:58:25.947442: Yayy! New best EMA pseudo Dice: {dice} ',
                  '2026-12-01 14:58:27.717060:  ']
    return '\n'.join(lines) + '\n'


class TestMaskSegView(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.job = 'EMwrap/job005'
        self.dir = os.path.join(self.root, self.job)
        os.makedirs(self.dir)

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, rel, content):
        path = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(content if isinstance(content, str) else json.dumps(content))

    def _training(self):
        """ Two folds training (3 and 2 epochs done, the next one running)
        and a third one waiting for a GPU. """
        self._write(f'{MODEL}/fold_0/training_log_2026_12_1_14_56_23.txt',
                    _log([(-0.3, -0.5, 0.86), (-0.5, -0.7, 0.92), (-0.6, -0.7, 0.93), (0, 0, 0)],
                         last_done=False))
        self._write(f'{MODEL}/fold_1/training_log_2026_12_1_14_56_23.txt',
                    _log([(-0.2, -0.4, 0.80), (-0.4, -0.6, 0.90)]))
        cases = [{'case': f'tomo_{i:04d}', 'tomo': f'S{i % 3}_Position_{i}', 'session': f'S{i % 3}'}
                 for i in range(6)]
        self._write('cases.json', cases)
        names = [c['case'] for c in cases]
        self._write('nnUNet_preprocessed/Dataset501_TomoMask/splits_final.json',
                    [{'train': [n for n in names if n not in names[k::3]], 'val': names[k::3]}
                     for k in range(3)])
        self._write('drawn.json', [
            {'tomo': 'S0_Position_0', 'mode': 'draw', 'contours': 1, 'borders': 2, 'fraction': 0.3},
            {'tomo': 'S1_Position_1', 'mode': 'accept', 'contours': 0, 'borders': 0, 'fraction': None}])

    def _table(self):
        return build_job_view_table(self.root, f'{self.job}#maskseg')

    def _pane(self, action, key):
        return build_job_view_pane(self.root, f'{self.job}#maskseg', action, {'key': key})

    def test_parse_log(self):
        epochs, best = parse_training_log(
            _log([(-0.3, -0.5, 0.86), (-0.5, -0.7, 0.92), (0, 0, 0)], last_done=False))
        self.assertEqual([e['epoch'] for e in epochs], [0, 1, 2])
        self.assertEqual((epochs[1]['train'], epochs[1]['val'], epochs[1]['dice'], epochs[1]['time']),
                         (-0.5, -0.7, 0.92, 22.5))
        self.assertAlmostEqual(epochs[1]['lr'], 0.0099)
        self.assertNotIn('train', epochs[2])  # Still running
        self.assertEqual(best, 0.92)

    def test_running(self):
        # No view before the training starts; then also while it runs
        self.assertEqual(job_view_outputs(self.job, 'emw-maskseg', self.dir, 'Running'), [])
        self._training()
        out, = job_view_outputs(self.job, 'emw-maskseg', self.dir, 'Running')
        self.assertEqual((out['outputName'], out['value']),
                         ('Analyze Results', f'{self.job}#maskseg'))
        self.assertEqual(job_view_outputs(self.job, 'emw-mask-draw', self.dir, 'Running'), [])
        t = self._table()
        self.assertIn('6 training tomograms of 3 sessions, 3 folds, 250 epochs', t['title'])
        self.assertEqual([r['id'] for r in t['rows']],
                         ['overall', 'training-set', 'fold0', 'fold1', 'fold2'])
        self.assertEqual(t['initialAction'], {'rowId': 'overall', 'actionId': 'overall'})
        cells = {r['id']: r['cells'] for r in t['rows']}
        self.assertEqual((cells['fold0']['name'], cells['fold0']['epochs'], cells['fold0']['dice'],
                          cells['fold0']['tomograms']), ('Fold 0 (training)', '3 / 250', 0.93, '4 / 2'))
        self.assertEqual((cells['fold2']['name'], cells['fold2']['epochs']), ('Fold 2 (waiting)', '0 / 250'))
        # Overall: the three curves of the two folds (named as nnU-Net
        # numbers them, from 0), the validation later
        p = self._pane('overall', 'overall')
        self.assertEqual((p['kind'], p['layout']), ('grid', '2x2'))
        loss = p['cells']['topLeft']['figure']
        self.assertEqual([(tr['name'], tr['y']) for tr in loss['data']],
                         [('Fold 0', [-0.3, -0.5, -0.6]), ('Fold 1', [-0.2, -0.4])])
        self.assertEqual(loss['layout']['xaxis']['range'], [0, 250])
        self.assertEqual(p['cells']['bottomLeft']['figure']['layout']['yaxis']['range'], [0, 1])
        self.assertEqual(p['cells']['bottomRight']['kind'], 'empty')
        # A fold: losses and Dice; the waiting one says so
        p = self._pane('fold', 'fold0')
        self.assertEqual((p['layout'], sorted(p['cells'])), ('cols', ['left', 'right']))
        self.assertEqual([tr['name'] for tr in p['cells']['left']['figure']['data']],
                         ['Training', 'Validation'])
        self.assertEqual(self._pane('fold', 'fold2')['kind'], 'empty')
        # The training set: sessions by the fold that validates them, and
        # the drawn masks (the accepted one is not measured)
        p = self._pane('training-set', 'training-set')
        sessions = p['cells']['left']['figure']['data']
        self.assertEqual(len(sessions), 3)
        self.assertEqual(sum(sum(tr['y']) for tr in sessions), 6)
        self.assertIn('1 drawn; 1 accepted', p['cells']['right']['title'])
        json.dumps(p)

    def test_finished(self):
        self._training()
        self._write('report.json', {
            'summary': {'dice_mean': 0.85, 'working_angpix': 40.0},
            'validation': [{'case': 'tomo_0000', 'tomo': 'S0_Position_0', 'fold': 0, 'dice': 0.95,
                            'boundary_A': 80.0},
                           {'case': 'tomo_0001', 'tomo': 'S1_Position_1', 'fold': 1, 'dice': 0.75,
                            'boundary_A': 300.0}]})
        self._write('confidence.json', [
            {'tomo': 'A', 'fraction': 0.3, 'uncertain_ratio': 0.2, 'disagreement': 0.3, 'flag': False},
            {'tomo': 'B', 'fraction': 0.05, 'uncertain_ratio': 1.5, 'disagreement': 2.0, 'flag': True}])
        t = self._table()
        self.assertEqual([r['id'] for r in t['rows']][:3], ['overall', 'training-set', 'predictions'])
        cells = {r['id']: r['cells'] for r in t['rows']}
        self.assertEqual((cells['overall']['valDice'], cells['fold0']['valDice']), (0.85, 0.95))
        self.assertEqual(cells['predictions']['tomograms'], '2 predicted, 1 to check')
        # The validation Dice per tomogram, the lowest first, by fold
        val = self._pane('overall', 'overall')['cells']['bottomRight']
        self.assertIn('mean 0.850, 1 of 2', val['title'])
        self.assertEqual(val['figure']['layout']['xaxis']['categoryarray'],
                         ['S1_Position_1', 'S0_Position_0'])
        self.assertEqual(self._pane('fold', 'fold0')['layout'], 'span-bottom')
        p = self._pane('predictions', 'predictions')
        ok, check = p['cells']['left']['figure']['data']
        self.assertEqual((ok['text'], check['text'], check['y']), (['A'], ['B'], [2.0]))
        json.dumps(p)

    def test_infer_only(self):
        # A job that only predicted: the predictions row alone
        self._write('confidence.json', [
            {'tomo': 'A', 'fraction': 0.3, 'uncertain_ratio': 0.1, 'disagreement': None, 'flag': False}])
        self.assertEqual(len(job_view_outputs(self.job, 'emw-maskseg', self.dir)), 1)
        t = self._table()
        self.assertEqual([r['id'] for r in t['rows']], ['predictions'])
        p = self._pane('predictions', 'predictions')
        self.assertIn('Mask', p['cells']['left']['figure']['layout']['yaxis']['title']['text'])
        self.assertIsNone(load_maskseg(self.dir).model_dir)


if __name__ == '__main__':
    unittest.main()
