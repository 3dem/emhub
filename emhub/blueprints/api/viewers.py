# **************************************************************************
# *
# * Authors:     J.M. De la Rosa Trevin (delarosatrevin@scilifelab.se) [1]
# *              Grigory Sharov (gsharov@mrc-lmb.cam.ac.uk) [2]
# *
# * [1] SciLifeLab, Stockholm University
# * [2] MRC Laboratory of Molecular Biology (MRC-LMB)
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
# * You should have received a copy of the GNU General Public License
# * along with this program; if not, write to the Free Software
# * Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA
# * 02111-1307  USA
# *
# *  All comments concerning this program package may be sent to the
# *  e-mail address 'delarosatrevin@scilifelab.se'
# *
# **************************************************************************

"""
REST API: data of the viewers (tables, panes, volumes) and the jobs created
from them.
"""

import os

import flask_login
from flask import request

from emhub.data.processing import picking_scores, project_file_path
from emhub.data.processing.job_views import (JOB_VIEW_CLASS,
                                             build_job_view_pane,
                                             build_job_view_table)
from emhub.utils import send_json_data

from ..api_viewers import (ApiViewerHelper, action_allowed_for_series,
                           apply_mask_coordinates,
                           build_global_tilt_series_table,
                           build_map_iterations,
                           build_series_star_pane_content,
                           build_tilt_series_grid_pane_content,
                           build_tilt_series_viewer_pane_content,
                           build_tomocoordinates_table,
                           build_tomogram_volume_slider_pane_content,
                           build_volume_output_pane_content,
                           coordinates_mask_sets, pane_coordinates,
                           resolve_row_aligned_stack_path,
                           resolve_row_star_path, resolve_row_tomogram_path,
                           resolve_table_view_type,
                           resolve_table_view_type_hint, row_tomo_mask)
from ..api_viewers_spa import (build_spa_pane_content, build_spa_table,
                               create_classes_subset,
                               resolve_spa_table_view_type)
from ..api_viewers_warp import (build_warp_pane_content,
                                build_warp_population_table,
                                resolve_warp_table_view_type)
from .common import _handle_item, api_bp
from .proc_common import (_check_can_edit_processing, _readable_root,
                          get_processing_project)


@api_bp.route('/get_table_view_data', methods=['POST'])
@flask_login.login_required
def get_table_view_data():
    def _handle(**attrs):
        root = _readable_root(attrs['root'])
        star_path = attrs.get('starPath') or attrs.get('star_path') or attrs.get('outputPath')
        pointer_class = (attrs.get('pointerClass') or attrs.get('pointer_class') or '').replace(' ', '')

        if not star_path:
            raise Exception('Missing starPath / outputPath')

        # Views of a whole job (e.g. CTF plots), not a file
        if pointer_class == JOB_VIEW_CLASS:
            return build_job_view_table(root, star_path)

        full_path = project_file_path(root, star_path)
        if not os.path.exists(full_path):
            raise Exception(f'STAR file not found: {star_path}')

        # Warp/M population: its species volumes
        if resolve_warp_table_view_type(pointer_class, full_path):
            return build_warp_population_table(full_path, root)

        # SPA outputs (Movies, Micrographs)
        if spa_key := resolve_spa_table_view_type(pointer_class, full_path):
            return build_spa_table(full_path, spa_key, root=root)

        type_key = resolve_table_view_type(pointer_class, full_path)
        if type_key == 'tomocoordinates':
            return build_tomocoordinates_table(star_path, root=root)
        if type_key:
            return build_global_tilt_series_table(full_path, type_key, root=root)

        raise Exception(f'Unsupported table view type: {pointer_class or star_path}')

    return _handle_item(_handle, 'tableViewData')


@api_bp.route('/create_tomo_subset', methods=['POST'])
@flask_login.login_required
def create_tomo_subset():
    """ Launch an emw-subset-ts job (emw-subset-particles for a set of
    coordinates / particles) with the given tomograms (subsetItems)
    of a STAR file (starPath), optionally without some of their tilts
    (excludeTilts, {tomoName: [movie indices]}), if the current user may
    change the project (see _check_can_edit_processing). """
    def _handle(**attrs):
        root = _readable_root(attrs['root'])
        _check_can_edit_processing(root, attrs.get('entry_id'), attrs.get('session_id'))
        star_path = attrs.get('starPath') or attrs.get('star_path') or attrs.get('outputPath')
        pointer_class = attrs.get('pointerClass') or attrs.get('pointer_class') or ''
        subset_items = attrs.get('subsetItems') or attrs.get('subset_items') or []
        if not star_path:
            raise Exception('Missing starPath / outputPath for the table source file')
        if not isinstance(subset_items, list):
            raise Exception('subsetItems must be a list')
        return ApiViewerHelper.create_tomo_subset(
            root,
            pointer_class,
            star_path,
            subset_items,
            attrs=attrs,
        )

    return _handle_item(_handle, 'subsetResult')


