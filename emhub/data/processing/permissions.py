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


def entry_shared_editor(user, entry):
    """ True if the entry is shared with the user as 'editor' in its
    share_table ('view-only' sharing only allows to see it). """
    data = (entry.extra or {}).get('data', None) or {}
    email = (getattr(user, 'email', '') or '').strip().lower()
    return bool(email) and any(
        isinstance(r, dict) and r.get('user_perms') == 'editor'
        and str(r.get('user_email') or '').strip().lower() == email
        for r in data.get('share_table', None) or [])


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
