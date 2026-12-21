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
Register content functions related to Sessions
"""
import os
import json
import time


def register_content(dc):

    USERS_VIEWS = ('list', 'labs', 'cards')

    @dc.content
    def users_list(**kwargs):
        """ Users page with three views (argument 'view'):
            list: all users (managers only), labs: list of labs with the
            members of the selected one, cards: one card per lab.
        """
        is_manager = dc.app.user.is_manager
        view = kwargs.get('view') or 'list'
        if view not in USERS_VIEWS:
            view = 'list'
        if view == 'list' and not is_manager:
            view = 'labs'

        # Allow to render a single user (e.g. to refresh its row)
        if user_id := kwargs.get('user_id', None):
            if not is_manager:
                raise Exception('Invalid access: only managers can view the users list.')
            users = [u for u in dc.get_users_list()['users'] if u.id == int(user_id)]
            return {'users': users, 'view': 'list', 'labs': []}

        data = users_labs(**kwargs)
        data['view'] = view
        data['lab_id'] = kwargs.get('lab', '')
        data['users'] = dc.get_users_list()['users'] if is_manager else None
        return data

    @dc.content
    def users_labs(**kwargs):
        """ Labs (PI and active members) of a given application,
        by default the active application with more users. """
        appCode = kwargs.get('application', '').upper()

        def _userjson(u):
            return {'id': u.id, 'name': u.name, 'email': u.email,
                    'username': u.username,
                    'image': dc.user_profile_image(u)}

        apps = sorted(dc.app.dm.get_visible_applications(),
                      key=lambda a: len(a.users), reverse=True)
        active = [a for a in apps if a.is_active] or apps
        if not appCode and active:
            appCode = active[0].code

        labs = []
        if appCode:
            for u in dc.app.dm.get_users():
                if u.is_pi and u.status == 'active' and u.has_application(appCode):
                    members = sorted((m for m in u.get_lab_members()
                                      if m.status == 'active'),
                                     key=lambda m: m.name.lower())
                    labs.append({'pi': _userjson(u),
                                 'members': [_userjson(m) for m in members]})
            labs.sort(key=lambda lab: (-len(lab['members']), lab['pi']['name'].lower()))

        return {
            'labs': labs,
            'applications': [a.json() for a in active if a.is_active],
            'application_code': appCode,
            'view': kwargs.get('view', 'cards'),
            'lab_id': kwargs.get('lab', ''),
        }

    @dc.content
    def users_groups(**kwargs):
        """ Same page as users_list, opening in the Labs cards view. """
        kwargs['view'] = kwargs.get('view') or 'cards'
        return users_list(**kwargs)

    @dc.content
    def user_form(**kwargs):
        user = dc.app.dm.get_user_by(id=kwargs['user_id'])
        user.image = dc.user_profile_image(user)
        data = {'user': user}

        pi_label = None

        # Allow to change pi if it is a manager logged
        if user.is_pi:
            pi_label = 'Self'
        elif user.is_manager:
            pi_label = 'None'
        elif dc.app.user.is_manager:
            data['possible_pis'] = [
                {'id': u.id, 'name': u.name}
                for u in dc.app.dm.get_users() if u.is_pi
            ]
        else:
            pi = user.pi
            pi_label = 'Unknown' if pi is None else pi.name

        data['pi_label'] = pi_label
        data['user_statuses'] = dc.app.dm.User.STATUSES

        # Lab & access panel
        data['lab_members'] = dc.get_lab_members(user)
        data['applications'] = user.get_applications()
        resources = {r.id: r for r in dc.app.dm.get_resources()}
        data['independent_resources'] = [
            {'id': rid, 'name': resources[rid].name, 'color': resources[rid].color}
            for rid in user.independent_resources if rid in resources]
        data['restricted_resources'] = [
            {'id': rid, 'name': resources[rid].name}
            for rid in user.restricted_resources if rid in resources]

        # The password is only used with a local login
        use_ldap = getattr(dc.app, 'use_ldap', False)
        data['use_ldap'] = use_ldap
        data['password_used'] = not use_ldap or user.auth_local

        if dc.app.user.is_manager:
            independent = dc.app.dm.get_config('resources').get('independent', {})
            byname = {r.name.strip(): r for r in resources.values()}
            data['independent_options'] = [
                {'id': byname[name].id, 'name': name, 'mode': mode}
                for name, mode in independent.items() if name in byname]
            # Any active instrument (or one already in the list) can be set
            data['restricted_options'] = sorted(
                ({'id': r.id, 'name': r.name.strip(), 'color': r.color}
                 for r in resources.values()
                 if r.is_active or r.id in user.restricted_resources),
                key=lambda r: r['name'].lower())
            bookings = [b for b in dc.app.dm.get_user_bookings(user.id)
                        if b.owner_id == user.id and b.type == 'booking']
            data['bookings_count'] = len(bookings)
            data['last_booking'] = max((b.start for b in bookings), default=None)
            extra = {k: ('***' if k == 'reset_token' else v)
                     for k, v in (user.extra or {}).items()}
            data['extra_count'] = len(extra)
            data['extra_json'] = json.dumps(extra, indent=2) if extra else ''

        return data

    @dc.content
    def register_user_form(**kwargs):
        dm = dc.app.dm  # shortcut

        return {
            'possible_pis': sorted(({'id': u.id, 'name': u.name}
                                    for u in dm.get_users()
                                    if u.is_pi and u.is_active),
                                   key=lambda pi: pi['name'].lower()),
            'pi_label': None,
            'roles': dm.USER_ROLES,
            'use_ldap': getattr(dc.app, 'use_ldap', False),
            # How the institutional (LDAP) account is named in the dialog
            'ldap_label': dc.app.config.get('LDAP_ACCOUNT_LABEL',
                                            'Institutional account'),
            'is_admin': dc.app.user.is_admin
        }

    @dc.content
    def user_reset_password(**kwargs):
        config = dc.app.config
        return {
            'use_ldap': getattr(dc.app, 'use_ldap', False),
            'ldap_label': config.get('LDAP_ACCOUNT_LABEL', 'Institutional account'),
            # Where to get help with the LDAP password (text, may be empty)
            'ldap_password_help': config.get('LDAP_PASSWORD_HELP', ''),
            'reset_minutes': int(config.get('RESET_PASSWORD_EXPIRES', 1200)) // 60
        }

    def _registration_params(data=None):
        """ Params of 'config:registration' for the form, required ones
        marked with ' *'. Values from 'data' (a request), else the defaults. """
        dm = dc.app.dm
        params = []
        for p in dm.get_config('registration').get('params', []):
            if not p.get('id') or p['id'] in dm.REGISTRATION_KEYS:
                continue
            value = p.get('default', '') if data is None else data.get(p['id'], '')
            p = dict(p, value=value)
            if p.get('required') or p.get('required_if') or p.get('required_unless'):
                p['label'] = p.get('label', p['id']) + ' *'
            params.append(p)
        return params

    @dc.content
    def user_registration(**kwargs):
        """ Public page to request an account (no login). The texts and
        the extra fields come from 'config:registration'. """
        config = dc.app.dm.get_config('registration')
        return {
            'title': config.get('title', 'Request an account'),
            'description': config.get('description', ''),
            'params': _registration_params()
        }

    @dc.content
    def registration_approve_form(**kwargs):
        """ Approve dialog of a pending registration request (managers only):
        the request data to correct, roles and PI of the new user. """
        dm = dc.app.dm
        entry_id = int(kwargs['entry_id'])
        data = dm.get_registration_request(entry_id)
        return {
            'entry_id': entry_id,
            'data': data,
            'params': _registration_params(data),
            # Active PIs, sorted by name (as in register_user_form)
            'possible_pis': sorted(({'id': u.id, 'name': u.name}
                                    for u in dm.get_users()
                                    if u.is_pi and u.is_active),
                                   key=lambda pi: pi['name'].lower()),
            'roles': dm.USER_ROLES
        }

    @dc.content
    def registration_requests(**kwargs):
        """ Registration requests for managers: approve (creates the user)
        or deny them. """
        dm = dc.app.dm
        requests = []
        for e in dm.get_registration_requests():  # managers only
            data = e.extra.get('data', {})
            user_id = data.get('user_id')
            requests.append({
                'id': e.id,
                'date': dm.dt_as_local(e.date),
                'data': data,
                'status': data.get('status', 'pending'),
                'user': dm.get_user_by(id=user_id) if user_id else None,
                'decided_by': e.last_update_user,
                'decided_date': dm.dt_as_local(e.last_update_date)
            })

        # Fields to show: (id, label)
        fields = [(p['id'], p.get('label', p['id']))
                  for p in dm.get_config('registration').get('params', [])
                  if p.get('id') and p['id'] not in dm.REGISTRATION_KEYS
                  and p.get('type') != 'label']

        return {
            'requests': requests,
            'pending_count': sum(r['status'] == 'pending' for r in requests),
            'fields': fields,
            'project': dm.get_registration_project()
        }

    @dc.content
    def user_set_password(**kwargs):
        """ Form for the new password, from the link of the reset email
        (route do_reset_password). Only checks the token, it stays valid
        until the new password is set. """
        token = kwargs.get('token', '')
        user = dc.app.dm.User.verify_reset_password_token(token) if token else None
        if user is not None and getattr(dc.app, 'use_ldap', False) and not user.auth_local:
            user = None  # LDAP accounts have no EMhub password
        return {'token': token if user else '',
                'username': user.username if user else ''}
