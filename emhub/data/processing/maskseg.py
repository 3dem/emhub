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

"""How the training of an emw-maskseg job (tomogram masks with nnU-Net v2)
went, and how sure its predictions are, for emflow's table viewer. Also
while the job runs: the training logs of nnU-Net are read as they grow.

From the job folder:
  - nnUNet_results/<dataset>/<trainer>__<plans>__<configuration>/fold_<k>/
    training_log_*.txt: per epoch, the training and validation loss, the
    pseudo Dice (the Dice of the validation patches of the epoch) and the
    epoch time.
  - nnUNet_preprocessed/<dataset>/splits_final.json and cases.json: the
    training and validation tomograms of each fold.
  - report.json (when the training is done): the Dice and boundary error of
    each validation tomogram, predicted whole by the fold that did not train
    on it.
  - drawn.json: the training masks drawn or accepted in the job.
  - confidence.json (after the prediction): the confidence of each
    predicted mask.

The folds are named as nnU-Net numbers them, from 0 (Fold 0 is its fold_0
folder and logs/train_fold0.log), so the view matches the job folder.

Rows of the table:
  - Overall: the losses and the pseudo Dice of every fold per epoch, and the
    validation Dice per tomogram (a 2 x 2 grid).
  - Training set: the training tomograms per session and fold, and how much
    of each tomogram its mask covers.
  - Predictions (after the prediction): the confidence of the predicted
    masks, the ones to check in red.
  - A row per fold: its epochs, last losses, Dice and tomograms; its plots.

    data = load_maskseg(job_dir)
    table = build_maskseg_table(data, title)
    pane = build_maskseg_pane(data, action_id, row_cells)
"""

import glob
import json
import os
import re
from types import SimpleNamespace

RESULTS_DIR = 'nnUNet_results'
ACTION_OVERALL = {'id': 'overall', 'label': 'plots'}
ACTION_FOLD = {'id': 'fold', 'label': 'plots'}
ACTION_TRAINING_SET = {'id': 'training-set', 'label': 'plots'}
ACTION_PREDICTIONS = {'id': 'predictions', 'label': 'plots'}
OVERALL_ROW = 'overall'
TRAINING_SET_ROW = 'training-set'
PREDICTIONS_ROW = 'predictions'

# Validated categorical colors (as emflow's OVERLAY_COLORS), one per fold
FOLD_COLORS = ['#3987e5', '#d95926', '#199e70', '#c98500', '#d55181',
               '#0ca30c', '#9085e9', '#e66767']
GOOD_DICE = 0.9  # A validation Dice above it is good
FLAG_COLOR = '#e5484d'
OK_COLOR = '#199e70'

_MARGIN = {'l': 64, 'r': 24, 't': 24, 'b': 48}
_EPOCH = re.compile(r': Epoch (\d+)\s*$')
_VALUES = (
    ('train', re.compile(r': train_loss (-?[\d.]+(?:e-?\d+)?)')),
    ('val', re.compile(r': val_loss (-?[\d.]+(?:e-?\d+)?)')),
    ('dice', re.compile(r': Pseudo dice \[(?:np\.float\d+\()?(-?[\d.]+)')),
    ('time', re.compile(r': Epoch time: ([\d.]+) s')),
    ('lr', re.compile(r': Current learning rate: ([\d.e-]+)')),
)
_BEST_EMA = re.compile(r'New best EMA pseudo Dice: ([\d.]+)')
_TRAINER_EPOCHS = re.compile(r'nnUNetTrainer_(\d+)epochs')


def _json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def model_dirs(job_dir):
    """ The model folders of the job (one per trainer and plans; usually
    one), each with its fold_<k> folders. """
    return sorted(d for d in glob.glob(os.path.join(job_dir, RESULTS_DIR, '*', '*'))
                  if os.path.isdir(d) and glob.glob(os.path.join(d, 'fold_*')))


def has_maskseg_training(job_dir):
    """ There is something to show: the training started (a log of a
    fold), or the job only predicted (confidence.json). """
    return (bool(glob.glob(os.path.join(job_dir, RESULTS_DIR, '*', '*', 'fold_*',
                                        'training_log_*.txt')))
            or os.path.exists(os.path.join(job_dir, 'confidence.json')))