@api_bp.route('/create_classes_subset', methods=['POST'])
@flask_login.login_required
def create_classes_subset_job():
    """ Launch an emw-subset-classes job with the particles of the given
    classes (subsetItems, class ids) of a 3D classification iteration
    (starPath, its optimiser STAR), if the current user may change the
    project (see _check_can_edit_processing). """
    def _handle(**attrs):
        root = _readable_root(attrs['root'])
        _check_can_edit_processing(root, attrs.get('entry_id'), attrs.get('session_id'))
        star_path = attrs.get('starPath') or attrs.get('outputPath')
        if not star_path:
            raise Exception('Missing starPath / outputPath for the classes file')
        subset_items = attrs.get('subsetItems') or []
        if not isinstance(subset_items, list):
            raise Exception('subsetItems must be a list')
        return create_classes_subset(root, star_path, subset_items)

    return _handle_item(_handle, 'subsetResult')


def _table_view_tomo_coordinates(attrs, root, type_key, row_cells, row_label):
    """ Coordinates of a TomoCoordinates row's tomogram, to show on its
    slices; None for the other tables. """
    if type_key != 'tomocoordinates':
        return None
    from emhub.data.coords3d import load_tomogram_card_coordinates

    output_path = (
        attrs.get('outputPath')
        or attrs.get('path')
        or attrs.get('starPath')
    )
    if not output_path:
        raise Exception('Missing optimisation_set.star output path')
    tomo_name = row_cells.get('tomoName') or row_label
    # The output of an emw-subset-particles job: all the particles of its
    # input, kept and removed
    if (coordinates := apply_mask_coordinates(root, output_path, tomo_name)) is not None:
        return coordinates
    coordinates = load_tomogram_card_coordinates(root, output_path, tomo_name)
    if mask := row_tomo_mask(root, row_cells):
        # In / outside of the tomogram's selection mask (emw-apply-mask)
        coordinates = coordinates_mask_sets(root, coordinates, mask)
    return coordinates


