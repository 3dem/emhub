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
REST API: projects, entries and pucks.
"""

import copy

import flask_login
from flask import current_app as app

from emhub.utils import send_error

from .common import (_handle_item, api_bp, clean_files, filter_request,
                     fix_dates, handle_project, handle_puck,
                     load_validate_func, notify_entry, save_entry_files)


@api_bp.route('/get_projects', methods=['GET', 'POST'])
@flask_login.login_required
def get_projects():
    return filter_request(app.dm.get_projects)


@api_bp.route('/create_project', methods=['POST'])
@flask_login.login_required
def create_project():
    return handle_project(app.dm.create_project, check=_check_create_project)


@api_bp.route('/update_project', methods=['POST'])
@flask_login.login_required
def update_project():
    return handle_project(app.dm.update_project, check=_check_update_project)


@api_bp.route('/delete_project', methods=['POST'])
@flask_login.login_required
def delete_project():
    return handle_project(app.dm.delete_project, check=_check_delete_project)


# Project fields that only managers can change
PROJECT_MANAGER_FIELDS = ['status', 'user_id', 'creation_user_id']


# Project status that non-managers can use when creating projects
PROJECT_USER_STATUS = ['active', 'inactive', 'special:benchmark']


def _check_create_project(attrs):
    """ Non-managers can create projects (if allowed by config:permissions)
    only for themselves and with a user status, not special projects of the
    facility (e.g. logbooks, inventories or news). """
    user = app.user
    if user.is_manager:
        return
    try:
        can_create = app.dm.user_can_create_projects(user)
    except Exception:  # missing projects permissions in config:permissions
        can_create = False
    if not can_create:
        raise Exception("You do not have permissions to create projects")
    user_id = attrs.get('user_id', None)
    if user_id is not None and str(user_id) != str(user.id):
        raise Exception("Only managers can create projects for other users")
    status = str(attrs.get('status', None) or 'active').strip()
    if status not in PROJECT_USER_STATUS:
        raise Exception(f"Only managers can create projects with "
                        f"status '{status}'")


def _check_update_project(attrs):
    """ Non-managers can only update projects they can edit, and can not
    change the status, owner or creator of the project. """
    user = app.user
    if user.is_manager:
        return
    project = _get_project(attrs['id'])
    if not user.can_edit_project(project):
        raise Exception(f"You do not have permissions to modify "
                        f"project {project.id}")
    for key in PROJECT_MANAGER_FIELDS:
        if key in attrs:
            value = attrs[key]
            value = value.strip() if isinstance(value, str) else value
            if str(value) != str(getattr(project, key)):
                raise Exception(f"Only managers can change the project "
                                f"'{key}'")


def _check_delete_project(attrs):
    """ Non-managers can only delete projects they created (or that were
    created by someone of their lab, if they are the PI). """
    user = app.user
    if user.is_manager:
        return
    project = _get_project(attrs['id'])
    if project.creation_user is None or not user.can_delete_project(project):
        raise Exception(f"You do not have permissions to delete "
                        f"project {project.id}")

# ------------------------------ ENTRIES ---------------------------------
# Permissions for non-managers (managers can do everything):
#  - create: the user can edit the project, or the entry form has
#    'user_create': true in its config (e.g. reports that any user can
#    file in a staff project). Then the entry is always created as the user.
#  - update/delete: the user can edit the entry's project (and the entry is
#    not locked, see DataManager.check_entry_lock).
#  - list: only entries of projects the user is a member of (owner, PI or
#    collaborator) or entries shared with the user (share_table).


def _entry_form_config(entry_type):
    """ Config dict of the form 'entry_form:<entry_type>' ({} if none). """
    form = app.dm.get_form_by(name=f"entry_form:{entry_type}")
    return (form.definition or {}).get('config', {}) if form else {}


def _get_project(project_id):
    project = app.dm.get_project_by(id=int(project_id))
    if project is None:
        raise Exception(f"Invalid project id: {project_id}")
    return project


def _check_edit_project(project, action):
    """ Raise an exception if the current user can not edit the project's
    entries. """
    if not app.user.can_edit_project(project):
        raise Exception(f"You do not have permissions to {action} entries "
                        f"of project {project.id}")


def _get_editable_entry(attrs, delete=False):
    """ Return the entry attrs['id'] if the current user can modify (or
    delete) it, raise an exception otherwise. """
    entry_id = attrs['id']
    entry = app.dm.get_entry_by(id=int(entry_id))
    if entry is None:
        raise Exception(f"Invalid entry id: {entry_id}")
    _check_edit_project(entry.project, 'delete' if delete else 'modify')
    # Moving the entry to another project also requires editing that one
    pid = attrs.get('project_id', None)
    if not delete and pid is not None and int(pid) != entry.project_id:
        _check_edit_project(_get_project(pid), 'modify')
    app.dm.check_entry_lock(entry.id, 'deleted' if delete else 'modified')
    return entry


def _user_in_project(user, p):
    """ True if the user can edit the project or is a member of it (owner,
    PI of the owner or collaborator), also when it is read-only. """
    if user.can_edit_project(p):
        return True
    owner = p.user
    if owner is not None and (user == owner or user == owner.get_pi()):
        return True
    return str(user.id) in p.collaborators_ids


def _entry_shared_with(user, entry):
    """ True if the entry is shared with the user (share_table). """
    data = (entry.extra or {}).get('data', None) or {}
    shared = data.get('share_table', None) or []
    return any(isinstance(r, dict) and r.get('user_email') == user.email
               for r in shared)


def _visible_entries(user, entries):
    """ Non-managers only get entries of projects they are members of or
    that are shared with them. Projects are checked once, not per entry. """
    projects = {}
    # With many projects, load projects and users with one query each,
    # instead of one query per project and owner/PI in the checks (lazy
    # loads). The references keep them in the session (its identity map
    # only holds weak references).
    preloaded = ((app.dm.get_projects(), app.dm.get_users())
                 if len({e.project_id for e in entries}) > 10 else None)

    def _visible(e):
        pid = e.project_id
        if pid not in projects:
            p = app.dm.get_project_by(id=pid) if pid is not None else None
            projects[pid] = p is not None and _user_in_project(user, p)
        return projects[pid] or _entry_shared_with(user, e)

    visible = [e for e in entries if _visible(e)]
    del preloaded
    return visible


@api_bp.route('/get_entries', methods=['GET', 'POST'])
@flask_login.login_required
def get_entries():
    def _get_entries(**kwargs):
        # Filter the model objects before the json/attrs projection, so
        # the result does not depend on the attrs requested
        asJson = kwargs.pop('asJson', False)
        entries = app.dm.get_entries(**kwargs)
        user = app.user
        if not user.is_manager:
            entries = _visible_entries(user, entries)
        return [e.json() for e in entries] if asJson else entries

    return filter_request(_get_entries)


@api_bp.route('/create_entry', methods=['POST'])
@flask_login.login_required
def create_entry():
    def handle(**attrs):
        user = app.user
        project = _get_project(attrs['project_id'])
        if not user.can_edit_project(project):
            if not _entry_form_config(attrs['type']).get('user_create', False):
                _check_edit_project(project, 'create')
            # Entries created by users in projects they can not edit
            # are always created as themselves
            attrs['creation_user_id'] = user.id
        load_validate_func(attrs)
        fix_dates(attrs, 'date')
        entry = app.dm.create_entry(**attrs)
        # A copy of the data: changing the saved dict in place would not be
        # seen as a change, and the names of the files would not be saved
        data = copy.deepcopy(entry.extra['data'])
        save_entry_files(entry, data)
        entry = app.dm.update_entry(id=entry.id, extra={'data': data},
                                    validate=False)
        notify_entry(entry)
        return entry.json()

    return _handle_item(handle, 'entry')


@api_bp.route('/update_entry', methods=['POST'])
@flask_login.login_required
def update_entry():
    def handle(**attrs):
        entry = _get_editable_entry(attrs)
        # The entry type selects the validation: only admins can change it
        # (e.g. to merge entry types in release scripts)
        new_type = attrs.get('type') or entry.type
        if new_type != entry.type and not app.user.is_admin:
            raise Exception("Only admins can change the type of an entry.")
        attrs['type'] = new_type
        validate = attrs.pop('validate', True)
        if validate:
            load_validate_func(attrs)
        fix_dates(attrs, 'date', 'creation_date', 'last_update_date')
        old_data = copy.deepcopy((entry.extra or {}).get('data') or {})
        old_files = set(app.dm.get_entry_files(entry))
        save_entry_files(entry, attrs['extra']['data'])
        entry = app.dm.update_entry(**attrs)
        new_files = set(app.dm.get_entry_files(entry))
        clean_files(old_files - new_files)
        notify_entry(entry, old_data)
        return entry.json()

    return _handle_item(handle, 'entry')


@api_bp.route('/update_entry_extra', methods=['POST'])
@flask_login.login_required
def update_entry_extra():
    def handle(**attrs):
        _get_editable_entry(attrs)
        return app.dm.update_entry_extra(**attrs).json()

    return _handle_item(handle, 'entry')


@api_bp.route('/delete_entry', methods=['POST'])
@flask_login.login_required
def delete_entry():
    def handle(**attrs):
        entry = _get_editable_entry(attrs, delete=True)
        old_files = set(app.dm.get_entry_files(entry))
        entry = app.dm.delete_entry(**attrs)
        clean_files(old_files)
        return entry.json()

    return _handle_item(handle, 'entry')


@api_bp.route('/get_pucks', methods=['GET', 'POST'])
@flask_login.login_required
def get_pucks():
    if not app.dm.check_user_access('pucks'):
        return send_error('Invalid access')

    def _get_pucks(**kwargs):
        # Non-managers only get the pucks assigned to their lab
        asJson = kwargs.pop('asJson', False)
        pucks = [p for p in app.dm.get_pucks(**kwargs) if p.can_view(app.user)]
        return [p.json() for p in pucks] if asJson else pucks

    return filter_request(_get_pucks)


@api_bp.route('/create_puck', methods=['POST'])
@flask_login.login_required
def create_puck():
    return handle_puck(app.dm.create_puck, managerOnly=True)


@api_bp.route('/update_puck', methods=['POST'])
@flask_login.login_required
def update_puck():
    return handle_puck(app.dm.update_puck)


@api_bp.route('/delete_puck', methods=['POST'])
@flask_login.login_required
def delete_puck():
    return handle_puck(app.dm.delete_puck, managerOnly=True)