def parse_training_log(text):
    """ The epochs of an nnU-Net training log: [{epoch, lr, train, val, dice,
    time}] (the values written so far) and the best EMA pseudo Dice. """
    epochs, current, best = [], None, None
    for line in text.splitlines():
        m = _EPOCH.search(line)
        if m:
            current = {'epoch': int(m.group(1))}
            epochs.append(current)
            continue
        m = _BEST_EMA.search(line)
        if m:
            best = float(m.group(1))
            continue
        if current is None:
            continue
        for key, regex in _VALUES:
            m = regex.search(line)
            if m:
                try:
                    current[key] = float(m.group(1))
                except ValueError:
                    pass
                break
    return epochs, best


def _read_fold(fold_dir):
    """ The epochs of a fold, from its logs in time order (a continued
    training has several: the later epochs replace the earlier ones). """
    byEpoch, best = {}, None
    logs = sorted(glob.glob(os.path.join(fold_dir, 'training_log_*.txt')), key=os.path.getmtime)
    for log in logs:
        try:
            with open(log, errors='replace') as f:
                epochs, b = parse_training_log(f.read())
        except OSError:
            continue
        byEpoch.update({e['epoch']: e for e in epochs})
        best = b if b is not None else best
    # An epoch is done when its losses are written
    done = [byEpoch[k] for k in sorted(byEpoch) if 'train' in byEpoch[k]]
    return done, best


def load_maskseg(job_dir):
    """ The training and prediction results of an emw-maskseg job folder. """
    dirs = model_dirs(job_dir)
    model_dir = dirs[-1] if dirs else None
    total = None
    folds = []
    if model_dir:
        m = _TRAINER_EPOCHS.search(os.path.basename(model_dir))
        total = int(m.group(1)) if m else 1000  # nnUNetTrainer: 1000 epochs
        for fold_dir in sorted(glob.glob(os.path.join(model_dir, 'fold_*'))):
            try:
                k = int(os.path.basename(fold_dir).split('_')[1])
            except (IndexError, ValueError):
                continue
            epochs, best = _read_fold(fold_dir)
            folds.append(SimpleNamespace(
                number=k, epochs=epochs, best=best,
                finished=os.path.exists(os.path.join(fold_dir, 'checkpoint_final.pth'))))

    cases = {c['case']: c for c in _json(os.path.join(job_dir, 'cases.json'), [])}
    splits = []
    for path in glob.glob(os.path.join(job_dir, 'nnUNet_preprocessed', '*', 'splits_final.json')):
        splits = _json(path, [])
    report = _json(os.path.join(job_dir, 'report.json'), {}) or {}
    known = {f.number for f in folds}
    # The folds that have not started yet (e.g. the fifth one on 4 GPUs)
    for k in range(len(splits)):
        if k not in known:
            folds.append(SimpleNamespace(number=k, epochs=[], best=None, finished=False))
    folds.sort(key=lambda f: f.number)
    return SimpleNamespace(
        job_dir=job_dir, model_dir=model_dir, total_epochs=total, folds=folds,
        cases=cases, splits=splits,
        validation=report.get('validation') or [], summary=report.get('summary') or {},
        drawn=_json(os.path.join(job_dir, 'drawn.json'), []) or [],
        confidence=_json(os.path.join(job_dir, 'confidence.json'), []) or [],
        model=_json(os.path.join(job_dir, 'model.json'), {}) or {})


def _round(value, digits=3):
    return None if value is None else round(float(value), digits)


def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def fold_label(k):
    """ The name shown for the fold k: nnU-Net's own number, from 0, as its
    fold_<k> folder. """
    return f'Fold {int(k)}'


def _fold_color(k):
    return FOLD_COLORS[k % len(FOLD_COLORS)]


def _fold_validation(data, k):
    return [v for v in data.validation if v.get('fold') == k]


# ---------------------------- Table --------------------------------------