@api_bp.route('/resolve_table_view_pane', methods=['POST'])
@flask_login.login_required
def resolve_table_view_pane():
    def _handle(**attrs):
        root = _readable_root(attrs['root'])
        action_id = attrs.get('actionId') or attrs.get('action_id')
        pointer_class = attrs.get('pointerClass') or attrs.get('pointer_class')
        column_id = attrs.get('columnId') or attrs.get('column_id')
        row = attrs.get('row') or {}
        row_cells = row.get('cells') or {}

        output_path = attrs.get('outputPath') or attrs.get('starPath') or attrs.get('path')
        # Views of a whole job (e.g. CTF plots): outputPath is '<job id>#<view id>'
        if pointer_class == JOB_VIEW_CLASS:
            return build_job_view_pane(root, attrs.get('outputPath'), action_id, row_cells)

        output_full = project_file_path(root, output_path) if output_path else None
        # Warp/M population
        if resolve_warp_table_view_type(pointer_class, output_full):
            return build_warp_pane_content(action_id, root, row_cells)

        # SPA outputs (Movies, Micrographs)
        if spa_key := resolve_spa_table_view_type(pointer_class, output_full):
            return build_spa_pane_content(action_id, root, spa_key, row_cells,
                                          output_path=output_path,
                                          row_label=attrs.get('rowLabel'))

        type_hint_path = resolve_table_view_type_hint(attrs, row_cells)
        # The full path, to detect the type from the file content
        # (e.g. an optimisation_set.star of TomoParticles)
        type_key = resolve_table_view_type(
            pointer_class,
            project_file_path(root, type_hint_path) if type_hint_path else None)
        if not type_key:
            raise Exception(f'Unsupported table view type: {pointer_class or type_hint_path}')

        row_label = (
            attrs.get('rowLabel')
            or attrs.get('rowId')
            or row_cells.get('tomoName')
            or os.path.basename(type_hint_path or '')
        )

        # The coordinates of a template matching job (see picking_scores):
        # the plot of the scores of a tomogram and, beside the tomogram, its
        # score map (a cell the user opens)
        picking = None
        if type_key == 'tomocoordinates' and (
                action_id == 'tomo-view' or action_id in picking_scores.PANE_ACTIONS):
            picking = picking_scores.picking_scores_of(root, output_path)
        if action_id in picking_scores.PANE_ACTIONS:
            if picking is None:
                raise Exception(f'Action {action_id!r} is not supported for {output_path}')
            return picking_scores.build_picking_scores_pane(
                root, picking, action_id, row_cells.get('tomoName') or row_label)

        # Icon actions of the 'TS / Tomogram' column: a grid with the tilt
        # series slices and plots; the tomogram slices as a volume
        if action_id in ('ts-view', 'tomo-view'):
            if not action_allowed_for_series(type_key, action_id, None):
                raise Exception(
                    f'Action {action_id!r} is not supported for {type_key}'
                )
            if action_id == 'tomo-view':
                tomo_rel = resolve_row_tomogram_path(row_cells)
                if not tomo_rel:
                    raise Exception('Missing tomogram path')
                pane = build_tomogram_volume_slider_pane_content(
                    root, tomo_rel, title=f'Tomogram — {row_label}',
                    coordinates=_table_view_tomo_coordinates(
                        attrs, root, type_key, row_cells, row_label),
                    mask=row_tomo_mask(root, row_cells))
                if picking is not None:
                    pane = picking_scores.with_score_map(
                        root, picking, row_cells.get('tomoName') or row_label, pane)
                return pane
            return build_tilt_series_grid_pane_content(
                root, row_cells, resolve_row_star_path(attrs, row_cells), row_label)

        if action_id == 'aligned-slices':
            stack_rel = resolve_row_aligned_stack_path(row_cells, column_id)
            if not stack_rel:
                raise Exception('Missing aligned tilt series stack path')
            if not action_allowed_for_series(type_key, action_id, None):
                raise Exception(
                    f'Action {action_id!r} is not supported for {type_key}'
                )
            # The tilt series viewer, with the alignment of the row's
            # per tilt series STAR when there is one
            return build_tilt_series_viewer_pane_content(
                root,
                resolve_row_star_path(attrs, row_cells),
                stack_rel,
                title=stack_rel,
            )

        if action_id == 'volume-slices':
            tomo_rel = resolve_row_tomogram_path(row_cells, column_id)
            if not tomo_rel:
                raise Exception('Missing tomogram path')
            if not action_allowed_for_series(type_key, action_id, None):
                raise Exception(
                    f'Action {action_id!r} is not supported for {type_key}'
                )
            return build_tomogram_volume_slider_pane_content(
                root,
                tomo_rel,
                title=tomo_rel,
                coordinates=_table_view_tomo_coordinates(
                    attrs, root, type_key, row_cells, row_label),
                mask=row_tomo_mask(root, row_cells),
            )

        star_rel = resolve_row_star_path(attrs, row_cells, column_id)
        if not star_rel:
            raise Exception('Missing star file path')

        return build_series_star_pane_content(
            action_id,
            root,
            star_rel,
            row_label,
            type_key,
        )

    return _handle_item(_handle, 'paneContent')


def _coords3d_output_path(attrs, protocol_id=None):
    output_path = (
        attrs.get('outputPath')
        or attrs.get('output_path')
        or attrs.get('outputName')
        or attrs.get('output_name')
    )
    if output_path:
        # Only outputs inside the project (raise ValueError otherwise)
        project_file_path(attrs['root'], output_path)
        return output_path
    protocol_id = protocol_id or attrs.get('protocolId') or attrs.get('protocol_id')
    if protocol_id:
        output_path = os.path.join(protocol_id, 'optimisation_set.star')
        project_file_path(attrs['root'], output_path)
        return output_path
    raise Exception('Missing outputPath / outputName')


