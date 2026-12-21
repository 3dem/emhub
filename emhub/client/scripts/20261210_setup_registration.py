#!/usr/bin/env python
# **************************************************************************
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
Set up the user registration (public 'Request an account' page):

- form 'config:registration' with an example definition. Edit it later in
  the Forms page: 'title', 'description' (HTML), 'params' (extra fields, dynamic form
  params; 'required': true makes a field mandatory, 'required_if': "<id>"
  / 'required_unless': "<id>" makes it mandatory when that earlier field is
  set / not set, a 'label' param is a section title, enum choices can be
  {"value": ..., "label": ...}) and
  'user_extra' (fields copied into user.extra on approval, e.g.
  {"invoice": {"reference": "invoice_reference",
               "university": ["invoice_university", "university"]}};
  a list takes the first field with a value).
- project with status 'special:registration' that stores the requests as
  entries. The owner is EMHUB_USER, which must be a manager: only managers,
  the owner and the owner's PI can read the requests.

Each new request fires the notification 'registration.requested' (to the
staff by default, see the Notifications page). An existing form or project is kept. Uses EMHUB_SERVER_URL, EMHUB_USER and
EMHUB_PASSWORD (see emhub.client.config).
"""

import sys
from pprint import pprint

from emhub.client import open_client, config

REGISTRATION_STATUS = 'special:registration'
# Roles of a manager (User.is_manager)
MANAGER_ROLES = {'manager', 'admin', 'head'}

EXAMPLE_CONFIG = {
    "title": "Request an account",
    "description": "<p>Fill in this form to request an EMhub account. "
                   "The facility staff reviews the request and you get "
                   "an email when your account is created.</p>",
    "params": [
        {"id": "phone", "label": "Phone"},
        {"id": "institution", "label": "Institution", "required": True},
        {"id": "is_pi", "label": "I am a PI (group leader)", "type": "bool"},
        {"id": "pi_name", "label": "PI (group leader)",
         "required_unless": "is_pi",
         "help": "Name of your PI, if you are not a PI"},
        {"id": "comment", "label": "Comment", "type": "text"}
    ]
}


def main():
    with open_client() as dc:
        forms = dc.request('get_forms', {
            'condition': 'name="config:registration"'}).json()
        if forms:
            print("Form 'config:registration' exists, kept.")
        else:
            r = dc.request('create_form', {'attrs': {
                'name': 'config:registration',
                'definition': EXAMPLE_CONFIG}})
            pprint(r.json())

        projects = dc.request('get_projects', {
            'condition': f'status="{REGISTRATION_STATUS}"'}).json()
        if projects:
            print(f"Project '{REGISTRATION_STATUS}' exists "
                  f"(id {projects[0]['id']}), kept.")
        else:
            users = dc.request('get_users', {
                'condition': f'username="{config.EMHUB_USER}"'}).json()
            # The owner and the owner's PI can read the requests: only a
            # manager may own the project
            if not users:
                sys.exit(f"User '{config.EMHUB_USER}' (EMHUB_USER) not found.")
            if not set(users[0].get('roles') or []) & MANAGER_ROLES:
                sys.exit(f"User '{config.EMHUB_USER}' (EMHUB_USER) is not a "
                         "manager, so it can not own the requests project.")
            r = dc.request('create_project', {'attrs': {
                'status': REGISTRATION_STATUS,
                'title': 'Registration Requests',
                'user_id': users[0]['id'],
                'validate': False,
                'extra': {'user_can_edit': False, 'is_confidential': True,
                          'collaborators_ids': []}}})
            pprint(r.json())


if __name__ == '__main__':
    main()
