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
REST API: processing projects (export, creation, Tomo OTF).
"""

import copy
import os
import time

import flask_login
from flask import current_app as app

from emhub.data.processing import absolute_project_path
from emhub.data.processing.permissions import SHARE_PERMS, share_users
from emtools.utils import Path

from .common import _handle_item, api_bp, load_validate_func
from .projects import _get_editable_entry
from .proc_common import _tomo_entries_by_root, handle_workflow


def _tomo_otf_session_for_edit(attrs):
    """ The on-the-fly session of a tomo_processing entry (attrs['entry_id'])
    or of an EMhub session (attrs['session_id']), as its tilt analysis job
    attrs['job_id'] shows it (the latest if not given), if the current user
    may change it (see resolve_tomo_otf_source). """
    from emhub.data.processing.tomo_otf import OtfSession
    from emhub.data.content.dc_tomo_otf import resolve_tomo_otf_source
    source = resolve_tomo_otf_source(app.dm, app.user, **attrs)
    if not source['can_edit']:
        raise Exception('Only the project owner, its collaborators and managers '
                        'can change this selection')
    return OtfSession(source['path'], analysis_job=attrs.get('job_id') or None,
                      thresholds=source['thresholds'])


# What the dashboard records of a subset it made (create_tomo_subset)
_TOMO_OTF_EXPORT_KEYS = ('inputSet', 'selected', 'deselected', 'skipped', 'emptied', 'jobId')


@api_bp.route('/tomo_otf_save_selection', methods=['POST'])
@flask_login.login_required
def tomo_otf_save_selection():
    """ Store the on-the-fly dashboard's selection, in its tilt analysis
    job: deselected tilt series and excluded tilts (movie indices) per tilt
    series, the accepted automatic proposals and the reviewed marks; and,
    if given, the export of a subset made from it (attrs['export'], with
    _TOMO_OTF_EXPORT_KEYS), stamped with the user and the time. """
    def _handle(**attrs):
        session = _tomo_otf_session_for_edit(attrs)
        export = attrs.get('export')
        if export is not None:
            if not isinstance(export, dict) or not export.get('jobId'):
                raise Exception('Invalid export: expected the subset job and what it selected')
            export = {k: export.get(k) for k in _TOMO_OTF_EXPORT_KEYS}
            export.update(created=time.strftime('%Y-%m-%dT%H:%M:%S'), by=app.user.name)
        return session.save_selection(attrs.get('deselected', []),
                                      attrs.get('excludedTilts', {}),
                                      user=app.user.name,
                                      export=export,
                                      proposed_tilts=attrs.get('proposedTilts'),
                                      reviewed=attrs.get('reviewed'))

    return _handle_item(_handle, 'selection')


@api_bp.route('/tomo_otf_save_label', methods=['POST'])
@flask_login.login_required
def tomo_otf_save_label():
    """ Set the label of a tomogram (attrs['name']) of the project of an
    on-the-fly dashboard, with its description, or remove it (an empty
    attrs['label']).  The labels are the project's (OtfSession.labels),
    whatever the tilt analysis job shown.  Returns them all. """
    def _handle(**attrs):
        session = _tomo_otf_session_for_edit(attrs)
        return session.save_label(attrs.get('name'), attrs.get('label'),
                                  attrs.get('description') or '', user=app.user.name)

    return _handle_item(_handle, 'labels')


@api_bp.route('/tomo_otf_save_config', methods=['POST'])
@flask_login.login_required
def tomo_otf_save_config():
    """ Write the on-the-fly dashboard's thresholds (attrs['thresholds'], all
    or some of them, over the saved ones) to the tilt QC configuration file
    of its tilt analysis job (tilt_qc_config.json), overwriting it. """
    def _handle(**attrs):
        session = _tomo_otf_session_for_edit(attrs)
        thresholds = attrs.get('thresholds')
        if not isinstance(thresholds, dict):
            raise Exception('Expected the thresholds to save')
        cfg = session.save_config(thresholds, user=app.user.name)
        return {k: cfg[k] for k in ('path', 'updated', 'updatedBy', 'saved')}

    return _handle_item(_handle, 'config')


@api_bp.route('/tomo_otf_config_files', methods=['POST'])
@flask_login.login_required
def tomo_otf_config_files():
    """ The other tilt QC configuration files of the project
    (OtfSession.config_files()), for the dashboard's Thresholds window to
    offer loading from. """
    def _handle(**attrs):
        from emhub.data.processing.tomo_otf import OtfSession
        from emhub.data.content.dc_tomo_otf import resolve_tomo_otf_source
        source = resolve_tomo_otf_source(app.dm, app.user, **attrs)
        session = OtfSession(source['path'], analysis_job=attrs.get('job_id') or None,
                             thresholds=source['thresholds'])
        return {'files': session.config_files()}

    return _handle_item(_handle, 'config')


@api_bp.route('/tomo_otf_read_config', methods=['POST'])
@flask_login.login_required
def tomo_otf_read_config():
    """ The thresholds of another tilt QC configuration file of the project
    (attrs['path'], one of OtfSession.config_files()), for the dashboard to
    load as unsaved changes. """
    def _handle(**attrs):
        from emhub.data.processing.tomo_otf import OtfSession
        from emhub.data.content.dc_tomo_otf import resolve_tomo_otf_source
        source = resolve_tomo_otf_source(app.dm, app.user, **attrs)
        session = OtfSession(source['path'], analysis_job=attrs.get('job_id') or None,
                             thresholds=source['thresholds'])
        return {'path': attrs.get('path'),
                'thresholds': session.read_config_file(attrs.get('path') or '')}

    return _handle_item(_handle, 'config')


# Acquisition values of a tomo_processing entry (its form: General section)
TOMO_ACQUISITION_KEYS = ('pixel_size', 'voltage', 'spherical_aberration',
                         'amplitude_contrast', 'total_dose')


def _tomo_acquisition(attrs):
    """ The acquisition values given in attrs (only the non-empty ones). """
    return {k: attrs[k] for k in TOMO_ACQUISITION_KEYS
            if attrs.get(k) not in (None, '')}


def _tomo_source_defaults(source_root, attrs):
    """ Values of a project to start a new one from some of its jobs: the
    title and acquisition of its entry (when selected by entry_id) and the
    folder its 'data' link points to (the new project gets the same link). """
    data_link = os.path.join(source_root, 'data')
    defaults = {
        'source_data_path': (os.path.realpath(data_link)
                             if os.path.islink(data_link) else ''),
        'source_title': os.path.basename(source_root),
        'acquisition': {},
    }
    if entry_id := attrs.get('entry_id'):
        entry = app.dm.get_entry_by(id=int(entry_id))
        if entry is not None:
            data = entry.extra.get('data', {})
            defaults['source_title'] = entry.title or defaults['source_title']
            defaults['acquisition'] = _tomo_acquisition(data)
    return defaults


@api_bp.route('/list_share_users', methods=['POST'])
@flask_login.login_required
def list_share_users():
    """ Active users to pick from when sharing a project: only id, name,
    email and lab (see share_users), sorted by name. The logged user is
    left out. Any logged user can list them, as with get_users. """
    def _handle(**attrs):
        return share_users(app.dm, exclude=app.user)

    return _handle_item(_handle, 'users')


def _new_tomo_entry_root(processing_path):
    """ Absolute root of a processing path for a new tomo_processing entry,
    raise if it is empty or another entry has it. """
    if not processing_path:
        raise Exception("Missing 'processing_path'")
    # Absolute or ~ only (also checked by the entry validation), before
    # comparing it with the other projects
    root = absolute_project_path(processing_path, 'Processing path')
    if e := _tomo_entries_by_root().get(root):
        raise Exception(f"There is already a tomo project (entry {e.id}) "
                        f"for '{processing_path}'")
    return root


def _tomo_entry_project_id(attrs):
    """ Project of a new tomo_processing entry: attrs['project_id'] (that
    the user must be able to edit) or the default tomo project of the
    current user (created if needed), as in the processing_tomo_list page. """
    if project_id := attrs.get('project_id'):
        project = app.dm.get_project_by(id=int(project_id))
        if project is None:
            raise Exception(f"Project {project_id} does not exist")
        if not app.user.can_edit_project(project):
            raise Exception(f"You can not add entries to project {project_id}")
        return int(project_id)
    return int(app.dc.get_data('pseudo_projects',
                               entry_type='tomo_processing',
                               project_type='processing_tomo'
                               )['default_project_id'])


@api_bp.route('/check_export_jobs', methods=['POST'])
@flask_login.login_required
def check_export_jobs():
    """ Check if a new project can be created from the jobs run_ids of a
    project (see /api/create_project_from_jobs): returns the jobs they also
    need ('missing') and the ones that did not succeed ('not_succeeded'),
    both empty if it can. Nothing is written. """
    def _check(pp, pm, **attrs):
        run_ids = [Path.rmslash(str(r)) for r in attrs.get('run_ids') or []]
        if not run_ids:
            raise Exception("Missing 'run_ids': select the jobs")
        wf = pm.get_workflow()
        unknown = [r for r in run_ids if not wf.hasJob(r)]
        if unknown:
            raise Exception(f"Unknown jobs: {', '.join(unknown)}")
        # Next to this project, a name that is not used (no folder there and
        # no entry for it, the folder of a project may have been deleted)
        source = Path.rmslash(pp['project'].path)
        taken = _tomo_entries_by_root()
        suggested = f"{source}_jobs"
        n = 2
        while os.path.lexists(suggested) or suggested in taken:
            suggested = f"{source}_jobs{n}"
            n += 1
        return {
            'run_ids': run_ids,
            'missing': pm.getMissingDependencies(run_ids),
            'not_succeeded': [r for r in run_ids
                              if wf.getJob(r)['status'] != 'Succeeded'],
            'source_path': source,
            'suggested_path': suggested,
            **_tomo_source_defaults(source, attrs),
        }

    return handle_workflow(_check)


@api_bp.route('/create_project_from_jobs', methods=['POST'])
@flask_login.login_required
def create_project_from_jobs():
    """ Create a new tomography processing project (a 'tomo_processing'
    entry) from some jobs (run_ids) of a project (selected as in the other
    workflow requests: entry_id, session_id or path). The new project, at
    processing_path (it must not exist, its parent folder must), has links
    to the folders of these jobs, with the same ids, and they are read-only
    there; they can not be changed in this project while the new one uses
    them (see emwrap ProjectManager.exportJobs and /api/release_export).
    The jobs must have succeeded and include all the jobs they need.

    Changing the source project is needed (its jobs are locked), so the
    current user must be able to edit it. The entry (title, description) goes to
    project_id or to the default tomo project of the current user. """
    def _create(pp, pm, **attrs):
        run_ids = attrs.get('run_ids') or []
        if not run_ids:
            raise Exception("Missing 'run_ids': select the jobs")
        processing_path = (attrs.get('processing_path') or '').strip()
        root = _new_tomo_entry_root(processing_path)
        if os.path.lexists(root):
            raise Exception(f"The folder of the new project already exists: "
                            f"{processing_path}")
        project_id = _tomo_entry_project_id(attrs)

        user = app.user.email or app.user.name or str(app.user.id)
        new_pm = pm.exportJobs(run_ids, root, user=user)
        source = {'path': pp['project'].path,
                  'jobs': [j.id for j in new_pm.get_workflow().jobs()]}
        for key in ('entry_id', 'session_id'):
            if attrs.get(key):
                source[key] = int(attrs[key])
        entry_attrs = {
            'type': 'tomo_processing',
            'project_id': project_id,
            'title': attrs.get('title') or os.path.basename(root),
            'description': attrs.get('description') or '',
            'extra': {'data': {
                'processing_path': processing_path,
                'data_path': '',
                'share_table': attrs.get('share_table') or [],
                'source': source,
                **_tomo_acquisition(attrs),
            }}
        }
        try:
            load_validate_func(entry_attrs)
            entry = app.dm.create_entry(**entry_attrs)
        except Exception:
            # Only links are removed (rmtree does not follow them), the
            # exports of the source are released when its jobs are checked
            import shutil
            shutil.rmtree(root, ignore_errors=True)
            raise
        return {'entry': entry.json(),
                'protocols': pp['project'].get_workflow(update=True, widget=True)}

    return handle_workflow(_create, edit=True)


@api_bp.route('/release_export', methods=['POST'])
@flask_login.login_required
def release_export():
    """ Release an export (export_id) of a project: its jobs can be changed
    or deleted again, the other project keeps its links to them (still
    read-only there). Only who can edit the project. """
    def _release(pp, pm, **attrs):
        export_id = attrs.get('export_id')
        if not export_id:
            raise Exception("Missing 'export_id'")
        pm.releaseExport(export_id)
        return {'released': export_id,
                'protocols': pp['project'].get_workflow(update=True, widget=True)}

    return handle_workflow(_release, edit=True)


@api_bp.route('/create_tomo_project', methods=['POST'])
@flask_login.login_required
def create_tomo_project():
    """ Create a tomography processing project: a 'tomo_processing' entry,
    as the 'Tomography Processing' form does. A new processing_path is
    created (its parent must exist) with a 'data' link to data_path; an
    existing one must already be a valid project (readable
    default_pipeline.star) not registered by another entry, and then
    data_path must not be given.

    The entry goes to project_id, or to the default tomo project of the
    current user (created if needed), as in the processing_tomo_list page.
    """
    def _handle(**attrs):
        processing_path = (attrs.get('processing_path') or '').strip()
        _new_tomo_entry_root(processing_path)
        project_id = _tomo_entry_project_id(attrs)

        entry_attrs = {
            'type': 'tomo_processing',
            'project_id': int(project_id),
            'title': attrs.get('title') or '',
            'description': attrs.get('description') or '',
            'extra': {'data': {
                'processing_path': processing_path,
                'data_path': (attrs.get('data_path') or '').strip(),
                'share_table': attrs.get('share_table') or [],
                **_tomo_acquisition(attrs),
            }}
        }
        load_validate_func(entry_attrs)
        return app.dm.create_entry(**entry_attrs).json()

    return _handle_item(_handle, 'entry')


def _editable_tomo_entry(attrs):
    """ The tomo_processing entry attrs['entry_id'], if the current user can
    modify it (as with its form). """
    entry = _get_editable_entry({'id': attrs['entry_id']})
    if entry.type != 'tomo_processing':
        raise Exception(f"Entry {entry.id} is not a tomography project")
    return entry


def _linked_tomo_entry_path(entry, processing_path):
    """ Check the processing path an existing tomo_processing entry is
    changed to (linked to another project): an existing project folder
    (readable default_pipeline.star) that no other entry has. """
    from emhub.data.content.dc_tomo import _check_existing_tomo_project
    root = absolute_project_path(processing_path, 'Processing path')
    if not os.path.exists(root):
        raise Exception(f"Processing path '{processing_path}' does not exist: "
                        f"an existing project can only be linked to the "
                        f"folder of another existing project")
    _check_existing_tomo_project(root)
    other = _tomo_entries_by_root().get(root)
    if other is not None and other.id != entry.id:
        raise Exception(f"There is already a tomo project (entry {other.id}) "
                        f"for '{processing_path}'")
    return processing_path


def _tomo_project_values(entry):
    """ What the tomography project dialog edits of an entry. """
    data = (entry.extra or {}).get('data', None) or {}
    return {
        'entry_id': entry.id,
        'title': entry.title or '',
        'description': entry.description or '',
        'processing_path': data.get('processing_path', ''),
        'data_path': data.get('data_path', ''),
        'share_table': [
            {'user_email': str(r['user_email']).strip(),
             'user_perms': 'editor' if r.get('user_perms') == 'editor' else 'view-only'}
            for r in data.get('share_table', None) or []
            if isinstance(r, dict) and str(r.get('user_email') or '').strip()],
        **_tomo_acquisition(data),
    }


@api_bp.route('/get_tomo_project', methods=['POST'])
@flask_login.login_required
def get_tomo_project():
    """ The values of the tomography project attrs['entry_id'] that
    update_tomo_project changes (see _tomo_project_values), for the users
    who can modify it. """
    def _handle(**attrs):
        return _tomo_project_values(_editable_tomo_entry(attrs))

    return _handle_item(_handle, 'project')


@api_bp.route('/update_tomo_project', methods=['POST'])
@flask_login.login_required
def update_tomo_project():
    """ Update the tomography project attrs['entry_id'], by the users who
    can modify it: its title, description, acquisition values
    (TOMO_ACQUISITION_KEYS, an empty one is removed), share_table (the
    whole list of {user_email, user_perms}) and processing_path, each one
    only if given. A different processing_path links the entry to another
    project: it must be an existing project folder that no other entry has
    (nothing is created or moved). The data path and the rest of the entry
    do not change. Returns the values as get_tomo_project. """
    def _handle(**attrs):
        entry = _editable_tomo_entry(attrs)
        data = copy.deepcopy((entry.extra or {}).get('data', None) or {})
        if 'processing_path' in attrs:
            path = (attrs['processing_path'] or '').strip()
            if not path:
                raise Exception("The processing path can not be empty")
            if path != (data.get('processing_path') or '').strip():
                data['processing_path'] = _linked_tomo_entry_path(entry, path)
        for key in TOMO_ACQUISITION_KEYS:
            if key in attrs:
                value = str(attrs[key] if attrs[key] is not None else '').strip()
                if value:
                    data[key] = value
                else:
                    data.pop(key, None)
        if 'share_table' in attrs:
            if not isinstance(attrs['share_table'], list):
                raise Exception("'share_table' must be a list of "
                                "{user_email, user_perms}")
            rows = {}
            for r in attrs['share_table']:
                if not isinstance(r, dict):
                    raise Exception("Invalid row in 'share_table'")
                email = str(r.get('user_email') or '').strip()
                perms = r.get('user_perms') or 'view-only'
                if not email:
                    continue
                if perms not in SHARE_PERMS:
                    raise Exception(f"Invalid permissions '{perms}' for {email}, "
                                    f"use: {', '.join(SHARE_PERMS)}")
                rows[email.lower()] = {'user_email': email, 'user_perms': perms}
            data['share_table'] = list(rows.values())
        update = {'id': entry.id, 'extra': {'data': data}}
        if 'title' in attrs:
            path = data.get('processing_path', '')
            update['title'] = ((attrs['title'] or '').strip()
                               or os.path.basename(path.rstrip('/')))
        if 'description' in attrs:
            update['description'] = attrs['description'] or ''
        return _tomo_project_values(app.dm.update_entry(**update))

    return _handle_item(_handle, 'project')


@api_bp.route('/tomo_workspaces', methods=['POST'])
@flask_login.login_required
def tomo_workspaces():
    """ Manage the workspaces (groups of tomo_processing entries) of the
    current user: attrs['action'] is create (name, optional entries),
    rename (id, name),
    delete (id) or set_entry (entry_id, workspace_ids).  Returns the
    updated list of workspaces. """
    from emhub.data.content.dc_tomo import (
        TOMO_WORKSPACES_KEY, get_tomo_workspaces, update_tomo_workspaces)

    def _handle(**attrs):
        action = attrs.pop('action', None)
        entry_ids = attrs.get('entries', []) if action == 'create' else []
        if action == 'set_entry':
            entry_ids = [attrs['entry_id']]
        for entry_id in entry_ids:
            entry = app.dm.get_entry_by(id=int(entry_id))
            if entry is None or entry.type != 'tomo_processing':
                raise Exception(f"Tomo project {entry_id} does not exist")
        user = app.dm.get_user_by(id=app.user.id)
        workspaces = update_tomo_workspaces(get_tomo_workspaces(user),
                                            action, **attrs)
        app.dm.update_user(id=user.id,
                           extra={TOMO_WORKSPACES_KEY: workspaces},
                           log_operation=False)
        return workspaces

    return _handle_item(_handle, 'workspaces')