@api_bp.route('/list_coords3d_tomograms', methods=['POST'])
@flask_login.login_required
def list_coords3d_tomograms():
    def _handle(**attrs):
        from emhub.data.coords3d import load_coords3d_tomograms

        root = _readable_root(attrs['root'])
        output_path = _coords3d_output_path(attrs)
        return load_coords3d_tomograms(root, output_path)

    return _handle_item(_handle, 'tomograms')


@api_bp.route('/fetch_coords3d_for_tomogram', methods=['POST'])
@flask_login.login_required
def fetch_coords3d_for_tomogram():
    def _handle(**attrs):
        from emhub.data.coords3d import load_coords3d_for_tomogram

        root = _readable_root(attrs['root'])
        output_path = _coords3d_output_path(attrs)
        tomo_id = attrs.get('tomoId') or attrs.get('tomo_id')
        if not tomo_id:
            raise Exception('Missing tomoId')
        return load_coords3d_for_tomogram(root, output_path, tomo_id)

    return _handle_item(_handle, 'coords3d')


@api_bp.route('/fetch_coords3d_tomogram_slice', methods=['POST'])
@flask_login.login_required
def fetch_coords3d_tomogram_slice():
    def _handle(**attrs):
        from emhub.data.coords3d import load_coords3d_tomogram_slice

        root = _readable_root(attrs['root'])
        output_path = _coords3d_output_path(attrs)
        tomo_id = attrs.get('tomoId') or attrs.get('tomo_id')
        if not tomo_id:
            raise Exception('Missing tomoId')
        slice_index = attrs.get('index')
        if slice_index is None:
            raise Exception('Missing slice index')
        axis = attrs.get('axis', 'z')
        return load_coords3d_tomogram_slice(
            root, output_path, tomo_id, slice_index, axis=axis)

    return _handle_item(_handle, 'slice')


@api_bp.route('/fetch_volume_density', methods=['POST'])
@flask_login.login_required
def fetch_volume_density():
    """ Binned density, histogram and statistics of a volume of a project,
    for the iso-surface view of emflow's VolumeViewer (see
    emhub.data.volume_density). attrs: root, path and, optional, maxVoxels
    and maxSize (longest side). """
    def _handle(**attrs):
        from emhub.data.volume_density import load_volume_density

        root = _readable_root(attrs['root'])
        path = project_file_path(root, attrs['path'])
        if not os.path.exists(path):
            raise Exception(f"Volume not found: {attrs['path']}")
        return load_volume_density(path, attrs.get('maxVoxels'), attrs.get('maxSize'))

    return _handle_item(_handle, 'density')


@api_bp.route('/fetch_tomogram_pane', methods=['POST'])
@flask_login.login_required
def fetch_tomogram_pane():
    """ The VolumeViewer pane of a tomogram of a project, with its mask
    (optional) over the slices: the request of tomogram_pane_source, e.g.
    for the tomograms of a wizard. attrs: root, path, mask, title, and
    (optional) coordinates (a coordinates set) and tomoName: the particles
    of the tomogram, with the sets of its mask (pane_coordinates). """
    def _handle(**attrs):
        root = _readable_root(attrs['root'])
        mask = attrs.get('mask') or None
        if mask and not os.path.exists(project_file_path(root, mask)):
            mask = None
        coordinates = None
        if attrs.get('coordinates') and attrs.get('tomoName'):
            coordinates = pane_coordinates(root, attrs['coordinates'], attrs['tomoName'], mask)
        return build_tomogram_volume_slider_pane_content(
            root, attrs['path'], title=attrs.get('title') or attrs['path'], mask=mask,
            coordinates=coordinates)

    return _handle_item(_handle, 'paneContent')


@api_bp.route('/fetch_coordinates_compare_sets', methods=['POST'])
@flask_login.login_required
def fetch_coordinates_compare_sets():
    """ Sets of the coordinates of a tomogram of an emw-coordinates-compare
    job at a distance, for emflow's VolumeViewer (see
    emhub.data.processing.coordinates_compare).
    attrs: root, job (job id), tomoName, distance and edge (Å). """
    def _handle(**attrs):
        from emhub.data.processing.coordinates_compare import CoordinatesCompare

        root = _readable_root(attrs['root'])
        job_dir = project_file_path(root, attrs['job'])
        if not os.path.isdir(job_dir):
            raise Exception(f"Job folder not found: {attrs['job']}")
        distance = float(attrs['distance'])
        if not distance > 0:
            raise Exception(f'Invalid distance: {distance}')
        cc = CoordinatesCompare(root, job_dir)
        return cc.tomo_sets(attrs['tomoName'], distance,
                            cc.resolve_edge(attrs.get('edge'), distance))

    return _handle_item(_handle, 'coordinates')


