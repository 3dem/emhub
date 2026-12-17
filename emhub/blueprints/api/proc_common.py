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
Helpers shared by the processing modules of the REST API: project managers and
the checks of the folders a user can read or edit.
"""

import os
import time

from flask import current_app as app

from emhub.data.processing import resolve_processing_path, resolve_project_root
from emhub.data.processing.permissions import (can_edit_entry_processing,
                                               can_edit_session_processing)
from emtools.utils import Color, Pretty

from .common import _handle_item


def get_project_manager(**attrs):
    pp = get_processing_project(**attrs)
    session = pp['project']
    pm = getattr(session, 'project', None)
    if pm is None:
        from emwrap.base import ProjectManager
        pm = ProjectManager(session.path)
    return pp, pm


def _resolve_job_type_or_id(pp, attrs):
    """Resolve an existing run id or a new job type from save/launch attrs."""
    run = pp.get('run')
    jobtype = (
        (run.jobtype if run else None)
        or attrs.get('job_type')
        or attrs.get('protocolClassName')
    )
    job_type_or_id = (run.id if run else None) or jobtype
    if not job_type_or_id:
        raise Exception(
            "Missing job type or run id. Provide job_type (or protocolClassName) "
            "for a new job, or run_id for an existing one."
        )
    return job_type_or_id


# ------------------- Readable processing folders ----------------------------
# Paths (root of a processing project, or files) come from the browser.
# Non-managers can only read inside the processing folder of a session or a
# processing entry. Those folders are cached per app, reloaded every
# PROJECT_ROOTS_TTL seconds, or sooner (at most every PROJECT_ROOTS_RETRY
# seconds) when a path is not found, e.g. for a project just created.
PROJECT_ROOTS_TTL = 60


PROJECT_ROOTS_RETRY = 5


def _abs_processing_path(path):
    """ Absolute processing path, as the project pages see it (also when
    the paths are mounted elsewhere, EMHUB_PATH_MAP). """
    path = resolve_processing_path(path) if path else ''
    if path and (path_map := os.environ.get('EMHUB_PATH_MAP')):
        a, b = path_map.split(':')
        path = path.replace(a, b)
    return os.path.abspath(path) if path else None


def _project_roots(reload=False):
    cache = getattr(app, '_project_roots_cache', None)
    now = time.time()
    age = now - cache['time'] if cache else None
    if (cache is None or age > PROJECT_ROOTS_TTL
            or (reload and age > PROJECT_ROOTS_RETRY)):
        roots = set()
        for p in app.dm.get_processing_roots():
            # As stored (resolved) and as the project pages see it
            if path := resolve_processing_path(p):
                roots.add(os.path.abspath(path))
                roots.add(_abs_processing_path(p))
        cache = {'time': now, 'roots': frozenset(roots)}
        app._project_roots_cache = cache
    return cache['roots']


def _in_project_root(path):
    """ True if path (absolute) is a processing root or inside one. """
    def _inside(roots):
        p = path
        while True:
            if p in roots:
                return True
            parent = os.path.dirname(p)
            if parent == p:
                return False
            p = parent

    return _inside(_project_roots()) or _inside(_project_roots(reload=True))


def _readable_root(root):
    """ Resolve the project root given by the browser, if the current user
    can read it: the processing folder of a session or entry (any folder
    for managers). """
    root = resolve_project_root(root)
    if not root:
        raise Exception("Missing project root")
    root = os.path.abspath(root)
    if not (app.user.is_manager or _in_project_root(root)):
        raise Exception(f"Invalid project root: {root}")
    return root


def _readable_file(path):
    """ Absolute path of a file given by the browser, if the current user
    can read it (inside a processing folder, any file for managers). """
    path = str(path or '')
    if '..' in path.replace('\\', '/').split('/'):
        raise Exception(f"Invalid path, '..' is not allowed: {path}")
    full_path = os.path.abspath(path)
    if not (app.user.is_manager or _in_project_root(full_path)):
        raise Exception(f"Invalid path: {path}")
    return full_path


def get_processing_project(**kwargs):
    """ DataManager.get_processing_project, checking that a project given
    by 'path' can be read by the current user. """
    if kwargs.get('path', None):
        kwargs['path'] = _readable_root(kwargs['path'])
    return app.dm.get_processing_project(**kwargs)


def _check_can_edit_processing(root, entry_id=None, session_id=None):
    """ Raise unless the current user may change the processing project at
    root: edit the project of its tomo_processing entry (entry_id, or the
    entries with that processing path) or be an editor it is shared with,
    or the session whose OTF folder it is (session_id).  A path with no
    entry is for managers only. """
    root = os.path.abspath(root)

    if session_id:
        from emhub.data.content.dc_tomo_otf import resolve_tomo_otf_source
        source = resolve_tomo_otf_source(app.dm, app.user, session_id=session_id)
        if not source['path'] or os.path.abspath(source['path']) != root:
            raise Exception('The processing path is not the OTF folder of the session')
        if not source['can_edit']:
            raise Exception('Only the session owner lab, the project editors and '
                            'managers can launch jobs in this project')
        return

    def _root(entry):
        path = resolve_processing_path(entry.extra.get('data', {}).get('processing_path', ''))
        # As the project pages see it, when the paths are mounted elsewhere
        if path and (path_map := os.environ.get('EMHUB_PATH_MAP')):
            a, b = path_map.split(':')
            path = path.replace(a, b)
        return os.path.abspath(path) if path else None

    if entry_id:
        entry = app.dm.get_entry_by(id=int(entry_id))
        entries = [entry] if entry is not None and _root(entry) == root else []
    else:
        entries = [e for e in app.dm.get_entries(condition="type='tomo_processing'")
                   if _root(e) == root]
    if not (any(can_edit_entry_processing(
                    app.user, e, app.dm.get_project_by(id=e.project_id))
                for e in entries)
            or (not entries and app.user.is_manager)):
        raise Exception('Only the project owner, its collaborators, the users '
                        'it is shared with as editors and managers can '
                        'launch jobs in this project')


def _check_can_edit_project(attrs):
    """ Raise unless the current user may change the processing project
    selected in attrs, checking the selectors in the same order as
    DataManager.get_processing_project does (path, entry_id, session_id):
    the session owner lab, the editors of the session or entry project and
    managers (and for an entry, the users it is shared with as editors).
    A path is checked as in _check_can_edit_processing. """
    if 'path' in attrs:
        _check_can_edit_processing(resolve_project_root(attrs['path']))

    elif 'entry_id' in attrs:
        entry = app.dm.get_entry_by(id=int(attrs['entry_id']))
        if entry is None:
            raise Exception(f"Invalid entry id: {attrs['entry_id']}")
        project = app.dm.get_project_by(id=entry.project_id)
        if not can_edit_entry_processing(app.user, entry, project):
            raise Exception('Only the project owner, its collaborators, the '
                            'users it is shared with as editors and managers '
                            'can change this processing project')

    elif 'session_id' in attrs:
        session = app.dm.get_session_by(id=int(attrs['session_id']))
        if session is None:
            raise Exception(f"Invalid session id: {attrs['session_id']}")
        if not can_edit_session_processing(app.user, session):
            raise Exception('Only the session owner lab, the project editors '
                            'and managers can change this processing project')


def handle_workflow(handle_func=None, reload=False, edit=False):
    """ Handle a request on the workflow of a processing project. With edit,
    the current user must be able to change the project. """
    def _handle(**attrs):
        if edit:
            _check_can_edit_project(attrs)
        pp, pm = get_project_manager(**attrs)
        result = None
        if handle_func:
            result = handle_func(pp, pm, **attrs)
        if result is not None:
            return result
        print(f"{Pretty.now()} >>>>>> {Color.warn('Getting workflow from' + pp['project'].path)}", flush=True)
        return pp['project'].get_workflow(
            update=reload, widget=attrs.get('widget', False))
    return _handle_item(_handle, 'workflow')


def _tomo_entries_by_root():
    """ {project root: entry} of the tomo_processing entries. """
    entries = {}
    for e in app.dm.get_entries(condition="type='tomo_processing'"):
        path = e.extra.get('data', {}).get('processing_path', '')
        if path and (root := resolve_project_root(path)):
            entries.setdefault(root, e)
    return entries
