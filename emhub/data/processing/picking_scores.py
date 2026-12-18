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

""" Results of the template matching jobs (emw-pytom, emw-pytme) and of the
coordinates extracted again from their score maps (emw-extract-coordinates):
the 'Analyze Results' view of those jobs (job_views.PickingScoresView).

A row per tomogram with its particles and their scores; its pane shows the
tomogram with the particles and, when the user opens it, the score map of
the matching (the correlation of the template at each voxel) beside it, at
the same place; and the scores of the particles as a plot with the cut-off. The 'Extract coordinates' action of the table opens
the wizard of emw-extract-coordinates (how many particles a cut-off gives)
and launches that job with the values chosen there.

The score maps are read with emwrap.base.score_maps: the program (PyTom or
pyTME) is the one of the matching job, also for an emw-extract-coordinates
job (the job its coordinates come from).
"""

import os

from emtools.utils import FolderManager

from emwrap.base.job_star import read_job_params
from emwrap.base.score_maps import (
    PickingJob, ScoreMapError, EXTRACT_JOBTYPE, PYTOM, job_tomograms,
    job_particle_scores, candidates, score_map_mrc, used_cutoff)


TOMO_ACTION = {'id': 'tomo-view', 'label': 'Tomogram', 'icon': 'tomogram'}
SCORES_ACTION = {'id': 'scores-plot', 'label': 'Scores', 'icon': 'plot'}
# The score map of the tomogram: a cell of the tomogram pane, loaded when
# the user opens it (not an action of the table)
SCORE_MAP_ACTION = 'score-map'
# The 'Selected' column: the same id as in the coordinates table of the job
# (the host's subset column), so the tomograms unchecked here stay unchecked
# there when its link is followed (emflow keeps the edits of the cells both
# tables have), and a subset can be created from it
INCLUDE_COL = 'include'
COORDINATES_CLASS = 'TomoCoordinates'
# Edit action of the table: the wizard of emw-extract-coordinates, then the job
EXTRACT_ACTION = 'extract-coordinates'
EXTRACT_WIZARD = 'score_cutoff'

# The score map next to its tomogram: only its slices at the place of the
# tomogram viewer (the select tool always on, with no button), and their
# display options
SCORE_MAP_VIEWER_CONFIG = {
    'tabs': {'view3d': False, 'volume3d': False},
    'tools': {'select': 'always', 'ruler': False, 'particles': False,
              'invert': False, 'denoise': False, 'help': False},
}

# Params of an emw-extract-coordinates job that a new one made from its
# results keeps (how the peaks are found and how it runs): the cut-off is
# the one chosen in the wizard
_KEPT_PARAMS = ('particle_diameter', 'pytom.tophat_filter',
                'pytom.tophat_connectivity', 'pytme.min_distance',
                'pytme.boundary_distance', 'pytme.mask_edges',
                'pytme.peak_caller', 'max_particles', 'cpus', 'gpus', 'launcher')
# Values of the wizard (its adaptor) written to the new job
_WIZARD_PARAMS = ('false_positives', 'min_score', 'max_particles',
                  'particle_diameter', 'gpus')

# Scores of the particles of a job: (particles.star, mtime) -> {tomo: scores}
_SCORES = {}
_SCORES_LIMIT = 8
# The cut-off the particles of a PyTom job show (used_cutoff), by the same key
_USED = {}
_USED_LIMIT = 64