def build_maskseg_table(data, title):
    """ TableViewerData: the Overall row (its plots shown when the table is
    opened), the training set, the predictions and a row per fold. """
    columns = [
        {'id': 'name', 'label': 'Fold', 'align': 'left'},
        {'id': 'epochs', 'label': 'Epochs', 'align': 'right'},
        {'id': 'trainLoss', 'label': 'Train loss', 'align': 'right', 'sortable': True},
        {'id': 'valLoss', 'label': 'Val. loss', 'align': 'right', 'sortable': True},
        {'id': 'dice', 'label': 'Pseudo Dice', 'align': 'right', 'sortable': True},
        {'id': 'epochTime', 'label': 'Epoch (s)', 'align': 'right', 'sortable': True},
        {'id': 'tomograms', 'label': 'Train / val. tomograms', 'align': 'right'},
        {'id': 'valDice', 'label': 'Validation Dice', 'align': 'right', 'sortable': True},
    ]
    rows = []
    if data.folds:
        rows.append({'id': OVERALL_ROW, 'cells': {'name': 'Overall', 'key': OVERALL_ROW,
                                                  'valDice': _round(data.summary.get('dice_mean'))},
                     'actions': [], 'defaultAction': dict(ACTION_OVERALL)})
        if data.cases:
            rows.append({'id': TRAINING_SET_ROW,
                         'cells': {'name': 'Training set', 'key': TRAINING_SET_ROW,
                                   'tomograms': f'{len(data.cases)} tomograms'},
                         'actions': [], 'defaultAction': dict(ACTION_TRAINING_SET)})
    if data.confidence:
        flagged = sum(1 for c in data.confidence if c.get('flag'))
        rows.append({'id': PREDICTIONS_ROW,
                     'cells': {'name': 'Predictions', 'key': PREDICTIONS_ROW,
                               'tomograms': f'{len(data.confidence)} predicted, {flagged} to check'},
                     'actions': [], 'defaultAction': dict(ACTION_PREDICTIONS)})
    for f in data.folds:
        last = f.epochs[-1] if f.epochs else {}
        split = data.splits[f.number] if f.number < len(data.splits) else None
        total = data.total_epochs
        done = len(f.epochs)
        state = 'waiting' if not done else '' if f.finished or done >= (total or 0) else 'training'
        rows.append({
            'id': f'fold{f.number}',
            'cells': {
                'name': fold_label(f.number) + (f' ({state})' if state else ''),
                'key': f'fold{f.number}',
                'epochs': f'{done} / {total}' if total else done,
                'trainLoss': _round(last.get('train')),
                'valLoss': _round(last.get('val')),
                'dice': _round(last.get('dice')),
                'epochTime': _round(_mean([e.get('time') for e in f.epochs[1:]] or
                                          [e.get('time') for e in f.epochs]), 1),
                'tomograms': f"{len(split['train'])} / {len(split['val'])}" if split else None,
                'valDice': _round(_mean([v.get('dice') for v in _fold_validation(data, f.number)])),
            },
            'actions': [], 'defaultAction': dict(ACTION_FOLD)})

    info = []
    if data.cases:
        sessions = {c.get('session') for c in data.cases.values()}
        info.append(f'{len(data.cases)} training tomograms of {len(sessions)} sessions')
    if data.folds:
        info.append(f"{len(data.folds)} fold{'s' if len(data.folds) != 1 else ''}")
    if data.total_epochs:
        info.append(f'{data.total_epochs} epochs')
    w = data.model.get('working_angpix') or data.summary.get('working_angpix')
    if w:
        info.append(f'{w:g} Å/px')
    table = {'title': f"{title} ({', '.join(info)})" if info else title,
             'columns': columns, 'rows': rows}
    if rows:
        table['initialAction'] = {'rowId': rows[0]['id'],
                                  'actionId': rows[0]['defaultAction']['id']}
    return table


# ---------------------------- Plots --------------------------------------

def _plot(title, traces, layout):
    return {'kind': 'plotly', 'title': title, 'figure': {'data': traces, 'layout': layout}}


def _empty(title, message):
    return {'kind': 'empty', 'title': title, 'message': message}


def _line(name, xs, ys, color, dash=None, yaxis='y', width=1.5):
    return {'type': 'scatter', 'mode': 'lines', 'name': name, 'x': xs, 'y': ys,
            'yaxis': yaxis, 'line': {'width': width, 'color': color, **({'dash': dash} if dash else {})},
            'hovertemplate': 'Epoch %{x}: %{y:.3f}<extra>' + name + '</extra>'}