@api_bp.route('/create_remove_duplicates', methods=['POST'])
@flask_login.login_required
def create_remove_duplicates():
    """ Launch an emw-subset-particles job without the duplicates (its
    'Remove duplicate / near-edge particles' mode) of the set of an emw-coordinates-compare job (a set compared to itself) at a distance, if
    the current user may change the project (see _check_can_edit_processing).
    attrs: root, job (job id), distance (Å; the job's maximum if empty) and
    edge (Å, the particles near the tomogram edges are also removed). """
    def _handle(**attrs):
        from emhub.data.processing.coordinates_compare import remove_duplicates

        root = _readable_root(attrs['root'])
        _check_can_edit_processing(root, attrs.get('entry_id'), attrs.get('session_id'))
        if not os.path.isdir(project_file_path(root, attrs['job'])):
            raise Exception(f"Job folder not found: {attrs['job']}")
        return remove_duplicates(root, attrs['job'], attrs.get('distance'),
                                 attrs.get('edge'))

    return _handle_item(_handle, 'subsetResult')


@api_bp.route('/create_extract_coordinates', methods=['POST'])
@flask_login.login_required
def create_extract_coordinates():
    """ Launch an emw-extract-coordinates job with the coordinates of a job
    (a template matching job, emw-pytom or emw-pytme, another extraction of
    its score maps or a subset of them) and the values chosen in its
    wizard, if the current user may change the project (see
    _check_can_edit_processing). attrs: root, starPath (the
    optimisation_set.star of the coordinates) and params (false_positives,
    min_score, max_particles, particle_diameter, gpus: what the wizard
    returned; tomo_names: the tomograms it was opened for, when they are
    not all: first their subset is created, then the extraction of it). """
    def _handle(**attrs):
        root = _readable_root(attrs['root'])
        _check_can_edit_processing(root, attrs.get('entry_id'), attrs.get('session_id'))
        star_path = attrs.get('starPath') or attrs.get('outputPath') or ''
        if not os.path.exists(project_file_path(root, star_path)):
            raise Exception(f'Set not found: {star_path}')
        return picking_scores.create_extract_coordinates(
            root, star_path, attrs.get('params') or {})

    return _handle_item(_handle, 'subsetResult')


@api_bp.route('/create_apply_mask', methods=['POST'])
@flask_login.login_required
def create_apply_mask():
    """ Launch an emw-subset-particles job ('Remove by tomogram mask')
    keeping the particles of a
    TomoCoordinates / TomoParticles set in the masks of their tomograms (or
    outside of them), if the current user may change the project (see
    _check_can_edit_processing). attrs: root, starPath (the
    optimisation_set.star) and invert. """
    def _handle(**attrs):
        from emhub.blueprints.api_viewers import create_apply_mask as _create

        root = _readable_root(attrs['root'])
        _check_can_edit_processing(root, attrs.get('entry_id'), attrs.get('session_id'))
        star_path = attrs.get('starPath') or attrs.get('outputPath') or ''
        if not os.path.exists(project_file_path(root, star_path)):
            raise Exception(f'Set not found: {star_path}')
        return _create(root, star_path, invert=str(attrs.get('invert', '')).lower()
                       in ('1', 'true', 'yes'))

    return _handle_item(_handle, 'subsetResult')


@api_bp.route('/create_merged_set', methods=['POST'])
@flask_login.login_required
def create_merged_set():
    """ Launch an emw-merge-sets job with the two sets of an
    emw-coordinates-compare job without their overlapping coordinates at a
    distance, if the current user may change the project (see
    _check_can_edit_processing). attrs: root, job (job id), distance (Å; the
    job's maximum if empty), edge (Å, the particles near the tomogram edges
    are left out) and exclude, the sets left out [{tomoName, column}]
    (column: aMinusB, bMinusA or aAndB). """
    def _handle(**attrs):
        from emhub.data.processing.coordinates_compare import merge_sets

        root = _readable_root(attrs['root'])
        _check_can_edit_processing(root, attrs.get('entry_id'), attrs.get('session_id'))
        if not os.path.isdir(project_file_path(root, attrs['job'])):
            raise Exception(f"Job folder not found: {attrs['job']}")
        exclude = attrs.get('exclude') or []
        if not isinstance(exclude, list):
            raise Exception('exclude must be a list')
        return merge_sets(root, attrs['job'], attrs.get('distance'), exclude,
                          attrs.get('edge'))

    return _handle_item(_handle, 'subsetResult')