class PickingScores:
    """ A job with coordinates from score maps: a template matching job or
    an emw-extract-coordinates one (then 'matching' is the job with the
    score maps). root: the project folder, job_dir: full path of the job. """

    def __init__(self, root, job_dir):
        self.root = root
        self.job_id = os.path.relpath(job_dir, root)
        self.project = FolderManager(root)
        self.params = dict(read_job_params(job_dir))
        self.coordinates = os.path.join(self.job_id, 'optimisation_set.star')
        try:
            self.matching = PickingJob(
                self.project, PickingJob.matchingJobDir(self.project, self.job_id))
            self.tomograms = job_tomograms(self.project, self.job_id)
        except ScoreMapError as e:
            raise Exception(str(e))
        self.is_extract = self.matching.jobDir != self.job_id
        self._used = ()

    @property
    def label(self):
        return self.matching.label

    def scores(self):
        """ {tomo name: scores of its particles, from the highest}. """
        star = self.project.join(self.job_id, 'particles.star')
        try:
            key = (star, os.stat(star).st_mtime_ns)
        except OSError:
            return {}
        if key not in _SCORES:
            while len(_SCORES) >= _SCORES_LIMIT:
                _SCORES.pop(next(iter(_SCORES)))
            _SCORES[key] = job_particle_scores(self.project, self.job_id)
        return _SCORES[key]

    def tomogram(self, name):
        for t in self.tomograms:
            if t['name'] == name:
                return t
        raise Exception(f'Tomogram {name!r} is not in {self.job_id}')

    def used_cutoff(self):
        """ The cut-off the particles of the job show when they go under
        the one of its params (emwrap's used_cutoff: {'false_positives'} or
        {'min_score'}), e.g. a cut-off set by the launcher of the program.
        None: the one of the params. """
        if self._used == ():
            recorded = self.matching.settingsOf(self.job_id)
            star = self.project.join(self.job_id, 'particles.star')
            try:
                # PyTom wrote the noise of each tomogram: the answer stays.
                # For pyTME it comes from the peaks found so far
                key = (star, os.stat(star).st_mtime_ns) if self.matching.program == PYTOM else None
            except OSError:
                key = None
            if key in _USED:
                self._used = _USED[key]
            else:
                try:
                    self._used = used_cutoff(self.matching, self.scores(), recorded)
                except Exception:
                    self._used = None
                if key is not None:
                    while len(_USED) >= _USED_LIMIT:
                        _USED.pop(next(iter(_USED)))
                    _USED[key] = self._used
        return self._used

    def settings(self):
        """ The extraction settings of the job (ExtractSettings): those of
        the matching job or, for an emw-extract-coordinates job, its own
        over them (as its pipeline), with the cut-off the particles show
        when it is not the one of the params (used_cutoff). """
        settings = self.matching.settingsOf(self.job_id)
        if used := self.used_cutoff():
            settings.false_positives = used.get('false_positives')
            settings.min_score = used.get('min_score')
        return settings

    def cutoff_text(self, source=False):
        """ The cut-off of the job: as it was asked or, when its particles
        show another one, that one ('about ...'; source: saying where it
        comes from). """
        text = self.settings().cutoffText()
        if not self.used_cutoff():
            return text
        return f'about {text}' + (', from the particles' if source else '')

    def wizard_params(self):
        """ Params of the form of a new emw-extract-coordinates job from
        these coordinates, for its wizard: those kept of this job (if it is
        one of them); the cut-off is the one of this job at first (the one
        its particles show, see settings). """
        params = {'input_coordinates': self.coordinates}
        if self.is_extract:
            for k in _KEPT_PARAMS:
                if str(self.params.get(k, '')).strip():
                    params[k] = str(self.params[k])
        s = self.settings()
        for k in ('false_positives', 'min_score'):
            if getattr(s, k) is not None:
                params[k] = f'{getattr(s, k):g}'
        return params


def score_map_range(path, top=None):
    """ [low, high] scores shown as black and white in the slices of a score
    map, the same in all of them: from the median of the map (its noise) to
    its highest particle (top) or, without particles, its highest value. A
    sample of the map is read (1 voxel of 8 in each direction). """
    import mrcfile
    import numpy as np

    with mrcfile.mmap(path, mode='r', permissive=True) as mrc:
        sample = np.asarray(mrc.data[::8, ::8, ::8], dtype=np.float32)
    sample = sample[np.isfinite(sample)]
    low = float(np.median(sample)) if sample.size else 0.0
    high = float(top) if top is not None else (float(sample.max()) if sample.size else 1.0)
    if not high > low:
        high = low + 1e-3
    return [round(low, 4), round(high, 4)]


def has_picking_scores(job_dir):
    return os.path.exists(os.path.join(job_dir, 'tomograms.star'))


def load_picking_scores(root, job_dir):
    return PickingScores(root, job_dir)