def _epochs_layout(data, y_title, y_range=None):
    layout = {'xaxis': {'title': {'text': 'Epoch'}},
              'yaxis': {'title': {'text': y_title}},
              'margin': _MARGIN, 'showlegend': True,
              'legend': {'orientation': 'h', 'y': 1.12}}
    if data.total_epochs:
        layout['xaxis']['range'] = [0, data.total_epochs]
    if y_range:
        layout['yaxis']['range'] = y_range
    return layout


def _folds_plot(data, title, key, y_title, y_range=None):
    """ A value per epoch, one line per fold. """
    traces = []
    for f in data.folds:
        pts = [(e['epoch'], e[key]) for e in f.epochs if key in e]
        if pts:
            traces.append(_line(fold_label(f.number), [p[0] for p in pts], [p[1] for p in pts],
                                _fold_color(f.number)))
    if not traces:
        return _empty(title, 'No epoch has finished yet')
    return _plot(title, traces, _epochs_layout(data, y_title, y_range))


def _validation_plot(data, folds=None):
    """ The Dice of each validation tomogram (predicted whole by the fold
    that did not train on it), the lowest first; the bars colored by fold. """
    title = 'Validation Dice per tomogram'
    vals = [v for v in data.validation if folds is None or v.get('fold') in folds]
    if not vals:
        return _empty(title, 'Computed when the training finishes: each validation '
                             'tomogram is predicted by the fold that did not train on it')
    vals = sorted(vals, key=lambda v: v.get('dice') or 0)
    traces = []
    for k in sorted({v.get('fold') for v in vals}):
        mine = [v for v in vals if v.get('fold') == k]
        traces.append({
            'type': 'bar', 'name': fold_label(k or 0),
            'x': [v['tomo'] for v in mine], 'y': [v.get('dice') for v in mine],
            'customdata': [v.get('boundary_A') for v in mine],
            'marker': {'color': _fold_color(k or 0)},
            'hovertemplate': '%{x}<br>Dice %{y:.3f}, boundary error %{customdata:.0f} Å'
                             '<extra>' + fold_label(k or 0) + '</extra>'})
    mean = _mean([v.get('dice') for v in vals])
    layout = {'xaxis': {'showticklabels': False, 'title': {'text': 'Validation tomograms'},
                        'categoryorder': 'array', 'categoryarray': [v['tomo'] for v in vals]},
              'yaxis': {'title': {'text': 'Dice (1 = identical masks)'}, 'range': [0, 1]},
              'margin': _MARGIN, 'showlegend': len(traces) > 1,
              'legend': {'orientation': 'h', 'y': 1.12},
              'shapes': [{'type': 'line', 'xref': 'paper', 'x0': 0, 'x1': 1,
                          'y0': GOOD_DICE, 'y1': GOOD_DICE,
                          'line': {'width': 1, 'dash': 'dot', 'color': '#8a93a3'}}]}
    return _plot(f'{title} (mean {mean:.3f}, {sum(1 for v in vals if (v.get("dice") or 0) >= GOOD_DICE)}'
                 f' of {len(vals)} ≥ {GOOD_DICE})', traces, layout)


def build_overall_pane(data):
    """ 2 x 2 grid: the training and validation loss and the pseudo Dice of
    every fold per epoch, and the validation Dice per tomogram. """
    done = [len(f.epochs) for f in data.folds]
    return {'kind': 'grid',
            'title': f"Overall — {len(data.folds)} fold{'s' if len(data.folds) != 1 else ''}, "
                     f"epochs {min(done)}–{max(done)} of {data.total_epochs}"
                     if len(set(done)) > 1 else
                     f"Overall — {len(data.folds)} fold{'s' if len(data.folds) != 1 else ''}, "
                     f"{done[0] if done else 0} of {data.total_epochs} epochs",
            'layout': '2x2',
            'cells': {
                'topLeft': _folds_plot(data, 'Training loss per epoch (lower is better)',
                                       'train', 'Loss (Dice + cross-entropy)'),
                'topRight': _folds_plot(data, 'Validation loss per epoch (should follow the training loss)',
                                        'val', 'Loss (Dice + cross-entropy)'),
                'bottomLeft': _folds_plot(data, 'Pseudo Dice per epoch (validation patches; 1 is best)',
                                          'dice', 'Pseudo Dice', [0, 1]),
                'bottomRight': _validation_plot(data)}}


