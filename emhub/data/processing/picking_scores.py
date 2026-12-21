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

""" Results of the template matching jobs (emw-pytom, emw-pytme), of the
coordinates extracted again from their score maps (emw-extract-coordinates)
and of the subsets of them (emw-subset-particles): what the table of their
coordinates (TomoCoordinates, api_viewers.build_tomocoordinates_table) has
besides the one of any other coordinates.

A row per tomogram, as in every coordinates table, with the scores of its
particles; its tomogram pane has the score map of the matching (the
correlation of the template at each voxel) in a cell the user opens beside
the tomogram, at the same place, in a color scale; and the scores of the
particles are a plot with the cut-off. 'Create subset' has two ways there:
the tomograms left checked (the subset of any table), or other coordinates
from the score maps: the wizard of emw-extract-coordinates (how many
particles a cut-off gives) and that job with the values chosen there, for
the tomograms left checked (first their subset, then the extraction of it).

The score maps are read with emwrap.base.score_maps: the program (PyTom or
pyTME) is the one of the matching job, also for an emw-extract-coordinates
job or a subset (the job their coordinates come from).
"""

import os

from emtools.utils import FolderManager

from emwrap.base.job_star import read_job_params
from emwrap.base.score_maps import (
    PickingJob, ScoreMapError, EXTRACT_JOBTYPE, PROGRAMS, PYTOM, job_tomograms,
    job_particle_scores, candidates, score_map_mrc, used_cutoff)
from emwrap.base.score_wizards import TOMOGRAMS_PARAM


# The plot of the scores of a tomogram: an icon beside the ones of its tilt
# series and its tomogram (the column of api_viewers._TS_TOMO_COL)
SCORES_ACTION = {'id': 'scores-plot', 'label': 'Scores', 'icon': 'scores'}
VIEW_COLUMN = 'tsTomo'
# The score map of the tomogram: a cell of the tomogram pane, loaded when
# the user opens it (not an action of the table)
SCORE_MAP_ACTION = 'score-map'
PANE_ACTIONS = (SCORES_ACTION['id'], SCORE_MAP_ACTION)
COORDINATES_CLASS = 'TomoCoordinates'
# The STAR file of the tilt series: an icon instead of its name, for the
# room of the scores
METADATA_COLUMN = 'starFile'
METADATA_ACTION = {'id': 'metadata', 'label': 'Metadata (STAR file)', 'icon': 'metadata'}
SCORE_COLUMNS = [
    {'id': 'maxScore', 'label': 'Max score', 'align': 'right', 'sortable': True,
     'width': 88},
    {'id': 'medianScore', 'label': 'Median score', 'align': 'right', 'sortable': True,
     'width': 104},
    {'id': 'minScore', 'label': 'Min score', 'align': 'right', 'sortable': True,
     'width': 88},
]
# Widths of the other columns that are not the name of the tomogram, which
# takes the room left
COLUMN_WIDTHS = {METADATA_COLUMN: 80, 'nCoords': 100, VIEW_COLUMN: 108}
# 'Create subset' of the table (the id of the host's subset action, so the
# host does not add its own): a menu with the subset of the tomograms left
# checked (the host launches it, as in any table) and the extraction with
# another cut-off (emflow opens the wizard of emw-extract-coordinates for
# the tomograms left checked, then the host launches the jobs)
SUBSET_MENU = 'create-subset-menu'
SUBSET_ACTION = 'create-subset'
EXTRACT_ACTION = 'extract-coordinates'
EXTRACT_WIZARD = 'score_cutoff'
# Minutes between the checks of an extraction that waits for its subset
SCHEDULE_INTERVAL = 1