@api_bp.route('/fetch_volume_crop', methods=['POST'])
@flask_login.login_required
def fetch_volume_crop():
    """ Full-resolution crop of a section of a volume of a project, for the
    Slices tab of emflow's VolumeViewer (see emhub.data.volume_crop).
    attrs: root, path, axis, index, x0, y0, w, h (section voxels), maxW,
    maxH (pixels) and, optional, levels ([low, high]), sigma (voxels),
    thumbBinning (voxels per pixel of the slice image of the levels), slab
    (slices averaged around the section) and fixedLevels (the levels are
    the grey scale of the whole volume: used as they are). """
    def _handle(**attrs):
        from emhub.data.volume_crop import CropTooLarge, volume_crop

        root = _readable_root(attrs['root'])
        path = project_file_path(root, attrs['path'])
        if not os.path.exists(path):
            raise Exception(f"Volume not found: {attrs['path']}")
        try:
            return volume_crop(
                path, attrs['axis'], attrs['index'],
                float(attrs['x0']), float(attrs['y0']), float(attrs['w']), float(attrs['h']),
                attrs.get('maxW') or 1024, attrs.get('maxH') or 1024,
                levels=attrs.get('levels'), sigma=attrs.get('sigma') or 0,
                thumb_binning=attrs.get('thumbBinning') or 1,
                slab=attrs.get('slab') or 1,
                fixed_levels=bool(attrs.get('fixedLevels')))
        except CropTooLarge as e:
            # Not an error: the viewer keeps the slice image
            return {'skipped': str(e)}

    return _handle_item(_handle, 'crop')


@api_bp.route('/fetch_volume_value', methods=['POST'])
@flask_login.login_required
def fetch_volume_value():
    """ The value of a voxel of a volume of a project, for emflow's
    VolumeViewer (the value under its cross, e.g. the score of a score map;
    see emhub.data.volume_crop.volume_value). attrs: root, path, x, y, z
    (voxels). """
    def _handle(**attrs):
        from emhub.data.volume_crop import volume_value

        root = _readable_root(attrs['root'])
        path = project_file_path(root, attrs['path'])
        if not os.path.exists(path):
            raise Exception(f"Volume not found: {attrs['path']}")
        return {'value': volume_value(path, attrs['x'], attrs['y'], attrs['z'])}

    return _handle_item(_handle, 'voxel')


@api_bp.route('/fetch_map_iterations', methods=['POST'])
@flask_login.login_required
def fetch_map_iterations():
    """ The iterations of a Relion map of a project (its class at every
    iteration of the job, with their resolution, class share and FSC, and
    the density request of each map; see build_map_iterations), for the 3D
    volume tab of emflow's VolumeViewer. attrs: root, path and, optional,
    maxSize (of the density grids, as the map's). None when the map has no
    iterations. """
    def _handle(**attrs):
        from ..api_viewers import build_map_iterations

        root = _readable_root(attrs['root'])
        return build_map_iterations(root, attrs['path'], attrs.get('maxSize'))

    return _handle_item(_handle, 'iterations')


@api_bp.route('/get_volume_viewer', methods=['POST'])
@flask_login.login_required
def get_volume_viewer():
    """ VolumeViewer pane content of a Volume or VolumeMask output of a
    project (see build_volume_output_pane_content), for emflow's volume
    viewer dialog. attrs: root, path and pointerClass. """
    def _handle(**attrs):
        root = _readable_root(attrs['root'])
        return build_volume_output_pane_content(
            root, attrs['path'], attrs.get('pointerClass') or 'Volume')

    return _handle_item(_handle, 'paneContent')


@api_bp.route("/get_classes2d", methods=['POST'])
@flask_login.login_required
def get_classes2d():
    """ Load 2d classification data. """
    kwargs = request.form.to_dict()
    run = get_processing_project(**kwargs)['run']
    classes = run.get_classes2d(iteration=kwargs.get('iteration', None))
    return send_json_data(classes)