def build_fold_pane(data, fold):
    """ A fold: its training and validation loss, and its pseudo Dice (with
    the learning rate) per epoch; then its validation tomograms. """
    f = next((x for x in data.folds if x.number == fold), None)
    if f is None or not f.epochs:
        return _empty(fold_label(fold), 'This fold has not started yet (one fold per GPU at a time)')
    xs = [e['epoch'] for e in f.epochs]
    color = _fold_color(fold)
    name = fold_label(fold)
    losses = _plot(f'{name}: training and validation loss',
                   [_line('Training', xs, [e.get('train') for e in f.epochs], color),
                    _line('Validation', xs, [e.get('val') for e in f.epochs], color, dash='dot')],
                   _epochs_layout(data, 'Loss (Dice + cross-entropy)'))
    layout = _epochs_layout(data, 'Pseudo Dice', [0, 1])
    layout['yaxis2'] = {'title': {'text': 'Learning rate'}, 'overlaying': 'y', 'side': 'right',
                        'showgrid': False}
    layout['margin'] = dict(_MARGIN, r=64)
    dice = _plot(f'{name}: pseudo Dice and learning rate'
                 + (f' (best smoothed Dice {f.best:.3f})' if f.best is not None else ''),
                 [_line('Pseudo Dice', xs, [e.get('dice') for e in f.epochs], color),
                  _line('Learning rate', xs, [e.get('lr') for e in f.epochs], '#8a93a3',
                        dash='dash', yaxis='y2', width=1)], layout)
    cells = {'left': losses, 'right': dice}
    if _fold_validation(data, fold):
        return {'kind': 'grid', 'title': f'{name} — {len(f.epochs)} epochs',
                'layout': 'span-bottom',
                'cells': {'topLeft': losses, 'topRight': dice,
                          'bottom': _validation_plot(data, folds={fold})}}
    return {'kind': 'grid', 'title': f'{name} — {len(f.epochs)} epochs',
            'layout': 'cols', 'cells': cells}


def build_training_set_pane(data):
    """ The training tomograms: how many of each session are in the
    validation of each fold (a session is never split), and the part of each
    tomogram in its mask (the drawn ones). """
    fold_of = {case: k for k, s in enumerate(data.splits) for case in s.get('val', [])}
    sessions = sorted({c.get('session') or '' for c in data.cases.values()})
    traces = []
    for k in sorted(set(fold_of.values())):
        counts = [sum(1 for c in data.cases.values()
                      if (c.get('session') or '') == s and fold_of.get(c['case']) == k)
                  for s in sessions]
        traces.append({'type': 'bar', 'name': f'Validated by {fold_label(k).lower()}', 'x': sessions,
                       'y': counts,
                       'marker': {'color': _fold_color(k)},
                       'hovertemplate': '%{x}: %{y} tomograms<extra>' + fold_label(k) + '</extra>'})
    by_session = _plot(
        f'Training tomograms per session ({len(data.cases)} tomograms, {len(sessions)} sessions)',
        traces or [{'type': 'bar', 'x': sessions,
                    'y': [sum(1 for c in data.cases.values() if (c.get('session') or '') == s)
                          for s in sessions]}],
        {'barmode': 'stack', 'xaxis': {'automargin': True, 'tickangle': -35},
         'yaxis': {'title': {'text': 'Tomograms'}},
         'margin': dict(_MARGIN, b=110), 'showlegend': bool(traces),
         'legend': {'orientation': 'h', 'y': 1.12}})

    drawn = [d for d in data.drawn if d.get('mode') != 'none']
    title = 'Part of each training tomogram in its mask'
    measured = sorted((d for d in drawn if d.get('fraction') is not None),
                      key=lambda d: d['fraction'])
    if not measured:
        fractions = _empty(title, 'The training masks are those of the input tomograms'
                           if not drawn else 'The masks were accepted as they are')
    else:
        accepted = sum(1 for d in drawn if d.get('fraction') is None)
        fractions = _plot(
            title + (f' ({len(measured)} drawn; {accepted} accepted, not measured)' if accepted
                     else f' ({len(measured)} drawn)'),
            [{'type': 'bar', 'x': [d['tomo'] for d in measured],
              'y': [100 * d['fraction'] for d in measured],
              'customdata': [d.get('mode') for d in measured],
              'marker': {'color': '#3987e5'},
              'hovertemplate': '%{x}<br>%{y:.1f}% of the tomogram (%{customdata})<extra></extra>'}],
            {'xaxis': {'showticklabels': False, 'title': {'text': 'Training tomograms'}},
             'yaxis': {'title': {'text': 'Mask (% of the tomogram)'}}, 'margin': _MARGIN})
    return {'kind': 'grid', 'title': f'Training set — {len(data.cases)} tomograms',
            'layout': 'cols', 'cells': {'left': by_session, 'right': fractions}}