# The colors of a score map, from its lowest value shown to the highest: the
# noise is dark blue and the peaks go through cyan and yellow to red
SCORE_MAP_COLORS = ['#00006b', '#0000ff', '#00ffff', '#ffff00', '#ff0000']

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
    """ A job with coordinates from score maps: a template matching job, an
    emw-extract-coordinates one or a subset of them ('matching' is the job
    with the score maps, 'source' the one that extracted the particles: the
    job itself unless it is a subset). root: the project folder, job_dir:
    full path of the job. """

    def __init__(self, root, job_dir):
        self.root = root
        self.job_id = os.path.relpath(job_dir, root)
        self.project = FolderManager(root)
        self.coordinates = os.path.join(self.job_id, 'optimisation_set.star')
        try:
            self.matching = PickingJob(
                self.project, PickingJob.matchingJobDir(self.project, self.job_id))
            self.source = PickingJob.extractionJobDir(self.project, self.job_id)
            self.tomograms = job_tomograms(self.project, self.job_id)
        except ScoreMapError as e:
            raise Exception(str(e))
        self.is_extract = self.matching.jobDir != self.job_id
        self.is_subset = self.source != self.job_id
        self._used = ()

    @property
    def label(self):
        return self.matching.label

    def _scores(self, job_id):
        star = self.project.join(job_id, 'particles.star')
        try:
            key = (star, os.stat(star).st_mtime_ns)
        except OSError:
            return {}
        if key not in _SCORES:
            while len(_SCORES) >= _SCORES_LIMIT:
                _SCORES.pop(next(iter(_SCORES)))
            try:
                _SCORES[key] = job_particle_scores(self.project, job_id)
            except Exception:
                _SCORES[key] = {}  # e.g. particles without their scores
        return _SCORES[key]

    def scores(self):
        """ {tomo name: scores of its particles, from the highest}. """
        return self._scores(self.job_id)

    def source_scores(self):
        """ The scores of all the particles extracted (those of the job
        unless it is a subset: then of the job its particles come from). """
        return self._scores(self.source)

    def has_all(self, name):
        """ The job has every particle extracted in the tomogram (a subset
        may have left some out, e.g. those outside of a mask). """
        if not self.is_subset:
            return True
        return len(self.scores().get(name, ())) == len(self.source_scores().get(name, ()))

    def tomogram(self, name):
        for t in self.tomograms:
            if t['name'] == name:
                return t
        raise Exception(f'Tomogram {name!r} is not in {self.job_id}')

    def used_cutoff(self):
        """ The cut-off the particles extracted show when they go under
        the one of the params (emwrap's used_cutoff: {'false_positives'} or
        {'min_score'}), e.g. a cut-off set by the launcher of the program.
        None: the one of the params. """
        if self._used == ():
            recorded = self.matching.settingsOf(self.source)
            star = self.project.join(self.source, 'particles.star')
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
                    self._used = used_cutoff(self.matching, self.source_scores(), recorded)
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
        over them (as its pipeline); for a subset, those of the job its
        particles come from. With the cut-off the particles show when it
        is not the one of the params (used_cutoff). """
        settings = self.matching.settingsOf(self.source)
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
        these coordinates, for its wizard: those kept of the extraction the
        particles come from (if they come from one); the cut-off is the one
        of this job at first (the one its particles show, see settings). """
        params = {'input_coordinates': self.coordinates}
        if self.source != self.matching.jobDir:
            kept = dict(read_job_params(self.project.join(self.source)))
            for k in _KEPT_PARAMS:
                if str(kept.get(k, '')).strip():
                    params[k] = str(kept[k])
        s = self.settings()
        for k in ('false_positives', 'min_score'):
            if getattr(s, k) is not None:
                params[k] = f'{getattr(s, k):g}'
        return params


def score_map_range(path, top=None):
    """ [low, high] scores at the ends of the color scale of the slices of a
    score map, the same in all of them: from the median of the map (its noise) to
    its highest particle (top) or, without particles, its highest value. A
    sample of the map is read (1 voxel of 8 in each direction). """
    import mrcfile
    import numpy as np

    with mrcfile.mmap(path, mode='r', permissive=True) as mrc:
        sample = np.asarray(mrc.data[::8, ::8, ::8], dtype=np.float32)
    sample = sample[np.isfinite(sample)]
    low = float(np.median(sample)) if sample.size else 0.0
    high = float(top) if top is not None else (float(sample.max()) if sample.size else 1.0)
    # As they are sent (4 decimals), and never the same value: the slices
    # divide by their difference
    low, high = round(low, 4), round(high, 4)
    if not high > low:
        high = round(low + 1e-3, 4)
    return [low, high]