def _fmt(value):
    return '' if value is None else round(float(value), 4)


def build_picking_scores_table(ps, label):
    """ TableViewerData: a row per tomogram of the job. """
    scores = ps.scores()
    rows, total, with_map = [], 0, 0
    for t in ps.tomograms:
        name = t['name']
        values = scores.get(name)
        n = len(values) if values is not None else t['picks']
        has_map = ps.matching.hasScores(name)
        total += n
        with_map += 1 if has_map else 0
        cells = {
            INCLUDE_COL: True,
            'tomoName': name,
            'particles': n,
            'maxScore': _fmt(values[0]) if n and values is not None else '',
            'minScore': _fmt(values[-1]) if n and values is not None else '',
            'medianScore': _fmt(values[len(values) // 2]) if n and values is not None else '',
            'scoreMap': 'yes' if has_map else 'missing',
        }
        actions = [dict(TOMO_ACTION)] + ([dict(SCORES_ACTION)] if n else [])
        rows.append({
            'id': name, 'cells': cells, 'actions': [],
            'defaultAction': dict(TOMO_ACTION),
            'cellContexts': {'view': {'actions': actions},
                             INCLUDE_COL: {'edit': {'type': 'boolean', 'field': INCLUDE_COL}}},
        })

    source = f', score maps of {ps.matching.jobDir}' if ps.is_extract else ''
    table = {
        'title': (f'{label} — {ps.job_id} ({ps.label}{source}; {len(rows)} tomograms, '
                  f'{total} particles; cut-off: {ps.cutoff_text(source=True)})'),
        'columns': [
            {'id': INCLUDE_COL, 'label': 'Selected', 'align': 'center', 'width': 70},
            {'id': 'tomoName', 'label': 'Tomo name', 'align': 'left', 'sortable': True},
            {'id': 'particles', 'label': 'Particles', 'align': 'right', 'sortable': True},
            {'id': 'maxScore', 'label': 'Highest score', 'align': 'right', 'sortable': True},
            {'id': 'medianScore', 'label': 'Median score', 'align': 'right', 'sortable': True},
            {'id': 'minScore', 'label': 'Lowest score', 'align': 'right', 'sortable': True},
            {'id': 'scoreMap', 'label': 'Score map', 'align': 'left', 'sortable': True},
            {'id': 'view', 'label': 'View'},
        ],
        'rows': rows,
        # Back to the coordinates of the job (a row per tomogram, as here):
        # the tomograms unchecked here are unchecked there, where a subset
        # of the others can be created
        'links': [{
            'id': 'coordinates-table', 'label': 'Tomograms table', 'icon': 'table',
            'title': ('The coordinates of the job, a row per tomogram. The tomograms '
                      'unchecked here (Selected) stay unchecked there: Create subset '
                      'makes a set without them.'),
            'target': {'pointerClass': COORDINATES_CLASS, 'path': ps.coordinates,
                       'label': 'Coordinates'},
        }],
        # Other coordinates from the same score maps: the wizard shows what
        # a cut-off gives and the host launches the job with its values
        'editActions': [{
            'id': EXTRACT_ACTION,
            'label': 'Extract coordinates',
            'title': ('Extract coordinates again from the score maps with another '
                      'cut-off (a new emw-extract-coordinates job): the wizard shows '
                      'how many particles each cut-off gives.'
                      if with_map else
                      f'The score maps of {ps.matching.jobDir} were not found.'),
            'disabled': not with_map,
            'wizard': {'jobType': EXTRACT_JOBTYPE, 'wizardId': EXTRACT_WIZARD,
                       'params': ps.wizard_params()},
        }],
    }
    if rows:
        table['initialAction'] = {'rowId': rows[0]['id'], 'actionId': TOMO_ACTION['id']}
    return table


def _tomogram_cutoff(ps, name):
    """ (the peaks of the score map of the tomogram for the settings of the
    job, the score of its cut-off in this tomogram): the peaks are found
    now if they were not yet (as the wizard does; they are kept). None for
    what is not known (e.g. without the score map). """
    settings = ps.settings()
    try:
        cands = candidates(ps.matching, name, settings)
        return cands, float(cands.cutoff(settings))
    except Exception:
        # A score given is the cut-off also without the score map
        return None, settings.min_score


def _scores_plot(ps, name):
    """ The scores of the particles of a tomogram, from the highest, with
    the cut-off of the job in this tomogram (a line) and the peaks of the
    score map under the particles: what a lower cut-off would add. """
    values = ps.scores().get(name)
    if values is None or not len(values):
        return {'kind': 'empty', 'title': f'Scores — {name}',
                'message': 'No particles in this tomogram.'}
    n = len(values)
    cands, cutoff = _tomogram_cutoff(ps, name)
    traces = [{
        'type': 'scatter', 'mode': 'lines', 'name': 'Particles',
        'x': list(range(1, n + 1)), 'y': [round(float(v), 5) for v in values],
        'line': {'width': 2, 'color': '#2a9d8f'},
        'hovertemplate': 'Particle %{x}<br>Score %{y:.4f}<extra></extra>',
    }]
    shapes, annotations = [], []
    if cands is not None and len(cands) > n:
        # As many peaks again as the particles (at least 50), so the
        # particles keep most of the plot
        last = min(len(cands), n + max(n, 50))
        traces.append({
            'type': 'scatter', 'mode': 'lines',
            'name': 'Peaks not extracted (lower scores)',
            'x': list(range(n + 1, last + 1)),
            'y': [round(float(v), 5) for v in cands.scores[n:last]],
            'line': {'width': 1.5, 'color': '#9aa5b1', 'dash': 'dot'},
            # How many particles a cut-off at this score would give
            'hovertemplate': ('Peak %{x}, not extracted<br>Score %{y:.4f}<br>'
                              'A cut-off at this score: %{x} particles<extra></extra>'),
        })
    if cutoff is not None:
        lowest = float(values[-1])
        if lowest < cutoff - 1e-6:
            # Particles under the cut-off of the job params: they were
            # extracted with another one (e.g. set by the launcher of the
            # program). The one they show: the score of the lowest particle
            cutoff = lowest
            cutoff_text = f'Cut-off used: about score {cutoff:.4f}'
            if cands is not None:
                cutoff_text += f' (about {cands.falsePositives(cutoff):.3g} false positives)'
        else:
            cutoff_text = f'Cut-off: score {cutoff:.4f} ({ps.cutoff_text()})'
        # The score threshold: the particles are the peaks over this line
        shapes.append({'type': 'line', 'xref': 'paper', 'x0': 0, 'x1': 1,
                       'y0': cutoff, 'y1': cutoff,
                       'line': {'width': 1.5, 'color': '#e76f51', 'dash': 'dash'}})
        annotations.append({
            'xref': 'paper', 'x': 1, 'xanchor': 'right', 'y': cutoff, 'yanchor': 'bottom',
            'text': cutoff_text,
            'showarrow': False, 'font': {'size': 12, 'color': '#e76f51'}})
    return {
        'kind': 'plotly',
        'title': f'Scores — {name} ({n} particles)',
        'figure': {
            'data': traces,
            'layout': {
                'xaxis': {'title': {'text': 'Particle (from the highest score)'}},
                'yaxis': {'title': {'text': 'Score'}},
                'margin': {'l': 72, 'r': 16, 't': 36, 'b': 56},
                'showlegend': len(traces) > 1,
                'legend': {'x': 1, 'xanchor': 'right', 'y': 1},
                'shapes': shapes,
                'annotations': annotations,
            },
        },
    }


def _score_map_pane(root, ps, name):
    """ The score map of a tomogram, to look at beside it: only its slices,
    with one grey scale for all of them (score_map_range), a note about it
    and the score under the cross. """
    from emhub.blueprints.api_viewers import build_volume_viewer_pane_content

    tomo = ps.tomogram(name)
    title = f'{ps.label} score map'
    try:
        rel = score_map_mrc(ps.matching, name, tomo.get('angpix'))
        scores = ps.scores().get(name)
        top = float(scores[0]) if scores is not None and len(scores) else None
        low, high = score_map_range(ps.project.join(rel), top)
        # Short: it is on one line of the toolbar of the viewer
        note = f'Score: black ≤ {low:.2f}, white ≥ {high:.2f}'
        return build_volume_viewer_pane_content(
            root, rel, title=title, slices=True, density=None,
            viewer_config=SCORE_MAP_VIEWER_CONFIG,
            value_range=[low, high], value_label='Score', note=note)
    except Exception as e:
        return {'kind': 'empty', 'title': title, 'message': str(e)}


def build_picking_scores_pane(root, ps, action_id, row_cells, pane_source=None):
    """ The pane of a tomogram: the tomogram with its particles and, in a
    cell the user opens (a linked grid: the same place in both viewers),
    the score map of its matching; or the plot of its scores.
    pane_source(action id, row cells): the request of another pane of this
    view (job_views.job_view_pane_source), for the cell of the score map:
    it is built when it is opened. Without it there is no such cell. """
    from emhub.blueprints.api_viewers import (
        build_tomogram_volume_slider_pane_content, pane_coordinates, _grid_cell)

    name = row_cells.get('tomoName')
    tomo = ps.tomogram(name)
    if action_id == SCORES_ACTION['id']:
        return _scores_plot(ps, name)
    if action_id == SCORE_MAP_ACTION:
        return _score_map_pane(root, ps, name)
    if action_id != TOMO_ACTION['id']:
        raise Exception(f'Unknown action {action_id!r}')

    try:
        coordinates = pane_coordinates(root, ps.coordinates, name)
    except Exception:
        coordinates = None  # e.g. a job still running, without its set

    pane = {
        'kind': 'grid',
        'title': f'{name} — tomogram',
        'layout': 'cols',
        # The same place in the viewers
        'linked': True,
        'cells': {
            'left': _grid_cell('Tomogram', build_tomogram_volume_slider_pane_content,
                               root, tomo['tomogram'], coordinates=coordinates,
                               mask=tomo.get('mask')),
        },
    }
    if pane_source is not None and ps.matching.hasScores(name):
        pane['optional'] = {'right': {
            'label': 'Open score map',
            'title': f'{ps.label} score map',
            'source': pane_source(SCORE_MAP_ACTION, {'tomoName': name}),
        }}
    return pane


def create_extract_coordinates(root, job_id, values=None):
    """ Launch an emw-extract-coordinates job with the coordinates of the
    job (a template matching job, or another extraction of its score maps)
    and the values chosen in its wizard (the cut-off: false_positives,
    min_score, max_particles; particle_diameter; gpus). It runs in the
    queue of the matching job, with its queue params. """
    from emhub.blueprints.api_viewers import processing_project_manager
    from emhub.data.processing import resolve_project_root, project_file_path

    root_abs = resolve_project_root(root)
    ps = PickingScores(root_abs, project_file_path(root_abs, job_id))
    if not os.path.exists(ps.project.join(ps.coordinates)):
        raise Exception(f'{ps.job_id} has no coordinates yet (optimisation_set.star)')
    params = ps.wizard_params()
    for k in _WIZARD_PARAMS:
        if k in (values or {}):
            params[k] = str(values[k] if values[k] is not None else '')
    if not str(params.get('false_positives', '')).strip() \
            and not str(params.get('min_score', '')).strip():
        raise Exception('Give the number of false positives or the score cut-off.')
    queue = {k: v for k, v in ps.matching.params.items() if k.startswith('queue.')}
    params.update(queue)
    pm = processing_project_manager(root_abs)
    job = pm.runJob(EXTRACT_JOBTYPE, params)
    cutoff = ', '.join(
        f'{label} {params[k]}' for k, label in (('false_positives', 'false positives'),
                                                ('min_score', 'score'))
        if str(params.get(k, '')).strip())
    where = f" in the queue {queue['queue.name']}" if queue.get('queue.name') else ''
    return {
        'success': True,
        'jobId': job.id,
        'sourceFile': ps.coordinates,
        'message': (f'Launched {job.id} to extract the coordinates of '
                    f'{ps.matching.jobDir} again ({cutoff}){where}'),
    }