def build_predictions_pane(data):
    """ The confidence of the predicted masks: the uncertain ratio against
    the disagreement of the folds (or the mask fraction, with one model),
    the masks to check in red; and the part of each tomogram in its mask. """
    conf = data.confidence
    folds = any(c.get('disagreement') is not None for c in conf)
    flagged = [c for c in conf if c.get('flag')]

    def _scatter(items, name, color):
        return {'type': 'scatter', 'mode': 'markers', 'name': name,
                'x': [c.get('uncertain_ratio') for c in items],
                'y': [c.get('disagreement') if folds else 100 * (c.get('fraction') or 0)
                      for c in items],
                'text': [c.get('tomo') for c in items],
                'marker': {'size': 7, 'color': color},
                'hovertemplate': '%{text}<br>uncertain %{x:.2f}, '
                                 + ('folds disagreement %{y:.2f}' if folds else 'mask %{y:.1f}%')
                                 + '<extra>' + name + '</extra>'}
    scatter = _plot(
        f'Confidence of the predicted masks ({len(flagged)} of {len(conf)} to check)',
        [_scatter([c for c in conf if not c.get('flag')], 'Looks fine', OK_COLOR),
         _scatter(flagged, 'To check', FLAG_COLOR)],
        {'xaxis': {'title': {'text': 'Uncertain ratio (voxels with probability 0.2–0.8 / mask)'}},
         'yaxis': {'title': {'text': 'Folds disagreement (voxels / mask)' if folds
                             else 'Mask (% of the tomogram)'}},
         'margin': _MARGIN, 'showlegend': True, 'legend': {'orientation': 'h', 'y': 1.12}})
    ordered = sorted(conf, key=lambda c: c.get('fraction') or 0)
    fractions = _plot(
        'Part of each predicted tomogram in its mask',
        [{'type': 'bar', 'x': [c.get('tomo') for c in ordered],
          'y': [100 * (c.get('fraction') or 0) for c in ordered],
          'marker': {'color': [FLAG_COLOR if c.get('flag') else OK_COLOR for c in ordered]},
          'hovertemplate': '%{x}<br>%{y:.1f}% of the tomogram<extra></extra>'}],
        {'xaxis': {'showticklabels': False, 'title': {'text': 'Predicted tomograms (red: to check)'}},
         'yaxis': {'title': {'text': 'Mask (% of the tomogram)'}}, 'margin': _MARGIN})
    return {'kind': 'grid', 'title': f'Predictions — {len(conf)} tomograms',
            'layout': 'cols', 'cells': {'left': scatter, 'right': fractions}}


def build_maskseg_pane(data, action_id, row_cells):
    if action_id == ACTION_OVERALL['id']:
        return build_overall_pane(data)
    if action_id == ACTION_TRAINING_SET['id']:
        return build_training_set_pane(data)
    if action_id == ACTION_PREDICTIONS['id']:
        return build_predictions_pane(data)
    if action_id == ACTION_FOLD['id']:
        key = str((row_cells or {}).get('key') or '')
        if not key.startswith('fold'):
            raise Exception(f'Not a fold row: {key!r}')
        return build_fold_pane(data, int(key[len('fold'):]))
    raise Exception(f'Unknown action {action_id!r}')