def picking_scores_of(root, set_path):
    """ PickingScores of the job that wrote a set of coordinates (set_path:
    its optimisation_set.star, absolute or relative to root) when they come
    from the score maps of a template matching job: that job, an
    emw-extract-coordinates one or a subset of them. None for any other
    set, or outside a project. """
    if not root or not set_path:
        return None
    root = os.path.abspath(root)
    job_dir = os.path.dirname(os.path.join(root, set_path))
    job_id = os.path.relpath(job_dir, root)
    if job_id.startswith('..') or not os.path.exists(os.path.join(job_dir, 'tomograms.star')):
        return None
    try:
        chain = PickingJob.jobChain(FolderManager(root), job_id)
        if chain[-1][1] not in PROGRAMS:
            return None
        return PickingScores(root, job_dir)
    except Exception:
        return None  # e.g. the matching job was deleted


def _fmt(value):
    return '' if value is None else round(float(value), 4)


def extend_coordinates_table(ps, table):
    """ What the score maps add to the table of the coordinates of the job
    (TableViewerData of api_viewers.build_tomocoordinates_table, changed in
    place): the scores of the particles of each tomogram, the plot of its
    scores as a third icon beside the tilt series and the tomogram, the
    STAR file of the tilt series as an icon (its name gives the room to the
    scores), and the two ways of 'Create subset' (see SUBSET_MENU). """
    scores = ps.scores()
    total, with_map = 0, 0
    for row in table['rows']:
        cells = row['cells']
        name = cells.get('tomoName')
        values = scores.get(name)
        n = len(values) if values is not None else 0
        try:
            total += int(cells.get('nCoords') or 0)
        except (TypeError, ValueError):
            pass
        with_map += 1 if ps.matching.hasScores(name) else 0
        cells.update({
            'maxScore': _fmt(values[0]) if n else '',
            'medianScore': _fmt(values[n // 2]) if n else '',
            'minScore': _fmt(values[-1]) if n else '',
        })
        contexts = row.setdefault('cellContexts', {})
        # The path stays in its cell (starFilePath), the name is not shown
        cells[METADATA_COLUMN] = ''
        if cells.get('starFilePath'):
            contexts[METADATA_COLUMN] = {'actions': [dict(METADATA_ACTION)]}
        if n:
            contexts.setdefault(VIEW_COLUMN, {'actions': []})['actions'].append(
                dict(SCORES_ACTION))

    columns = []
    for col in table['columns']:
        if col['id'] == METADATA_COLUMN:
            # The icon of each row, not the action of the column
            col = {k: v for k, v in col.items() if k != 'actions'}
        elif col['id'] == VIEW_COLUMN:
            col = dict(col, label='View')
        if col['id'] in COLUMN_WIDTHS:
            col = dict(col, width=COLUMN_WIDTHS[col['id']])
        columns.append(col)
        if col['id'] == 'nCoords':
            columns.extend(dict(c) for c in SCORE_COLUMNS)
    table['columns'] = columns

    source = f', score maps of {ps.matching.jobDir}' if ps.is_extract else ''
    table['title'] = (f"{table['title']} — {total} particles; {ps.label}{source}; "
                      f"cut-off: {ps.cutoff_text(source=True)}")
    table.setdefault('editActions', []).append({
        'id': SUBSET_MENU,
        'label': 'Create subset',
        'title': ('A new set from the tomograms left checked (Selected): their '
                  'particles, or those of another score cut-off'),
        'options': [{
            'id': SUBSET_ACTION,
            'label': 'Particles of the selected tomograms',
            'title': ('A set with the particles of the tomograms left checked (an '
                      'emw-subset-particles job). Uncheck some tomograms first.'),
            'requiresChanges': True,
        }, {
            # Other coordinates from the same score maps: the wizard shows
            # what a cut-off gives in the tomograms left checked and the
            # host launches the job with its values
            'id': EXTRACT_ACTION,
            'label': 'Another score cut-off…',
            'title': ('Extract the coordinates again from the score maps with another '
                      'cut-off (an emw-extract-coordinates job): the wizard shows how '
                      'many particles each cut-off gives. With tomograms unchecked, '
                      'first a subset with the checked ones is created, then the '
                      'extraction runs on it.'
                      if with_map else
                      f'The score maps of {ps.matching.jobDir} were not found.'),
            'disabled': not with_map,
            'wizard': {'jobType': EXTRACT_JOBTYPE, 'wizardId': EXTRACT_WIZARD,
                       'params': ps.wizard_params(),
                       'selectionParam': TOMOGRAMS_PARAM},
        }],
    })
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
    # (not for a subset that left particles of the tomogram out: the peaks
    # after its particles are not the ones under them)
    if cands is not None and len(cands) > n and ps.has_all(name):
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
    with one color scale for all of them (score_map_range, SCORE_MAP_COLORS:
    its legend is in the toolbar of the viewer) and the score under the
    cross. """
    from emhub.blueprints.api_viewers import build_volume_viewer_pane_content

    tomo = ps.tomogram(name)
    title = f'{ps.label} score map'
    try:
        rel = score_map_mrc(ps.matching, name, tomo.get('angpix'))
        scores = ps.source_scores().get(name)
        top = float(scores[0]) if scores is not None and len(scores) else None
        low, high = score_map_range(ps.project.join(rel), top)
        return build_volume_viewer_pane_content(
            root, rel, title=title, slices=True, density=None,
            viewer_config=SCORE_MAP_VIEWER_CONFIG,
            value_range=[low, high], value_label='Score',
            value_colors=SCORE_MAP_COLORS)
    except Exception as e:
        return {'kind': 'empty', 'title': title, 'message': str(e)}


def build_picking_scores_pane(root, ps, action_id, name):
    """ A pane of a tomogram of the job that only these coordinates have:
    the plot of the scores of its particles (SCORES_ACTION), or its score
    map (SCORE_MAP_ACTION: the cell of with_score_map). """
    ps.tomogram(name)
    if action_id == SCORES_ACTION['id']:
        return _scores_plot(ps, name)
    if action_id == SCORE_MAP_ACTION:
        return _score_map_pane(root, ps, name)
    raise Exception(f'Unknown action {action_id!r}')


def score_map_source(root, ps, name):
    """ Request of the score map pane of a tomogram (through
    api.resolve_table_view_pane), that emflow loads when the user opens
    its cell. """
    try:
        import flask
        url = flask.url_for('api.resolve_table_view_pane')
    except Exception:  # outside a request
        url = '/api/resolve_table_view_pane'
    return {'path': url,
            'payload': {'root': root, 'pointerClass': COORDINATES_CLASS,
                        'outputPath': ps.coordinates, 'actionId': SCORE_MAP_ACTION,
                        'row': {'cells': {'tomoName': name}}}}


def with_score_map(root, ps, name, pane):
    """ The tomogram pane of a row (with its particles) and, in a cell the
    user opens beside it, the score map of its matching: a linked grid, the
    same place in both viewers. The pane itself without a score map. """
    if not ps.matching.hasScores(name):
        return pane
    return {
        'kind': 'grid',
        'title': pane.get('title') or f'{name} — tomogram',
        'layout': 'cols',
        # The same place in the viewers
        'linked': True,
        'cells': {'left': dict(pane, title='Tomogram')},
        'optional': {'right': {
            'label': 'Open score map',
            'title': f'{ps.label} score map',
            'source': score_map_source(root, ps, name),
        }},
    }


def _names(value):
    """ Tomogram names given as a list or as a text with spaces. """
    if isinstance(value, str):
        value = value.split()
    return {str(v).strip() for v in (value or []) if str(v).strip()}


def create_extract_coordinates(root, set_path, values=None):
    """ Launch an emw-extract-coordinates job with the coordinates of a job
    (set_path, its optimisation_set.star: a template matching job, another
    extraction of its score maps or a subset of them) and the values chosen
    in its wizard (the cut-off: false_positives, min_score, max_particles;
    particle_diameter; gpus). It runs in the queue of the matching job,
    with its queue params.

    With only some of the tomograms of the set (values 'tomo_names', those
    the wizard was opened for): first their subset (emw-subset-particles),
    then the extraction with the coordinates of that subset, scheduled to
    run when it finishes. """
    from emhub.blueprints.api_viewers import ApiViewerHelper, processing_project_manager
    from emhub.data.processing import resolve_project_root

    root_abs = resolve_project_root(root)
    ps = picking_scores_of(root_abs, set_path)
    if ps is None:
        raise Exception(f'{set_path} is not a set of coordinates from the score '
                        'maps of a template matching job')
    if not os.path.exists(ps.project.join(ps.coordinates)):
        raise Exception(f'{ps.job_id} has no coordinates yet (optimisation_set.star)')
    values = dict(values or {})
    params = ps.wizard_params()
    for k in _WIZARD_PARAMS:
        if k in values:
            params[k] = str(values[k] if values[k] is not None else '')
    if not str(params.get('false_positives', '')).strip() \
            and not str(params.get('min_score', '')).strip():
        raise Exception('Give the number of false positives or the score cut-off.')
    queue = {k: v for k, v in ps.matching.params.items() if k.startswith('queue.')}
    params.update(queue)

    names = [t['name'] for t in ps.tomograms]
    asked = _names(values.get(TOMOGRAMS_PARAM))
    selected = [n for n in names if n in asked] if asked else names
    if not selected:
        raise Exception(f'None of the tomograms asked for is in {ps.job_id}.')

    cutoff = ', '.join(
        f'{label} {params[k]}' for k, label in (('false_positives', 'false positives'),
                                                ('min_score', 'score'))
        if str(params.get(k, '')).strip())
    where = f" in the queue {queue['queue.name']}" if queue.get('queue.name') else ''
    pm = processing_project_manager(root_abs)
    result = {'success': True, 'sourceFile': ps.coordinates}
    if len(selected) < len(names):
        subset = ApiViewerHelper.create_tomo_subset(
            root_abs, COORDINATES_CLASS, ps.coordinates, selected)
        params['input_coordinates'] = os.path.join(subset['jobId'], 'optimisation_set.star')
        # The subset is already running: an error here says so, and what
        # is left to do by hand
        launched = (f"Launched {subset['jobId']} (a subset with {len(selected)} of "
                    f"{len(names)} tomograms), but the extraction of its coordinates")
        try:
            job = pm.saveJob(EXTRACT_JOBTYPE, params)
        except Exception as e:
            raise Exception(
                f"{launched} was not created: {e}. When the subset finishes, "
                f"extract them with another cut-off from its table.") from e
        try:
            pm.scheduleJob(job.id, interval_minutes=SCHEDULE_INTERVAL)
        except Exception as e:
            raise Exception(
                f"{launched} ({job.id}) was saved but not scheduled: {e}. "
                f"Run {job.id} when the subset finishes.") from e
        result.update(
            subsetJobId=subset['jobId'],
            message=(f"Launched {subset['jobId']} (a subset with {len(selected)} of "
                     f"{len(names)} tomograms) and scheduled {job.id} to extract its "
                     f"coordinates again ({cutoff}){where} when it finishes"))
    else:
        job = pm.runJob(EXTRACT_JOBTYPE, params)
        result['message'] = (f'Launched {job.id} to extract the coordinates of '
                             f'{ps.matching.jobDir} again ({cutoff}){where}')
    result['jobId'] = job.id
    return result
