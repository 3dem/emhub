# **************************************************************************
# *
# * Authors:     J.M. de la Rosa Trevin (delarosatrevin@gmail.com)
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
"""
Who can change a processing project (launch, save or delete jobs...),
used by the API checks and to show the project page read-only.

- The project of a processing entry (e.g. tomo_processing): managers, the
  users who can edit the entry's project (owner, PI, collaborators) and the
  users the entry is shared with as 'editor' (share_table). Users it is
  shared with as 'view-only' can only see it.
- The OTF project of a session: managers, the session owner lab and the
  editors of the session project.
"""


SHARE_PERMS = ('view-only', 'editor')


def share_perms(user, data):
    """ Permissions ('view-only' or 'editor') the share_table of an entry's
    data gives to the user, None if it is not shared with them. Rows are
    matched by the user email, ignoring case and surrounding spaces. """
    email = (getattr(user, 'email', '') or '').strip().lower()
    if not email:
        return None
    perms = None
    for r in (data or {}).get('share_table', None) or []:
        if (isinstance(r, dict)
                and str(r.get('user_email') or '').strip().lower() == email):
            if r.get('user_perms') == 'editor':
                return 'editor'
            perms = 'view-only'
    return perms


def share_users(dm, exclude=None):
    """ The users a project can be shared with, for the pickers: the active
    ones with an email (but exclude, e.g. the logged user), each with only
    id, name, email and lab (the name of its PI, the user itself for a PI),
    sorted by name.

    Sharing matches the emails ignoring the case (share_perms), so accounts
    whose emails differ only in the case are one user to share with: only
    one of them is listed, the one with the lower-case email if any, else
    the oldest (lowest id). """
    byEmail = {}
    skip = (getattr(exclude, 'email', None) or '').strip().lower()
    for u in dm.get_users():
        if u.status != 'active' or not u.email or u == exclude:
            continue
        key = u.email.strip().lower()
        if key == skip:
            continue
        other = byEmail.get(key)
        if other is None or ((u.email != key, u.id) < (other.email != key, other.id)):
            byEmail[key] = u
    users = []
    for u in byEmail.values():
        pi = u.get_pi()
        users.append({'id': u.id, 'name': u.name or '', 'email': u.email,
                      'lab': (pi.name or '') if pi is not None else ''})
    users.sort(key=lambda u: (u['name'] or u['email']).lower())
    return users


def entry_shared_editor(user, entry):
    """ True if the entry is shared with the user as 'editor' in its
    share_table ('view-only' sharing only allows to see it). """
    data = (entry.extra or {}).get('data', None) or {}
    return share_perms(user, data) == 'editor'


def can_edit_entry_processing(user, entry, project=None):
    """ True if the user can change the processing project of the entry
    (project: the entry's project, if already loaded). """
    if user.is_manager:
        return True
    project = project if project is not None else entry.project
    return ((project is not None and user.can_edit_project(project))
            or entry_shared_editor(user, entry))


def can_edit_session_processing(user, session):
    """ True if the user can change the OTF project of the session. """
    project = session.project
    return bool(user.is_manager or user.same_pi(session.owner)
                or (project is not None and user.can_edit_project(project)))
