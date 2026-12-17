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
""" This module contains functions from the EMhub's REST API.

The REST API allows to operate with the underlying database entities.
There are functions to create, update, delete and retrieve existing elements.

This functions will be the channel between the `DataClient` in the client code
and the server `DataManager`.

"""

import copy
import os
import re
import time
import json
from glob import glob
import datetime as dt
import traceback

import flask
from flask import request
from flask import current_app as app
import flask_login
import jwt

from emtools.datatypes import VOLUME
from emtools.image import Image, Thumbnail
from emtools.utils import Pretty, Color, Path
from emwrap.base.job_form import JobValidationError
from emwrap.base.wizards import Wizards
from emhub.utils import (datetime_from_isoformat, datetime_to_isoformat,
                         send_json_data, send_error)
from emhub.data.data_manager import SqlFilterError, RegistrationError
from emhub.data import workflow_store
from emhub.data.processing.permissions import (can_edit_entry_processing,
                                               can_edit_session_processing)
from emhub.data.processing import (resolve_project_root, resolve_processing_path,
                                   project_file_path, absolute_project_path)
from .api_viewers import *
from .api_viewers_spa import (resolve_spa_table_view_type, build_spa_table,
                              build_spa_pane_content, create_classes_subset)
from emhub.data.processing.job_views import (JOB_VIEW_CLASS, build_job_view_table,
                                              build_job_view_pane)
from .api_viewers_warp import (resolve_warp_table_view_type,
                               build_warp_population_table, build_warp_pane_content)


def _em_image_listing_fields(file_path):
    """Return optional EM image metadata fields for directory listings."""
    if not Path.isEmImage(file_path):
        return {}
    try:
        meta = Image.get_metadata(file_path)
        return meta or {}
    except Exception as e:
        app.logger.debug("Could not read EM image metadata for %s: %s",
                         file_path, e)
        return {}


def _em_image_preview_meta(file_path):
    """Return concise preview metadata for EM image files."""
    if not Path.isEmImage(file_path):
        return {}, None
    try:
        meta = Image.get_metadata(file_path)
    except Exception as e:
        app.logger.debug("Could not read EM image metadata for %s: %s",
                         file_path, e)
        return {}, None
    if not meta:
        return {}, None

    preview_meta = {}
    if meta.get('dataType'):
        preview_meta['dataType'] = meta['dataType']
    if meta.get('info'):
        preview_meta['info'] = meta['info']

    preview_kind = ('volume' if meta.get('dataType') == VOLUME
                    else 'image')
    return preview_meta, preview_kind


api_bp = flask.Blueprint('api', __name__)


def manager_required(func):
    """ Only managers can call this endpoint (use after login_required).
    A plain role check, without database queries. """
    import functools

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        if not app.user.is_manager:
            return send_error("Only managers can do this operation")
        return func(*args, **kwargs)

    return wrapper


# ---------------------------- AUTH  ------------------------------------------

@api_bp.route('/login', methods=['POST'])
def login():
    """ Login a given user in the server.

    Arguments are expected coming in ``request.json``.

    Args:
        username: Username to login.
        password: password to login.

    """
    username = request.json['username']
    password = request.json['password']

    user = app.dm.get_user_by(username=username)
    if user is None or not user.check_password(password):
        return send_error('Invalid username or password')

    flask_login.login_user(user)

    return send_json_data('OK')


@api_bp.route('/logout', methods=['POST'])
@flask_login.login_required
def logout():
    """ Logout previously logged user. """
    flask_login.logout_user()

    return send_json_data('OK')


# ---------------------------- USERS ------------------------------------------

@api_bp.route('/create_user', methods=['POST'])
@flask_login.login_required
def create_user():
    """ Create a new `User` in the system. """
    return handle_user(app.dm.create_user)


def _case_insensitive_logins():
    return not app.config.get('CASE_SENSITIVE_USERNAMES', True)


def _users_with_login(*logins):
    """ Users (any status) whose email or username is one of the given
    values, ignoring the case. """
    logins = {v.strip().lower() for v in logins if v and v.strip()}
    return [u for u in app.dm.get_users()
            if (u.email or '').lower() in logins
            or (u.username or '').lower() in logins]


@api_bp.route('/ldap_lookup_user', methods=['POST'])
@flask_login.login_required
@manager_required
def ldap_lookup_user():
    """ Find the LDAP account of an email (long or short form) or username,
    and the EMhub users already registered with it. """
    try:
        text = request.json['attrs'].get('text', '').strip()
        if not text:
            return send_error("Enter the email first.")
        account = app.ldap_find_user(text)
        logins = [text] + ([account['email'], account['username']]
                           if account else [])
        existing = [{'id': u.id, 'name': u.name, 'username': u.username,
                     'email': u.email, 'status': u.status}
                    for u in _users_with_login(*logins)]
        return send_json_data({'account': account, 'existing': existing})
    except Exception as e:
        return send_error(f"LDAP lookup failed: {e}")


@api_bp.route('/register_user', methods=['POST'])
@flask_login.login_required
@manager_required
def register_user():
    """ Register a new active user. With LDAP, the user signs in with the
    LDAP account (the username is taken from the directory) unless
    'auth_local' is set; local users sign in with the EMhub password (if
    not given, they set it from the link in the registration email). """
    # Plain error messages (no traceback), shown as they are in the dialog
    try:
        return send_json_data({'user': _register_user(request.json['attrs']).json()})
    except Exception as e:
        app.logger.error(f"register_user: {e}")
        return send_error(str(e))


def _register_user(attrs, extra=None):
    """ Create the user of register_user (see there) and send the
    'account.registered' notification. 'extra' is the initial user.extra
    (e.g. from an approved registration request). """
    email = attrs['email'].strip()
    username = (attrs.get('username') or '').strip()
    auth_local = bool(attrs.get('auth_local')) or not app.use_ldap
    password = attrs.get('password') or ''
    extra = dict(extra or {})

    if not email:
        raise Exception("Enter the email of the user.")

    if 'admin' in (attrs.get('roles') or []) and not app.user.is_admin:
        raise Exception("Only admins can give the 'admin' role.")

    if not auth_local:
        account = app.ldap_find_user(email)
        if account is None:
            raise Exception(f"No LDAP account with email '{email}'. "
                            f"Check the email, or use a local login.")
        username = account['username']
        password = ''
    else:
        username = username or email
        if app.use_ldap:
            extra['auth_local'] = True

    if _case_insensitive_logins():
        email, username = email.lower(), username.lower()

    if re.search(r'\s', password):
        raise Exception("The password can not contain spaces.")

    if existing := _users_with_login(email, username):
        u = existing[0]
        raise Exception(f"User '{u.name}' (id={u.id}, {u.status}) is "
                        f"already registered with this email or "
                        f"username.")

    user = app.dm.create_user(
        username=username,
        email=email,
        phone=(attrs.get('phone') or '').strip(),
        password=password or os.urandom(24).hex(),
        name=attrs['name'].strip(),
        roles=attrs['roles'],
        pi_id=attrs['pi_id'],
        status='active',
        extra=extra
    )

    app.notify('account.registered', user=user,
               password_set=bool(password))
    return user


# ---------------------------- REGISTRATION -----------------------------------

@api_bp.route('/create_registration_request', methods=['POST'])
def create_registration_request():
    """ Request an account from the public registration page (no login).

    Only stores the request, see `DataManager.create_registration_request`,
    and sends the 'registration.requested' notification. The answer has no
    traceback, only a message for the person.
    """
    try:
        entry = app.dm.create_registration_request(**request.json['attrs'])
    except RegistrationError as e:
        return send_error(str(e))
    except Exception:
        app.logger.error(f"create_registration_request: {traceback.format_exc()}")
        return send_error("The request could not be sent. "
                          "Please contact the facility.")

    # Same answer when the email has an account or a pending request
    # (entry is None), only a new request notifies the staff
    if entry is not None:
        app.notify('registration.requested', entry=entry)
    return send_json_data({'request': 'OK'})


@api_bp.route('/approve_registration_request', methods=['POST'])
@flask_login.login_required
@manager_required
def approve_registration_request():
    """ Create the user of a pending registration request, as register_user
    does for a local login, with the user.extra from 'user_extra' of
    config:registration. Optional 'data': the form values as the manager
    corrected them in the approve dialog. """
    def approve(**attrs):
        data, extra = app.dm.get_registration_approval(attrs['id'],
                                                       attrs.get('data'))
        roles = attrs.get('roles') or ['user']
        if invalid := set(roles) - set(app.dm.USER_ROLES):
            raise Exception(f"Invalid roles: {', '.join(sorted(invalid))}")
        pi_id = attrs.get('pi_id') or None
        if pi_id is not None:
            pi = app.dm.get_user_by(id=int(pi_id))
            if pi is None or not pi.is_pi:
                raise Exception(f"Invalid PI: {pi_id}")
        # Only one approval: the users' unique email (from this request)
        # refuses a second account, so no second mail either
        user = _register_user({'name': data['name'],
                               'email': data['email'],
                               'phone': str(data.get('phone', '')),
                               'auth_local': True,
                               'roles': roles,
                               'pi_id': pi_id},
                              extra=extra)
        app.dm.approve_registration_request(id=attrs['id'], user_id=user.id,
                                            data=data)
        return user.json()

    return _handle_item(approve, 'user')


@api_bp.route('/deny_registration_request', methods=['POST'])
@flask_login.login_required
@manager_required
def deny_registration_request():
    """ Deny a registration request (no mail is sent). """
    def deny(**attrs):
        return app.dm.deny_registration_request(**attrs).json()

    return _handle_item(deny, 'entry')


@api_bp.route('/update_user', methods=['POST'])
@flask_login.login_required
def update_user():
    """ Update a given `User` in the system. """
    return handle_user(app.dm.update_user)


@api_bp.route('/delete_user', methods=['POST'])
@flask_login.login_required
@manager_required
def delete_user():
    """ Delete a `User` from the system. """
    return handle_user(app.dm.delete_user)


@api_bp.route('/update_user_form', methods=['POST'])
@flask_login.login_required
def update_user_form():
    try:
        f = request.form
        is_manager = app.user.is_manager

        # Check before saving the profile image below, it would
        # overwrite the image of another user
        if not is_manager and f['user-id'] != str(app.user.id):
            return send_error("Only 'managers' can update other users.")

        attrs = {'id': f['user-id'],
                 'name': f['user-name'],
                 'phone': f['user-phone']
                 }

        # Status, roles and PI are only editable by managers (the fields
        # are disabled for others, and disabled fields are not sent)
        if 'user-status-select' in f and is_manager:
            attrs['status'] = f['user-status-select']

        # Unchecked checkboxes are not sent: 'user-roles-field' tells that the
        # roles were rendered, so all of them can be cleared
        roles = [v.replace('role-', '') for v in f if v.startswith('role-')]
        if is_manager and (roles or 'user-roles-field' in f):
            attrs['roles'] = roles

        if 'user-pi-select' in f and is_manager:
            try:
                pi_id = int(f['user-pi-select'])
            except:
                pi_id = None

            attrs['pi_id'] = pi_id
            # TODO: Validate if a user is not longer PI
            # check that there are not other users referencing this one as pi
            # still this will not be a very common case

        # Only managers can set the independent resources. An empty value
        # means that all of them were unselected
        if 'user-indepent-resources' in f and is_manager:
            def _val(v):
                try:
                    return int(v)
                except:
                    return None
            independent_resources = f['user-indepent-resources']
            attrs['extra'] = {
                'independent_resources': [_val(v) for v in independent_resources.split(',') if _val(v)]
            }

        # Only managers can restrict the instruments a user can book.
        # An empty value removes the restriction
        if 'user-restricted-resources' in f and is_manager:
            def _rid(v):
                try:
                    return int(v)
                except ValueError:
                    return None
            restricted = [_rid(v) for v in f['user-restricted-resources'].split(',')]
            attrs.setdefault('extra', {})['restricted_resources'] = [
                v for v in restricted if v]

        # Only admins can change the local authentication flag. An unchecked
        # checkbox is not sent, so the hidden field tells us it was rendered
        if 'user-auth-local-field' in f and app.user.is_admin:
            attrs.setdefault('extra', {})['auth_local'] = 'user-auth-local' in f

        password = f['user-password'].strip()
        if password:
            attrs['password'] = password

        if 'user-profile-image' in request.files:
            profile_image = request.files['user-profile-image']

            if profile_image.filename:
                _, ext = os.path.splitext(profile_image.filename)

                if ext.lstrip(".").upper() not in app.config["ALLOWED_IMAGE_EXTENSIONS"]:
                    return send_error("Image format %s is not allowed!" % ext.upper())
                else:
                    image_name = 'profile-image-%06d%s' % (int(f['user-id']), ext)
                    image_path = os.path.join(app.config['USER_IMAGES'], image_name)
                    profile_image.save(image_path)
                    attrs['profile_image'] = image_name

        app.dm.update_user(**attrs)

        return send_json_data({'user': attrs})

    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        error = {
            'message': str(e),
            'body': tb
        }
        return send_error('ERROR from Server: %s' % tb)


@api_bp.route('/get_users', methods=['POST'])
@flask_login.login_required
def get_users():
    return filter_request(app.dm.get_users)


# ---------------------------- APPLICATIONS -----------------------------------

@api_bp.route('/create_template', methods=['POST'])
@flask_login.login_required
@manager_required
def create_template():
    """ Create a new `Template`. """
    return handle_template(app.dm.create_template)


@api_bp.route('/get_templates', methods=['POST'])
@flask_login.login_required
def get_templates():
    """ Get a list of all existing templates. """
    return filter_request(app.dm.get_templates)


@api_bp.route('/update_template', methods=['POST'])
@flask_login.login_required
@manager_required
def update_template():
    """ Update an existing `Template`. """
    return handle_template(app.dm.update_template)


@api_bp.route('/delete_template', methods=['POST'])
@flask_login.login_required
@manager_required
def delete_template():
    """ Delete a given `Template`. """
    return handle_template(app.dm.delete_template)


@api_bp.route('/create_application', methods=['POST'])
@flask_login.login_required
@manager_required
def create_application():
    """ Create an `Application`. """
    return handle_application(app.dm.create_application)


@api_bp.route('/get_applications', methods=['POST'])
@flask_login.login_required
def get_applications():
    """ Get all applications. """
    return filter_request(app.dm.get_applications)


@api_bp.route('/update_application', methods=['POST'])
@flask_login.login_required
def update_application():
    """ Update an existing `Application`. Managers can change everything,
    the representative of the application only its PI list and the users
    with access. """
    def _update(**attrs):
        user = app.user
        if not user.is_manager:
            a = app.dm.get_application_by(id=int(attrs['id']))
            if a is None or a.representative_id != user.id:
                raise Exception("Only managers or the application "
                                "representative can update it")
            access = (attrs.get('extra') or {}).get('access', None)
            attrs = {k: v for k, v in attrs.items()
                     if k in ('id', 'pi_to_add', 'pi_to_remove')}
            if access is not None:
                attrs['extra'] = {'access': access}
        return app.dm.update_application(**attrs)

    return handle_application(_update)


@api_bp.route('/delete_application', methods=['POST'])
@flask_login.login_required
@manager_required
def delete_application():
    """ Delete an `Application`. """
    return handle_application(app.dm.delete_application)


# NOTE: '/import_application' used to live here. It imported an
# Application from the SciLifeLab Order Portal via app.sll_pm and was
# entirely SLL-specific (and unguarded - it would AttributeError on any
# instance without SLL_PORTAL_API configured). Moved to
# emhub-sll-cryoem/api.py's extend_api() on 2026-09-22, alongside
# PortalManager itself. See that repo's README.rst, section 6.


# ---------------------------- RESOURCES ---------------------------------------

@api_bp.route('/get_resources', methods=['POST'])
@flask_login.login_required
def get_resources():
    """ Retrieve existing resources. """
    return filter_request(app.dm.get_resources)


@api_bp.route('/create_resource', methods=['POST'])
@flask_login.login_required
@manager_required
def create_resource():
    """ Create a new `Resource`. """
    return handle_resource(app.dm.create_resource)


@api_bp.route('/update_resource', methods=['POST'])
@flask_login.login_required
@manager_required
def update_resource():
    """ Update a given `Resource`. """
    return handle_resource(app.dm.update_resource)


@api_bp.route('/delete_resource', methods=['POST'])
@flask_login.login_required
@manager_required
def delete_resource():
    """ Delete a `Resource`. """
    return handle_resource(app.dm.delete_resource)


@api_bp.route('/update_resource_categories', methods=['POST'])
@flask_login.login_required
@manager_required
def update_resource_categories():
    """ Store the ordered categories of the resources ('categories': list of
    {id, label, icon, resources}) in config:resources. """
    from emhub.data.resource_categories import save_categories

    def _update(**attrs):
        return save_categories(app.dm, attrs['categories'])

    return _handle_item(_update, 'categories')


@api_bp.route('/update_resource_dashboards', methods=['POST'])
@flask_login.login_required
@manager_required
def update_resource_dashboards():
    """ Store the ordered dashboards ('dashboards': list of {id, name, roles,
    instruments, status}, resource ids in display order) in config:resources. """
    from emhub.data.resource_dashboards import save_dashboards

    def _update(**attrs):
        return save_dashboards(app.dm, attrs['dashboards'])

    return _handle_item(_update, 'dashboards')


@api_bp.route('/update_labs_settings', methods=['POST'])
@flask_login.login_required
def update_labs_settings():
    """ Store the edited labs settings ('labs': list of {id, group, center,
    color, data_path, accounts}) in config:sessions, config:reports and
    config:computing (admin only). With 'dry_run', only return the changes. """
    from emhub.data.content.dc_labs import save_labs

    if not app.user.is_admin:
        return send_error("Only admins can change the labs settings")

    attrs = (request.json or {}).get('attrs') or {}
    try:
        changes = save_labs(app.dm, attrs.get('labs') or [],
                            dry_run=bool(attrs.get('dry_run')))
    except ValueError as e:  # validation errors, shown to the admin
        return send_error(str(e))
    except Exception as e:
        print(f"ERROR from Server: {e}. Traceback: {traceback.format_exc()}")
        return send_error(f"ERROR from Server: {e}")
    return send_json_data({'changes': changes})


# ---------------------------- BOOKINGS ---------------------------------------
@api_bp.route('/create_booking', methods=['POST'])
@flask_login.login_required
def create_booking():
    """ Create a new `Booking`. """
    def create(**attrs):
        check_min = request.json.get('check_min_booking', True)
        check_max = request.json.get('check_max_booking', True)
        return app.dm.create_booking(check_min_booking=check_min,
                                     check_max_booking=check_max,
                                     **attrs)

    return handle_booking('bookings_created', create)


@api_bp.route('/get_bookings', methods=['POST'])
@flask_login.login_required
def get_bookings():
    """ Retrieve existing bookings. """
    return filter_request(app.dm.get_bookings)


# Shortcut method to get a range of bookings, used by the Calendar
@api_bp.route('/get_bookings_range', methods=['POST'])
@flask_login.login_required
def get_bookings_range():
    """ Retrieve booking within a given time range.

    Args:
        start (str): Starting date (format "YYYY-MM-DD").
        end (str): Ending date (format "YYYY-MM-DD").
        func: Function used to process the booking, by default 'to_event'
    """
    d = dict(request.get_json(silent=True) or request.form)
    bookings = app.dm.get_bookings_range(
        datetime_from_isoformat(d['start']),
        datetime_from_isoformat(d['end'])
    )
    funcName = d.get('func', 'to_event')
    if funcName == 'to_event':
        func = app.dc.booking_to_event
    elif funcName == 'to_json':
        def to_json(b):
            return b.json()
        func = to_json
    else:
        raise Exception(f"Unknown function {funcName}")

    return send_json_data([func(b) for b in bookings])


@api_bp.route('/update_booking', methods=['POST'])
@flask_login.login_required
def update_booking():
    """ Update an existing `Booking`. """
    return handle_booking('bookings_updated', app.dm.update_booking)


@api_bp.route('/delete_booking', methods=['POST'])
@flask_login.login_required
def delete_booking():
    """ Delete an existing `Booking`. """
    # When deleting we don't need to send all info back, just ID
    def _transform(b):
        return {'id': b.id}

    return handle_booking('bookings_deleted', app.dm.delete_booking,
                          booking_transform=_transform)


# ---------------------------- SESSIONS ---------------------------------------

@api_bp.route('/get_sessions', methods=['POST'])
@flask_login.login_required
def get_sessions():
    return filter_request(app.dm.get_sessions)


@api_bp.route('/get_sessions_range', methods=['POST'])
@flask_login.login_required
def get_sessions_range():
    """ Retrieve sessions within a given time range.

    Args:
        start (str): Starting date (format "YYYY-MM-DD").
        end (str): Ending date (format "YYYY-MM-DD").
    """
    d = dict(request.get_json(silent=True) or request.form)
    sessions = app.dm.get_sessions_range(
        datetime_from_isoformat(d['start']),
        datetime_from_isoformat(d['end'])
    )
    return send_json_data([s.json() for s in sessions])


@api_bp.route('/poll_sessions', methods=['POST'])
@flask_login.login_required
def poll_sessions():
    # FIXME: this function is very old (used in SLL) and
    # FIXME: needs to be updated
    session_folders = app.dm.get_session_folders()

    def _user(u):
        if not u:
            return {}
        else:
            return {'name': u.name,
                    'email': u.email
                    }

    while True:
        sessions = app.dm.get_sessions(condition='status=="pending"')
        if sessions:
            data = []
            for s in sessions:
                b = s.booking
                e = app.dc.booking_to_event(b)
                data.append({
                    'id': s.id,
                    'name': s.name,
                    'booking_id': s.booking_id,
                    'start': datetime_to_isoformat(s.start),
                    'user': _user(b.owner),
                    'pi': _user(b.owner.get_pi()),
                    'operator': _user(b.operator),
                    'folder': session_folders[s.name[:3]],
                    'title': e['title']
                 })
            return send_json_data(data)
        time.sleep(10)


@api_bp.route('/poll_active_sessions', methods=['POST'])
@flask_login.login_required
def poll_active_sessions():
    d = dict(request.get_json(silent=True) or request.form)
    last_id = int(d['attrs'].get('last_id', 0))
    sleep = int(d['attrs'].get('sleep', 5))
    tries = int(d['attrs'].get('tries', 5))

    def _active(s):
        return s.status == 'active' and s.id > last_id

    while tries:
        dm = app.dm  # DataManager(app.instance_path, user=app.user)
        sessions = dm.get_sessions() #condition='status=="active"')
        data = [s.json() for s in sessions if _active(s)]

        if data:
            return send_json_data(data)
        time.sleep(sleep)
        tries -= 1
        dm.commit()

    return send_json_data([])


@api_bp.route('/create_session', methods=['POST'])
@flask_login.login_required
def create_session():
    """ Managers, or users of the booking owner's lab or editors of the
    booking project (as in the Create Session form). Non-managers own the
    sessions they create; managers can set any owner. The project/sample
    must be of the owner's lab (DataManager.check_create_session). """
    def _create(**attrs):
        app.dm.check_create_session(attrs)
        return app.dm.create_session(**attrs)

    return handle_session(_create)


@api_bp.route('/update_session', methods=['POST'])
@flask_login.login_required
@manager_required
def update_session():
    return handle_session(app.dm.update_session)


@api_bp.route('/delete_session', methods=['POST'])
@flask_login.login_required
@manager_required
def delete_session():
    return handle_session(app.dm.delete_session)


@api_bp.route('/load_session', methods=['POST'])
@flask_login.login_required
@manager_required
def load_session():
    return handle_session(app.dm.load_session)


@api_bp.route('/clear_session_data', methods=['POST'])
@flask_login.login_required
@manager_required
def clear_session_data():
    return handle_session(app.dm.clear_session_data)


@api_bp.route('/get_session_data', methods=['POST'])
@flask_login.login_required
def get_session_data():
    """ Return some information related to session (e.g CTF values, etc). """
    def handle(session, **attrs):
        return app.dc.get_session_data(session, **attrs)

    return handle_session_data(handle, mode="r")


@api_bp.route('/update_session_extra', methods=['POST'])
def update_session_extra():
    """ Update only certain elements from the extra property. """
    def handle(**attrs):
        token = attrs.pop('token')
        worker = validate_worker_token(token)
        return app.dm.update_session_extra(**attrs)

    return handle_session(handle)


@api_bp.route('/get_session_users', methods=['POST'])
@flask_login.login_required
def get_session_users():

    def _user(u):
        return {'id': u.id, 'name': u.name, 'email': u.email} if u else {}

    def _session_users(**attrs):
        session = app.dm.get_session_by(id=attrs['id'])
        b = session.booking
        # Session owner (may differ from the booking owner), its lab
        # group is used for the data folders
        owner = session.owner
        users = {
            'owner': _user(owner),
            'operator': _user(b.operator),
            'creator': _user(b.creator),
            'group': app.dm.get_user_group(owner)
        }
        if owner and owner.get_pi():
            users['pi'] = _user(owner.get_pi())

        return users

    return _handle_item(_session_users, 'session_users')


@api_bp.route('/set_frames', methods=['POST'])
@flask_login.login_required
def set_frames():
    """ Update only certain elements from the extra property. """
    d = dict(request.get_json(silent=True) or request.form)

    microscope = d['microscope']
    frames = d['frames']

    return send_json_data({'OK': True})


@api_bp.route('/get_frames', methods=['POST'])
@flask_login.login_required
def get_frames():
    """ Update only certain elements from the extra property. """
    d = dict(request.get_json(silent=True) or request.form)

    frames = app.dm.get_frames(d['microscope'])
    return send_json_data({'frames': frames})


def _loadFileLines(fn):
    result = ''
    if os.path.exists(fn):
        with open(fn) as f:
            lines = f.readlines()
            o = len(lines) - 2000
            if o > 0:
                result = ''.join(lines[:1000])
                result += f'\n=============== OMITTED {o} LINES ============\n\n'
                result += ''.join(lines[-1000:])
            else:
                result = ''.join(lines)

    return result


@api_bp.route('/get_session_run', methods=['POST'])
@flask_login.login_required
def get_session_run():
    """
    This method will retrieve a run instance.
    Processing project can be loaded from a session_id
    or an entry_id
    """
    def _get_run(**attrs):
        pp, pm = get_project_manager(**attrs)
        # No 'run' without run_id, e.g. the form of a job type (job_type)
        run = pp.get('run')
        if run is None and not attrs.get('job_type'):
            raise Exception(f"Job not found: {attrs.get('run_id')}")
        jobtype = run.jobtype if run else attrs['job_type']
        outputs = attrs.get('output', ['json'])
        results = {}

        if 'json' in outputs:
            results['json'] = {'values': run.getValues(),
                               'info': run.getInfo()}
            results['json'].update(run.getInputsOutputs())

        if 'stdout' in outputs:
            results['stdout'] = _loadFileLines(run.getStdOut())

        if 'stderr' in outputs:
            results['stderr'] = _loadFileLines(run.getStdError())

        if 'joblog' in outputs:  # scheduling and cluster submission
            results['joblog'] = _loadFileLines(run.join('job.log'))

        if 'form' in outputs:
            values = run.values if run else None
            # Pass runId so get_form_definition can read job.star when there
            # is no JSON form and jobValues was not provided (params are
            # per-run, keyed by folder id, not by job type alone).
            run_id = run.id if run else attrs.get('run_id')
            results['form'] = pp['project'].get_form_definition(
                jobtype,
                jobValues=values,
                runId=run_id,
            )

        return results

    return _handle_item(_get_run, 'run')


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


def _dir_listing(full_path, path, skip_hidden=False, max_entries=None):
    """ Entries of the folder full_path for the file browser (path is the
    folder path given by the browser, joined to the entry names). """
    items = []
    for fn in os.listdir(full_path):
        if skip_hidden and fn.startswith('.'):
            continue
        fn_path = os.path.join(full_path, fn)
        item = {
            'name': fn,
            'path': os.path.join(path, fn),
            'isDir': False,
            'size': 0,
            'mime': None
        }
        if os.path.exists(fn_path):
            if os.path.isdir(fn_path):
                item['isDir'] = True
            else:
                item['size'] = os.path.getsize(fn_path)
                if Path.isText(fn):
                    item['mime'] = "text"
                item.update(_em_image_listing_fields(fn_path))
        items.append(item)
        if max_entries and len(items) >= max_entries:
            break
    return items


@api_bp.route('/list_project_dir', methods=['POST'])
@flask_login.login_required
def list_project_dir():
    def _handle(**attrs):
        root = _readable_root(attrs['root'])
        path = attrs['path']
        return _dir_listing(project_file_path(root, path), path)

    return _handle_item(_handle, 'items')


def _file_preview(full_path, path):
    """ Preview of the file full_path for the file browser (path is the
    name shown). """
    s = os.stat(full_path)

    info = {
        "kind": "none",
        "mime": "text/plain",
        "meta": {
            "name": path,
            "size": Pretty.size(s.st_size),
            "modified": Pretty.modified(full_path)
        },
        "truncated": False,
        "note": "Cannot preview this file type."
    }
    try:

        if Path.isText(path):
            with open(full_path) as f:
                info.update({
                    'text': f.read(),
                    'mime': "text/plain",
                    'kind': "text"
                })
        elif Path.isImage(path) or Path.isEmImage(path):
            preview_meta, preview_kind = _em_image_preview_meta(full_path)
            info['meta'].update(preview_meta)
            info.update({
                "mime": "image/png",
                "kind": preview_kind or "image",
                "source": {
                    "sourceType": "base64",
                    "dataBase64": Thumbnail.Preview(full_path)
                }
            })
    except Exception as e:
        app.logger.error(f"Error generating preview for {full_path}: {e}")
        info.update({
            "note": "ERROR: %s" % traceback.format_exc(),
            "error": str(e)
        })

    return info


@api_bp.route('/get_file_preview', methods=['POST'])
@flask_login.login_required
def get_file_preview():
    def _handle(**attrs):
        root = _readable_root(attrs['root'])
        path = attrs['path']
        return _file_preview(project_file_path(root, path), path)

    return _handle_item(_handle, 'preview')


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
_TOMO_OTF_EXPORT_KEYS = ('inputSet', 'selected', 'deselected', 'skipped', 'jobId')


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
                return build_tomogram_volume_slider_pane_content(
                    root, tomo_rel, title=f'Tomogram — {row_label}',
                    coordinates=_table_view_tomo_coordinates(
                        attrs, root, type_key, row_cells, row_label),
                    mask=row_tomo_mask(root, row_cells))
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
    thumbBinning (voxels per pixel of the slice image of the levels) and
    slab (slices averaged around the section). """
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
                slab=attrs.get('slab') or 1)
        except CropTooLarge as e:
            # Not an error: the viewer keeps the slice image
            return {'skipped': str(e)}

    return _handle_item(_handle, 'crop')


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
        from .api_viewers import build_map_iterations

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


@api_bp.route('/get_pdf_file', methods=['GET'])
@flask_login.login_required
def get_pdf_file():
    """ PDF file of a processing project (e.g. a Relion logfile.pdf), shown
    inline by the browser (in emflow's PDF viewer dialog). A GET request,
    since it is the src of an iframe. args: root and path (relative to
    root or absolute inside the project, see project_file_path). Only PDF
    files are served. """
    root = request.args.get('root', '')
    path = request.args.get('path', '')
    try:
        if not path.lower().endswith('.pdf'):
            raise ValueError(f"Not a PDF file: {path}")
        full_path = project_file_path(_readable_root(root), path)
        if not os.path.isfile(full_path):
            raise FileNotFoundError(f"File not found: {path}")
    except Exception as e:
        return flask.Response(str(e), status=404, mimetype='text/plain')

    return flask.send_file(full_path, mimetype='application/pdf',
                           as_attachment=False, conditional=True,
                           download_name=os.path.basename(full_path))


@api_bp.route('/get_file_chunks', methods=['POST'])
@flask_login.login_required
def get_file_chunks():
    """ Read file content in chunks base on offsets for one or more files."""
    def _handle(**attrs):
        chunks = attrs['chunks']
        for ch in chunks:
            # Only files inside processing folders (any file for managers)
            ch['path'] = _readable_file(ch['path'])
            if os.path.exists(ch['path']):
                with open(ch['path']) as f:
                    f.seek(ch['offset'])
                    ch['content'] = f.read() 
                    ch['offset'] = f.tell()
            else:
                ch['content'] = "File does not exist"
                ch['offset'] = 0

        return chunks
    return _handle_item(_handle, 'chunks')    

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


@api_bp.route('/get_session_workflow', methods=['POST'])
@flask_login.login_required
def get_session_workflow():
    return handle_workflow()


@api_bp.route('/save_job_annotation', methods=['POST'])
@flask_login.login_required
def save_job_annotation():
    """Save run name and comment for a processing job."""
    def _handle(**attrs):
        _check_can_edit_project(attrs)
        _, pm = get_project_manager(**attrs)
        run_id = (
            attrs.get('run_id')
            or attrs.get('protocolId')
            or attrs.get('protocol_id')
        )
        if not run_id:
            raise Exception('Missing run_id / protocolId')

        run_name = attrs.get('runName') or attrs.get('run_name') or ''
        comment = attrs.get('comment') or ''
        pm.saveJobAnnotation(run_id, run_name, comment)
        annotation = pm.getJobAnnotation(run_id)
        return {
            'id': run_id,
            'runName': annotation['runName'],
            'comment': annotation['comment'],
        }

    return _handle_item(_handle, 'protocol')


@api_bp.route('/get_project_labels', methods=['POST'])
@flask_login.login_required
def get_project_labels():
    """ Return project labels and their assignment to jobs. """
    def _handle(**attrs):
        _, pm = get_project_manager(**attrs)
        return {
            'labels': pm.getLabels(),
            'jobs': pm.getJobLabels()
        }

    return _handle_item(_handle, 'labels')


@api_bp.route('/save_project_label', methods=['POST'])
@flask_login.login_required
def save_project_label():
    """ Create (no id) or update a project label. """
    def _handle(**attrs):
        _check_can_edit_project(attrs)
        _, pm = get_project_manager(**attrs)
        label = attrs.get('label')
        if not isinstance(label, dict):
            raise Exception('Missing label')
        return pm.saveLabel(label)

    return _handle_item(_handle, 'label')


@api_bp.route('/delete_project_label', methods=['POST'])
@flask_login.login_required
def delete_project_label():
    """ Delete a project label and unassign it from all jobs. """
    def _handle(**attrs):
        _check_can_edit_project(attrs)
        _, pm = get_project_manager(**attrs)
        label_id = attrs.get('label_id')
        if not label_id:
            raise Exception('Missing label_id')
        return {'id': label_id, 'deleted': pm.deleteLabel(label_id)}

    return _handle_item(_handle, 'label')


@api_bp.route('/set_job_labels', methods=['POST'])
@flask_login.login_required
def set_job_labels():
    """ Set the labels assigned to a job. """
    def _handle(**attrs):
        _check_can_edit_project(attrs)
        _, pm = get_project_manager(**attrs)
        run_id = attrs.get('run_id')
        if not run_id:
            raise Exception('Missing run_id')
        label_ids = pm.setJobLabels(run_id, attrs.get('label_ids') or [])
        return {'id': run_id, 'tagIds': label_ids}

    return _handle_item(_handle, 'labels')


@api_bp.route('/save_job', methods=['POST'])
@flask_login.login_required
def save_job():
    """
    This method will retrieve a run instance.
    Processing project can be loaded from a session_id
    or an entry_id
    """
    def _save_job(pp, pm, **attrs):
        pm.saveJob(_resolve_job_type_or_id(pp, attrs), attrs['params'])

    return handle_workflow(_save_job, edit=True)


@api_bp.route('/duplicate_jobs', methods=['POST'])
@flask_login.login_required
def duplicate_jobs():
    """ This method will duplicate one or more jobs. """
    def _duplicate_jobs(pp, pm, **attrs):
        id_map = pm.duplicateJobs(attrs['run_ids'])
        protocols = pp['project'].get_workflow(widget=True)
        duplicated = [
            {'sourceId': old_id, 'newId': new_id}
            for old_id, new_id in id_map.items()
        ]
        return {'protocols': protocols, 'duplicated': duplicated}

    return handle_workflow(_duplicate_jobs, edit=True)


@api_bp.route('/load_workflow', methods=['POST'])
@flask_login.login_required
def load_workflow():
    """
    This method will retrieve a run instance.
    Processing project can be loaded from a session_id
    or an entry_id
    """
    def _load_workflow(pp, pm, **attrs):
        from emwrap.base import ProcessingConfig

        workflow_id = attrs.get('workflow_id')
        category = attrs.get('category') or workflow_store.BUILTIN
        # Job ids of templates and exported files come from other projects:
        # clear their references to jobs that are not in the workflow
        external_inputs = attrs.get('external_inputs') or 'clear'
        if workflow := attrs.get('workflow'):
            # Jobs copied from a project (/api/get_workflow_jobs), pasted here
            if not isinstance(workflow, dict) or not isinstance(workflow.get('jobs'), list):
                raise Exception("Expecting a workflow with a 'jobs' list")
            workflow_file = 'clipboard'
            workflow_id = None
            # Inputs from jobs that were not copied only mean the same jobs
            # in the source project: clear them when pasting elsewhere
            if not attrs.get('external_inputs'):
                source = workflow.get('project_path') or ''
                same = bool(source) and (os.path.realpath(source) ==
                                         os.path.realpath(pp['project'].path))
                external_inputs = 'keep' if same else 'clear'
        elif project_file := attrs.get('workflow_file'):
            # A workflow JSON in the project (e.g. from /api/export_workflow)
            workflow_file = project_file_path(pp['project'].path, project_file)
            if not workflow_file.endswith('.json'):
                raise Exception(f"Expecting a .json workflow file: {project_file}")
            if not os.path.exists(workflow_file):
                raise Exception(f"Workflow file not found: {project_file}")
            with open(workflow_file) as f:
                workflow = json.load(f)
        elif workflow_id and category != workflow_store.BUILTIN:
            # A site or project workflow (see /api/list_workflows)
            folder = _workflows_dir(category, pm)
            workflow_file = workflow_store.workflow_path(folder, workflow_id)
            workflow = workflow_store.read_workflow(folder, workflow_id)
        elif workflow_id:
            # Built-in: only the ones offered to users, not the internal
            # workflows of the code (config/workflows/internal). Without a
            # category (API clients), a site copy overrides the built-in one
            workflow_id = workflow_store.check_workflow_id(workflow_id)
            site = not attrs.get('category')
            workflow_file = ProcessingConfig.get_workflow_file(
                workflow_id, internal=False, site=site)
            if not os.path.exists(workflow_file):
                raise Exception(f"Workflow file not found: {workflow_file}")
            workflow = ProcessingConfig.get_workflow(workflow_id,
                                                     internal=False, site=site)
        else:
            raise Exception("Missing 'workflow_id' or 'workflow_file'")

        expected_jobs = len(workflow.get('jobs', []))
        cleared = []
        id_map = pm.loadWorkflow(workflow=workflow,
                                 external_inputs=external_inputs,
                                 cleared=cleared)
        if len(id_map) != expected_jobs:
            raise Exception(
                f"Workflow load mismatch for {workflow_id or os.path.basename(workflow_file)}: "
                f"expected {expected_jobs} jobs from {workflow_file}, "
                f"created {len(id_map)}"
            )
        protocols = pp['project'].get_workflow(widget=True)
        return {
            'protocols': protocols,
            'workflow_id': workflow_id,
            'category': category,
            'workflow_file': os.path.basename(workflow_file),
            'loaded_jobs': len(id_map),
            'id_map': id_map,
            'external_inputs': external_inputs,
            'cleared_inputs': cleared,
        }

    return handle_workflow(_load_workflow, edit=True)


def _tomo_entries_by_root():
    """ {project root: entry} of the tomo_processing entries. """
    entries = {}
    for e in app.dm.get_entries(condition="type='tomo_processing'"):
        path = e.extra.get('data', {}).get('processing_path', '')
        if path and (root := resolve_project_root(path)):
            entries.setdefault(root, e)
    return entries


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


def _project_browser_root():
    """ (root, label) of the folder browser of the new project dialog:
    EMWRAP_CONFIG['projects_root'] if it is an existing folder, else the
    home folder (of the user running EMhub, as ~ in the project paths). """
    from emwrap.base import ProcessingConfig
    if root := ProcessingConfig.get_projects_root():
        return root, 'projects_root'
    return os.path.expanduser('~'), 'Home'


@api_bp.route('/get_project_browser_root', methods=['POST'])
@flask_login.login_required
def get_project_browser_root():
    """ Root folder of the folder browser of the new tomo project dialog
    (see _project_browser_root): {root, label}. """
    def _handle(**attrs):
        root, label = _project_browser_root()
        return {'root': root, 'label': label}

    return _handle_item(_handle, 'browser')


def _project_browser_path(path):
    """ (root, label, full path, path relative to root) of a path of the
    project folder browser: relative to its root ('' is the root) or
    absolute inside it. Raise if it is outside (links are resolved). """
    root, label = _project_browser_root()
    real_root = os.path.realpath(root)
    path = str(path or '').strip()
    if '..' in path.replace('\\', '/').split('/'):
        raise Exception(f"Invalid path, '..' is not allowed: {path}")
    full = os.path.normpath(os.path.join(root, os.path.expanduser(path)))
    real = os.path.realpath(full)
    if real != real_root and not real.startswith(real_root + os.sep):
        raise Exception(f"'{path}' is outside of the browser root ({root})")
    rel = os.path.relpath(real, real_root)
    return root, label, full, '' if rel == '.' else rel


@api_bp.route('/list_project_browser_dir', methods=['POST'])
@flask_login.login_required
def list_project_browser_dir():
    """ Entries of a folder of the project folder browser (path relative to
    its root, or absolute inside it), as list_project_dir: paths relative to
    the root, plus absPath and isProject (a folder with
    default_pipeline.star). Hidden entries are skipped. """
    MAX_ENTRIES = 2000

    def _handle(**attrs):
        root, label, full, rel = _project_browser_path(attrs.get('path'))
        if not os.path.isdir(full):
            raise Exception(f"'{full}' is not a folder")
        items = _dir_listing(full, rel, skip_hidden=True,
                             max_entries=MAX_ENTRIES)
        for item in items:
            item['absPath'] = os.path.join(full, item['name'])
            item['isProject'] = item['isDir'] and os.path.exists(
                os.path.join(item['absPath'], 'default_pipeline.star'))
        items.sort(key=lambda e: (not e['isDir'], e['name'].lower()))
        return items

    return _handle_item(_handle, 'items')


@api_bp.route('/get_project_browser_preview', methods=['POST'])
@flask_login.login_required
def get_project_browser_preview():
    """ Preview of a file of the project folder browser (as
    get_file_preview), path relative to its root or absolute inside it. """
    def _handle(**attrs):
        root, label, full, rel = _project_browser_path(attrs.get('path'))
        if not os.path.isfile(full):
            raise Exception(f"'{full}' is not a file")
        return _file_preview(full, rel)

    return _handle_item(_handle, 'preview')


@api_bp.route('/list_share_users', methods=['POST'])
@flask_login.login_required
def list_share_users():
    """ Active users to pick from when sharing a project: only id, name and
    email, sorted by name. The logged user is left out. """
    def _handle(**attrs):
        me = app.user.id
        users = [{'id': u.id, 'name': u.name or '', 'email': u.email}
                 for u in app.dm.get_users()
                 if u.status == 'active' and u.email and u.id != me]
        users.sort(key=lambda u: (u['name'] or u['email']).lower())
        return users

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


def _project_link_entry(path):
    """ {'path', 'entry_id', 'title'} of a project linked to this one (the
    source of imported jobs or the target of exported ones). """
    root = resolve_project_root(path) if path else None
    entry = _tomo_entries_by_root().get(root) if root else None
    title = entry.title if entry is not None else ''
    return {
        'path': path,
        'entry_id': entry.id if entry is not None else None,
        'title': title or os.path.basename(Path.rmslash(path or '')),
    }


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


@api_bp.route('/get_job_links', methods=['POST'])
@flask_login.login_required
def get_job_links():
    """ Jobs of a project shared with other projects: the imported ones
    (read-only links to the jobs of another project) and the exported ones
    (used by other projects, locked here), with the entries of these
    projects. Nothing is written. """
    def _links(pp, pm, **attrs):
        links = pm.getJobLinks()
        for info in links['imported'].values():
            info['project'] = _project_link_entry(info['source'])
        for records in links['exported'].values():
            for r in records:
                r['project'] = _project_link_entry(r['target'])
        return links

    return handle_workflow(_links)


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


@api_bp.route('/get_workflow_jobs', methods=['POST'])
@flask_login.login_required
def get_workflow_jobs():
    """ Return the jobs run_ids of a project as a workflow
    {'jobs': [{jobid, jobtype, params}]}, e.g. to copy them and load them
    in another project with /api/load_workflow (workflow attr). Nothing
    is written. """
    def _get_workflow_jobs(pp, pm, **attrs):
        run_ids = attrs.get('run_ids') or []
        if not run_ids:
            raise Exception("Missing 'run_ids': select the jobs to copy")
        workflow = pm.getWorkflowJobs(run_ids)
        workflow['project_path'] = pp['project'].path
        return workflow

    return handle_workflow(_get_workflow_jobs)


@api_bp.route('/export_workflow', methods=['POST'])
@flask_login.login_required
def export_workflow():
    """
    Export a workflow from a set of jobs ids.
    """
    def _export_workflow(pp, pm, **attrs):
        # The file is written in the project folder, with the output_path name
        output_path = attrs['output_path']
        if not output_path.endswith('.json'):
            raise Exception(f"Expecting a .json output file: {output_path}")
        cleared = []
        workflow_file = pm.exportWorkflow(attrs['run_ids'], output_path,
                                          cleared=cleared)
        return {
            'protocols': pp['project'].get_workflow(widget=True),
            'workflow_file': os.path.basename(workflow_file),
            'exported_jobs': len(attrs['run_ids']),
            # Params referencing jobs that were not exported
            'cleared_inputs': cleared,
        }

    return handle_workflow(_export_workflow, edit=True)


def _workflows_dir(category, pm=None):
    """ Folder of the workflows of a category (see data/workflow_store.py):
    builtin (emwrap), site (the 'workflows' folder of the emwrap site
    config, or <instance>/workflows when EMWRAP_CONFIG is an inline JSON)
    or the project (<project>/.emhub/workflows, pm is its ProjectManager). """
    from emwrap.base import ProcessingConfig
    category = workflow_store.check_category(category)
    if category == workflow_store.BUILTIN:
        return ProcessingConfig.get_workflows_dir()
    if category == workflow_store.SITE:
        return (ProcessingConfig.get_site_workflows_dir()
                or os.path.join(app.instance_path, 'workflows'))
    if pm is None:
        raise Exception("A project is required for the project workflows")
    return os.path.join(pm.join('.emhub'), 'workflows')


def workflow_editor_folder(**attrs):
    """ Folder of a workflow opened in the workflow editor: None for the
    built-in ones (emwrap), the site folder, or the folder of the project
    of the tomo_processing entry (entry_id) for the project ones. """
    category = workflow_store.check_category(attrs.get('category'))
    if category == workflow_store.BUILTIN:
        return None
    if category == workflow_store.SITE:
        return _workflows_dir(category)
    if not attrs.get('entry_id'):
        raise Exception("Missing 'entry_id' for a project workflow")
    entry = app.dm.get_entry_by(id=int(attrs['entry_id']))
    if not entry or entry.type != 'tomo_processing':
        raise Exception(f"Invalid tomography project entry: {attrs['entry_id']}")
    from emhub.data.workflow_widget import project_workflows_folder
    return project_workflows_folder(entry.extra.get('data', {}).get('processing_path', ''))


@api_bp.route('/list_workflows', methods=['POST'])
@flask_login.login_required
def list_workflows():
    """ Return the workflows of a category (builtin, site or project):
    id, file, title, description, category and number of jobs, and in
    'folder' the folder they are read from (and saved to). The project
    category needs the project selector (session_id, entry_id or path). """
    def _handle(**attrs):
        category = workflow_store.check_category(attrs.get('category'))
        pm = None
        if category == workflow_store.PROJECT:
            _, pm = get_project_manager(**attrs)
        folder = _workflows_dir(category, pm)
        return {'workflows': workflow_store.list_workflows(folder, category),
                'folder': folder}

    return _handle_item(_handle, None)


@api_bp.route('/delete_workflow', methods=['POST'])
@flask_login.login_required
def delete_workflow():
    """ Delete a site workflow (workflow_id), managers only. Deleting the
    site copy of a built-in workflow reverts to the built-in one. """
    def _handle(**attrs):
        if not app.user.is_manager:
            raise Exception("Only managers can delete site workflows")
        category = workflow_store.check_category(attrs.get('category'),
                                                 writable=True)
        if category != workflow_store.SITE:
            raise Exception("Only site workflows can be deleted here")
        path = workflow_store.workflow_path(_workflows_dir(category),
                                            attrs.get('workflow_id'))
        if not os.path.exists(path):
            raise Exception(f"Workflow file not found: {path}")
        os.remove(path)
        return {'workflow_id': attrs['workflow_id'], 'deleted': path}

    return _handle_item(_handle, 'workflow')


@api_bp.route('/get_emwrap_config_file', methods=['POST'])
@flask_login.login_required
def get_emwrap_config_file():
    """ Text of a form or workflow file of the emwrap config (kind,
    category: builtin or site, and name), for the Configuration > EMwrap
    page. Managers only. """
    def _handle(**attrs):
        if not app.user.is_manager:
            raise Exception("Only managers can read the config files")
        from emwrap.base.config_view import read_layer_file
        return read_layer_file(attrs.get('kind'), attrs.get('category'),
                               attrs.get('name'))

    return _handle_item(_handle, 'file')


def _emwrap_config_edit(edit_func):
    """ Run an edit of the site emwrap config (SiteConfigEditor), admins
    only: the site config and its scripts run on the cluster. """
    def _handle(**attrs):
        if not app.user.is_admin:
            raise Exception("Only admins can change the site configuration")
        from emwrap.base.config_edit import SiteConfigEditor
        result = edit_func(SiteConfigEditor, **attrs)
        app.logger.info(f"emwrap config edit by {app.user.email}: "
                        f"{flask.request.path} {result.get('path', '')}")
        return result

    return _handle_item(_handle, 'result')


@api_bp.route('/validate_emwrap_site_config', methods=['POST'])
@flask_login.login_required
def validate_emwrap_site_config():
    """ Check a site config text (errors, warnings, changed entries)
    without saving it. """
    return _emwrap_config_edit(lambda E, **a: E.validate_text(a.get('text', '')))


@api_bp.route('/save_emwrap_site_config', methods=['POST'])
@flask_login.login_required
def save_emwrap_site_config():
    """ Save the whole site config file (text, signature of the loaded
    file), refused if it is not valid or changed since it was loaded. """
    return _emwrap_config_edit(
        lambda E, **a: E.save_text(a.get('text', ''), a.get('signature')))


@api_bp.route('/update_emwrap_site_entry', methods=['POST'])
@flask_login.login_required
def update_emwrap_site_entry():
    """ Set or delete (delete=True) one entry of the site config: section,
    name, value (as written in the file) and signature. """
    return _emwrap_config_edit(
        lambda E, **a: E.update_entry(a.get('section'), a.get('name'),
                                      a.get('value'), a.get('signature'),
                                      delete=bool(a.get('delete'))))


@api_bp.route('/create_emwrap_site_config', methods=['POST'])
@flask_login.login_required
def create_emwrap_site_config():
    """ Create the site config file from the legacy inline JSON (or the
    template) in the installation folder. """
    return _emwrap_config_edit(lambda E, **a: E.create_site_config())


@api_bp.route('/save_emwrap_config_file', methods=['POST'])
@flask_login.login_required
def save_emwrap_config_file():
    """ Save (or create, without signature) a site form, workflow or
    script: kind, name, text and signature. """
    return _emwrap_config_edit(
        lambda E, **a: E.save_file(a.get('kind'), a.get('name'),
                                   a.get('text', ''), a.get('signature')))


@api_bp.route('/copy_emwrap_config_file', methods=['POST'])
@flask_login.login_required
def copy_emwrap_config_file():
    """ Copy a built-in file (script template, form, workflow) to the site
    folder: kind, name, overwrite. """
    return _emwrap_config_edit(
        lambda E, **a: E.copy_to_site(a.get('kind'), a.get('name'),
                                      overwrite=bool(a.get('overwrite'))))


@api_bp.route('/delete_emwrap_config_file', methods=['POST'])
@flask_login.login_required
def delete_emwrap_config_file():
    """ Delete a site file (kept in the history): kind, name, signature. """
    return _emwrap_config_edit(
        lambda E, **a: E.delete_file(a.get('kind'), a.get('name'),
                                     a.get('signature')))


@api_bp.route('/undo_emwrap_config_save', methods=['POST'])
@flask_login.login_required
def undo_emwrap_config_save():
    """ Restore the previous version of the site config (kind 'config') or
    of a site file (kind, name). """
    return _emwrap_config_edit(
        lambda E, **a: E.undo_last_save(a.get('kind'), a.get('name')))


@api_bp.route('/save_workflow', methods=['POST'])
@flask_login.login_required
def save_workflow():
    """ Save the jobs run_ids of a project as a workflow of the site
    (managers only) or project category, with workflow_id as file name
    (without .json), name and description. An existing workflow is only
    replaced with overwrite=True. """
    def _save_workflow(pp, pm, **attrs):
        category = workflow_store.check_category(attrs.get('category'),
                                                 writable=True)
        if category == workflow_store.SITE and not app.user.is_manager:
            raise Exception("Only managers can save site workflows")
        workflow_id = workflow_store.check_workflow_id(attrs.get('workflow_id'))
        run_ids = attrs.get('run_ids') or []
        if not run_ids:
            raise Exception("Missing 'run_ids': select the jobs to save")

        folder = _workflows_dir(category, pm)
        path = workflow_store.workflow_path(folder, workflow_id)
        overwrite = bool(attrs.get('overwrite', False))
        if os.path.exists(path) and not overwrite:
            raise Exception(f"Workflow '{workflow_id}' already exists")

        # Let emwrap build the jobs list, then add the name and description
        os.makedirs(folder, exist_ok=True)
        cleared = []
        tmp = pm.exportWorkflow(run_ids, path + '.jobs', in_project=False,
                                cleared=cleared)
        try:
            with open(tmp) as f:
                jobs = json.load(f).get('jobs', [])
        finally:
            os.remove(tmp)

        workflow = {
            'name': (attrs.get('name') or '').strip() or workflow_id,
            'description': (attrs.get('description') or '').strip(),
            'jobs': jobs,
        }
        workflow_store.write_workflow(folder, workflow_id, workflow,
                                      overwrite=overwrite)
        return {
            'id': workflow_id,
            'file': os.path.basename(path),
            'category': category,
            'jobs': len(jobs),
            # Params referencing jobs that were not saved
            'cleared_inputs': cleared,
        }

    def _handle(**attrs):
        _check_can_edit_project(attrs)
        pp, pm = get_project_manager(**attrs)
        return _save_workflow(pp, pm, **attrs)

    return _handle_item(_handle, 'workflow')


@api_bp.route('/get_workflow_templates', methods=['POST'])
@flask_login.login_required
def get_workflow_templates():
    """ Return the workflow templates (id, file, title and description)
    that can be loaded in a project with /api/load_workflow. """
    def _handle(**attrs):
        from emwrap.base import ProcessingConfig
        return ProcessingConfig.get_workflows()

    return _handle_item(_handle, 'workflows')


@api_bp.route('/get_job_types', methods=['POST'])
@flask_login.login_required
def get_job_types():
    """ Return the job types registered in emwrap (id, label, output folder,
    whether it is shown in the processing menu and whether it has a form). """
    def _handle(**attrs):
        from emwrap.base import ProcessingConfig
        return [{
            'id': job_type,
            'label': conf.get('label', job_type),
            'output': conf.get('output', ''),
            'visible': ProcessingConfig.is_job_visible(job_type),
            'has_form': os.path.exists(
                ProcessingConfig.get_job_form_file(job_type))
        } for job_type, conf in ProcessingConfig.get_jobs().items()]

    return _handle_item(_handle, 'job_types')


@api_bp.route('/validate_job', methods=['POST'])
@flask_login.login_required
def validate_job():
    """ Validate job params against the job type's form, without saving or
    running anything. For an existing job (run_id) the given params are
    merged into its current ones; a new job needs job_type. With
    for_schedule, inputs produced by parent jobs may not exist yet.
    """
    def _validate_job(**attrs):
        pp, pm = get_project_manager(**attrs)
        params = attrs.get('params') or {}
        run = pp.get('run')
        job = None
        if run:
            job = pm._getJob(run.id)
            job_type = job['jobtype']
            job_params = pm._readJobParams(job, extraParams=params)
        else:
            job_type = attrs.get('job_type')
            if not job_type:
                raise Exception("Provide run_id for an existing job, "
                                "or job_type for a new one.")
            job_params = params
        try:
            pm._validateJobInputs(job_type, job_params, job=job,
                                  for_schedule=bool(attrs.get('for_schedule')))
        except JobValidationError as e:
            return {'valid': False, 'errors': list(e.errors)}
        return {'valid': True, 'errors': []}

    return _handle_item(_validate_job, 'validation')


def _wizard_job_type(pp, attrs):
    """ Job type of an existing job (run_id) or of a new one (job_type). """
    run = pp.get('run')
    job_type = run.jobtype if run else attrs.get('job_type')
    if not job_type:
        raise Exception("Provide run_id for an existing job, "
                        "or job_type for a new one.")
    return job_type


@api_bp.route('/wizard_open', methods=['POST'])
@flask_login.login_required
def wizard_open():
    """ Open a wizard of a job form (see emwrap.base.wizards). The params are
    the current (unsaved) values of the form; the wizard validates them and
    returns the values shown in its dialog. Nothing is saved.
    """
    def _wizard_open(**attrs):
        pp, pm = get_project_manager(**attrs)
        result = Wizards.open(pm, _wizard_job_type(pp, attrs),
                              attrs['wizard_id'], attrs.get('params') or {})
        # Volumes shown by the wizard: the viewer loads their density (on the
        # grid of every map of the project, see MAP_MAX_SIZE); and
        # tomograms (in lists, e.g. MaskDrawWizard): their viewer pane
        for item in result['data'].values():
            if isinstance(item, dict) and item.get('kind') == 'volume':
                item['density'] = volume_density_source(pm.path, item['path'], MAP_MAX_SIZE)
            elif isinstance(item, list):
                for t in item:
                    if isinstance(t, dict) and t.get('kind') == 'tomogram':
                        t['pane'] = tomogram_pane_source(pm.path, t['path'], t.get('mask'),
                                                         t.get('name'), t.get('coordinates'),
                                                         t.get('name'))
        return result

    return _handle_item(_wizard_open, 'wizard')


@api_bp.route('/wizard_preview', methods=['POST'])
@flask_login.login_required
def wizard_preview():
    """ New data of an open wizard for the values being selected (outputs),
    e.g. a tentative mask. Nothing is saved. """
    def _wizard_preview(**attrs):
        pp, pm = get_project_manager(**attrs)
        return Wizards.preview(pm, _wizard_job_type(pp, attrs),
                               attrs['wizard_id'], attrs.get('params') or {},
                               attrs.get('outputs') or {})

    return _handle_item(_wizard_preview, 'wizard')


@api_bp.route('/wizard_apply', methods=['POST'])
@flask_login.login_required
def wizard_apply():
    """ Validate the outputs of a wizard (OK in its dialog) and return the
    form params to update. The job is not saved: the form is only filled.
    """
    def _wizard_apply(**attrs):
        pp, pm = get_project_manager(**attrs)
        return Wizards.apply(pm, _wizard_job_type(pp, attrs),
                             attrs['wizard_id'], attrs.get('params') or {},
                             attrs.get('outputs') or {})

    return _handle_item(_wizard_apply, 'wizard')


@api_bp.route('/launch_job', methods=['POST'])
@flask_login.login_required
def launch_job():
    """
    This method will retrieve a run instance.
    Processing project can be loaded from a session_id
    or an entry_id
    """
    def _launch_job(pp, pm, **attrs):
        pm.runJob(
            _resolve_job_type_or_id(pp, attrs),
            attrs['params'],
            clean=attrs['clean'],
        )

    return handle_workflow(_launch_job, edit=True)


@api_bp.route('/schedule_job', methods=['POST'])
@flask_login.login_required
def schedule_job():
    """Schedule a saved job and start a per-job watcher process."""
    def _schedule_job(pp, pm, **attrs):
        run = pp.get('run')
        params = attrs.get('params')
        interval = int(attrs.get('interval', 5))

        if run:
            if params:
                pm.saveJob(run.id, params)
            pm.scheduleJob(run.id, interval_minutes=interval)
        elif attrs.get('job_type') or attrs.get('protocolClassName'):
            job = pm.saveJob(_resolve_job_type_or_id(pp, attrs), params)
            pm.scheduleJob(job.id, interval_minutes=interval)
        else:
            raise Exception(
                "Missing run_id for scheduling. Save the job first, or provide "
                "job_type/protocolClassName to create and schedule it.")

    return handle_workflow(_schedule_job, edit=True)


@api_bp.route('/delete_jobs', methods=['POST'])
@flask_login.login_required
def delete_jobs():
    """
    This method will retrieve a run instance.
    Processing project can be loaded from a session_id
    or an entry_id
    """
    def _delete_job(pp, pm, **attrs):
        pm.deleteJobs(attrs['run_ids'])

    return handle_workflow(_delete_job, edit=True)


@api_bp.route('/stop_jobs', methods=['POST'])
@flask_login.login_required
def stop_jobs():
    """ Stop one or more launched/running jobs. """
    def _stop_jobs(pp, pm, **attrs):
        for run_id in attrs['run_ids']:
            pm.stopJob(run_id)

    return handle_workflow(_stop_jobs, edit=True)


@api_bp.route('/inspect_cluster_job', methods=['POST'])
@flask_login.login_required
def inspect_cluster_job():
    """ Information about where a job (run_id) runs, shown when clicking
    its cluster job id or its pid (run locally), with the resource usage
    of its profiled runs. Only launched/running jobs whose queue has an
    'inspect' command query the queueing system, see
    RelionSessionData.inspect_cluster_job. """
    def _inspect(**attrs):
        pp = get_processing_project(**attrs)['project']
        if not hasattr(pp, 'inspect_cluster_job'):
            raise Exception("Cluster job information is only available for "
                            "Relion/emwrap projects.")
        return pp.inspect_cluster_job(attrs['run_id'])

    return _handle_item(_inspect, 'inspect')


@api_bp.route("/get_classes2d", methods=['POST'])
@flask_login.login_required
def get_classes2d():
    """ Load 2d classification data. """
    kwargs = request.form.to_dict()
    run = get_processing_project(**kwargs)['run']
    classes = run.get_classes2d(iteration=kwargs.get('iteration', None))
    return send_json_data(classes)


@api_bp.route("/get_file_info", methods=['POST'])
@flask_login.login_required
def get_file_info():
    """ Load 2d classification data. """
    kwargs = request.form.to_dict()
    project = get_processing_project(**kwargs)['project']
    file_info = project.get_file_info(kwargs['path'])
    return send_json_data(file_info)


def get_worker_token(worker):
    return jwt.encode(
        {'worker': worker},
        app.config['SECRET_KEY'], algorithm='HS256')


def validate_worker_token(token):
    result = None
    try:
        token = jwt.decode(token, app.config['SECRET_KEY'], algorithms=['HS256'])
        result = token.get('worker', None)
    except:
        raise Exception("Invalid token for this worker")

    return result


@api_bp.post('/connect_worker')
@flask_login.login_required
@manager_required
def connect_worker():
    def _connect_worker(**attrs):
        worker = attrs['worker']
        specs = attrs['specs']
        app.dm.connect_worker(worker, specs, python=attrs.get('python'))
        return get_worker_token(worker)

    return _handle_item(_connect_worker, 'token')

@api_bp.post('/create_task')
@flask_login.login_required
@manager_required
def create_task():
    def _create_task(**attrs):
        worker = attrs['worker']
        task = attrs['task']
        app.logger.debug(f"attrs: {attrs}")
        task_id = app.dm.get_worker_stream(worker).create_task(task)
        return {'id': task_id}

    return _handle_item(_create_task, 'task')

@api_bp.post('/delete_task')
@flask_login.login_required
@manager_required
def delete_task():
    def _delete_task(**attrs):
        worker = attrs['worker']
        dm = app.dm
        wstream = dm.get_worker_stream(worker)
        result = 0
        task_id = attrs['task_id']
        if task_id == 'all_done':
            done_days = attrs.get('days', 3)
            td = dt.timedelta(days=done_days)
            now = dm.now()
            for t in wstream.get_all_tasks():
                if t['status'] == 'done' or now - dm.get_task_lastupdate(t['id']) >= td:
                    result += wstream.delete_task(t['id'])

        elif task_id.startswith('<'):
            task_id = task_id.replace('<', '')
            for t in wstream.get_all_tasks():
                if t['id'] < task_id:
                    result += wstream.delete_task(t['id'])
        else:
            result = wstream.delete_task(task_id)
        return {'result': result}

    return _handle_item(_delete_task, 'task')


@api_bp.post('/update_task')
def update_task():
    def _update_task(**attrs):
        worker = validate_worker_token(attrs['token'])
        task_id = attrs['task_id']
        event = attrs['event']
        app.dm.get_worker_stream(worker, update=True).update_task(task_id, event)
        return {'result': 'OK'}

    return _handle_item(_update_task, 'task')


@api_bp.post('/get_new_tasks')
def get_new_tasks():
    """ This function will return tasks for a given worker when they
    are available. If not, it will be sleeping waiting for it.
    """
    def _get_new_tasks(**attrs):
        worker = validate_worker_token(attrs['token'])
        # Blocking time (ms) waiting for new tasks, it should be shorter than
        # the worker's requests timeout, otherwise tasks read after the worker
        # gave up are claimed (pending) but never received
        block = int(attrs.get('block', 30000))
        tasks = app.dm.get_worker_stream(worker, update=True).get_new_tasks(block=block)
        return tasks

    return _handle_item(_get_new_tasks, 'tasks')


@api_bp.post('/get_pending_tasks')
def get_pending_tasks():
    """ This function will return pending tasks for a given worker.
    A task is pending if it was claimed by the worker, but it has not been
    acknowledged as completed.
    """
    def _get_pending_tasks(**attrs):
        pending_statuses = ['pending', '']
        worker = validate_worker_token(attrs['token'])
        ws = app.dm.get_worker_stream(worker, update=True)
        all_tasks = ws.get_all_tasks()
        tasks = [t for t in all_tasks if t['status'] in pending_statuses]
        return tasks

    return _handle_item(_get_pending_tasks, 'tasks')


@api_bp.post('/get_all_tasks')
def get_all_tasks():
    """ This function will return pending tasks for a given worker.
    A task is pending if it was claimed by the worker, but it has not been
    acknowledged as completed.
    """
    def _get_all_tasks(**attrs):
        worker = validate_worker_token(attrs['token'])
        all_tasks = []
        for w, tasks in app.dm.get_all_tasks():
            for t in tasks:
                # Add worker info
                t['worker'] = w
                all_tasks.append(t)

        return all_tasks

    return _handle_item(_get_all_tasks, 'tasks')


@api_bp.post('/update_log')
def update_log():
    """ Add a new event for a given log. """
    def _update_log(**attrs):
        worker = validate_worker_token(attrs['token'])
        app.dm.worker_seen(worker)
        log_id = attrs['log_id']
        event = attrs['event']
        app.dm.update_log(log_id, event)
        return {'result': 'OK'}

    return _handle_item(_update_log, 'log')

@api_bp.route('/get_workers', methods=['POST'])
@flask_login.login_required
def get_workers():
    def _workers(**attrs):
        return app.dm.get_workers()

    return _handle_item(_workers, 'workers')


# ---------------------------- INVOICE PERIODS --------------------------------

@api_bp.route('/get_invoice_periods', methods=['POST'])
@flask_login.login_required
def get_invoice_periods():
    return filter_request(app.dm.get_invoice_periods)


@api_bp.route('/create_invoice_period', methods=['POST'])
@flask_login.login_required
@manager_required
def create_invoice_period():
    return handle_invoice_period(app.dm.create_invoice_period)


@api_bp.route('/update_invoice_period', methods=['POST'])
@flask_login.login_required
@manager_required
def update_invoice_period():
    return handle_invoice_period(app.dm.update_invoice_period)


@api_bp.route('/delete_invoice_period', methods=['POST'])
@flask_login.login_required
@manager_required
def delete_invoice_period():
    return handle_invoice_period(app.dm.delete_invoice_period)


# ------------------------------ TRANSACTIONS ---------------------------------

@api_bp.route('/get_transactions', methods=['POST'])
@flask_login.login_required
def get_transactions():
    return filter_request(app.dm.get_transactions)


@api_bp.route('/create_transaction', methods=['POST'])
@flask_login.login_required
@manager_required
def create_transaction():
    return handle_transaction(app.dm.create_transaction)


@api_bp.route('/update_transaction', methods=['POST'])
@flask_login.login_required
@manager_required
def update_transaction():
    return handle_transaction(app.dm.update_transaction)


@api_bp.route('/delete_transaction', methods=['POST'])
@flask_login.login_required
@manager_required
def delete_transaction():
    return handle_transaction(app.dm.delete_transaction)


# ------------------------------ FORMS ---------------------------------

@api_bp.route('/get_forms', methods=['GET', 'POST'])
@flask_login.login_required
def get_forms():
    return filter_request(app.dm.get_forms)


@api_bp.route('/create_form', methods=['POST'])
@flask_login.login_required
@manager_required
def create_form():
    return handle_form(app.dm.create_form)


@api_bp.route('/update_form', methods=['POST'])
@flask_login.login_required
@manager_required
def update_form():
    return handle_form(app.dm.update_form)


@api_bp.route('/delete_form', methods=['POST'])
@flask_login.login_required
@manager_required
def delete_form():
    return handle_form(app.dm.delete_form)


@api_bp.route('/get_config', methods=['GET', 'POST'])
@flask_login.login_required
def get_config():
    def _get_config(**attrs):
        return app.dm.get_config(attrs['config'])

    return _handle_item(_get_config, 'config')


@api_bp.route('/update_emwrap_workflow', methods=['POST'])
@flask_login.login_required
def update_emwrap_workflow():
    def _update_emwrap_workflow(**attrs):
        if not flask_login.current_user.is_manager:
            raise Exception("Invalid access")

        from emhub.data.workflow_widget import WorkflowEditor

        workflow_id = attrs['workflow_id']
        jobs = attrs['jobs']
        editor = WorkflowEditor(workflow_id, jobs=jobs,
                                folder=workflow_editor_folder(**attrs))
        editor.load()
        protocols = None
        duplicated = None

        action = attrs.get('action')
        if action == 'duplicate':
            protocols, duplicated = editor.duplicate_jobs(attrs['run_ids'])
            jobs = editor.jobs
        elif action == 'load_template':
            protocols = editor.load_template(attrs['template_workflow_id'])
            jobs = editor.jobs

        workflow_def = copy.deepcopy(editor.workflow_def)
        workflow_def['name'] = attrs['name']
        workflow_def['description'] = attrs.get(
            'description', workflow_def.get('description', '')
        )
        workflow_def['jobs'] = jobs
        workflow_file = editor.save(workflow_def)

        result = {
            'workflow_id': workflow_id,
            'workflow_file': workflow_file,
            'jobs': jobs,
        }
        if editor.folder is None:
            # A built-in workflow is saved as a site copy: edit that next
            result['category'] = workflow_store.SITE
            result['site_copy'] = True
        if protocols is not None:
            result['protocols'] = protocols
        if duplicated is not None:
            result['duplicated'] = duplicated
        return result

    return _handle_item(_update_emwrap_workflow, 'workflow')


# ------------------------------ PROJECTS ---------------------------------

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


# ------------------------------ SEND EMAIL ---------------------------------
@api_bp.route('/send_email', methods=['POST'])
@flask_login.login_required
@manager_required
def send_email():
    """ Send a free-form email (e.g. from scripts), only for managers.
    It goes through the notifications backend and log. """
    def handle(**attrs):
        r = app.nm.send_mail(attrs['dst'], attrs['subject'], attrs['body'],
                             name='send_email')
        if r['status'] in ('failed', 'skipped'):
            raise Exception(f"Email not sent: {r.get('error') or r['status']}")
        return True

    return _handle_item(handle, 'result')

# ------------------------------ PUCKS ---------------------------------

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


# -------------------- UTILS functions ----------------------------------------

def filter_request(func):
    # condition/orderBy come from the client, they are parsed into a
    # restricted form with values as bound parameters before going to the db
    try:
        condition = app.dm.parse_condition(request.json.get('condition'))
        orderBy = app.dm.parse_order_by(request.json.get('orderBy'))
    except SqlFilterError as e:
        return send_error(f"Invalid condition/orderBy: {e}")

    items = func(condition=condition, orderBy=orderBy, asJson=True)

    if 'attrs' in request.json:
        attrs = request.json['attrs']

        def _filter(s):
            return {k: v for k, v in s.items()
                    if not attrs or k in attrs}
        items = [_filter(s) for s in items]

    return send_json_data(items)


def fix_dates(attrs, *date_keys):
    """ Convert the values from UTC string to datetime
    for some keys that might be present in the attrs dict. """
    for date_key in date_keys:
        if date_key in attrs:
            try:
                attrs[date_key] = datetime_from_isoformat(attrs[date_key])
            except:
                attrs[date_key] = None


def notify_entry(entry, old_data=None):
    """ Call the 'notify_func' of the entry form config (if any) after an
    entry is created (old_data is None) or updated. It is used to send
    notifications, so its errors are logged and not returned. """
    config = app.dm.get_form_definition(entry.type).get('config', {})
    if func_name := config.get('notify_func', None):
        try:
            app.dc.get_content_func(func_name)(entry, old_data)
        except Exception as e:
            app.logger.error(f"Error in {func_name} for entry {entry.id}: {e}\n"
                             f"{traceback.format_exc()}")


def load_validate_func(attrs):
    t = attrs['type']
    form = app.dm.get_form_by_name(f"entry_form:{t}") if t != 'note' else None
    # Some entry types (e.g. benchmark_run) do not have an associated form
    formDef = form.definition if form else {}
    config = formDef.get('config', {})
    if func_name := config.get('validate_func', None):
        attrs['validate_func'] = app.dc.get_content_func(func_name)


def _handle_item(handle_func, result_key):
    try:
        if request.is_json:
            attrs = request.json['attrs']
        elif request.form:
            attrs = json.loads(request.form['attrs'])
        else:
            raise Exception("Expecting JSON or Form request.")
        result = handle_func(**attrs)
        # Without result_key, the result dict holds the response keys
        return send_json_data(result if result_key is None
                              else {result_key: result})
    except JobValidationError as e:
        return send_json_data({'errors': list(e.errors), 'status': 1})
    except Exception as e:
        fullError = f"ERROR from Server: {str(e)}. Traceback: {traceback.format_exc()}"
        print(fullError)
        return send_error(fullError)


def handle_booking(result_key, booking_func, booking_transform=None):
    def handle(**attrs):
        dates = ['start', 'end']

        if attrs.get('repeat_value', 'no') != 'no':
            dates.append('repeat_stop')

        fix_dates(attrs, *dates)

        bt = booking_transform or app.dc.booking_to_event
        return [bt(b) for b in booking_func(**attrs)]

    return _handle_item(handle, result_key)


def handle_user(user_func):
    def handle(**attrs):
        fix_dates(attrs, 'created')
        return user_func(**attrs).json()

    return _handle_item(handle, 'user')


def handle_template(template_func):
    def handle(**attrs):
        return template_func(**attrs).json()

    return _handle_item(handle, 'template')


def handle_application(application_func):
    def handle(**attrs):
        return application_func(**attrs).json()

    return _handle_item(handle, 'application')


def handle_resource(resource_func):
    def handle(**attrs):
        r = resource_func(**attrs)

        for f in request.files:
            file = request.files[f]
            fn = file.filename
            if fn:
                # Clean up previous image files
                old_files = glob(app.dm.get_resource_image_path(r, '*'))
                clean_files(old_files)
                file.save(app.dm.get_resource_image_path(r, fn))
        return r.json()

    return _handle_item(handle, 'resource')


def handle_session(session_func):
    def handle(**attrs):
        fix_dates(attrs, 'start', 'end')
        return session_func(**attrs).json()

    return _handle_item(handle, 'session')


def handle_session_data(handle, mode="r"):
    attrs = request.json['attrs']
    session_id = attrs.pop("session_id")
    tries = 0

    while tries < 3:
        try:
            session = app.dm.get_session_by(id=session_id)
            result = handle(session, **attrs)
            break
        except OSError:
            print(f"Error with session (id={session_id})data, sleeping 3 secs")
            traceback.print_exc()
            time.sleep(3)
            result = {}
            tries += 1

    return send_json_data(result)


def handle_invoice_period(invoice_period_func):
    def handle(**attrs):
        fix_dates(attrs, 'start', 'end')
        return invoice_period_func(**attrs).json()

    return _handle_item(handle, 'invoice_period')


def handle_transaction(transaction_func):
    def handle(**attrs):
        fix_dates(attrs, 'date')
        return transaction_func(**attrs).json()

    return _handle_item(handle, 'transaction')


def handle_form(form_func):
    def handle(**attrs):
        # Only managers or users with any of the roles in the 'forms'
        # content permission can modify forms (only managers if not set)
        if not app.dm.check_user_access('forms', ['manager']):
            raise Exception('Invalid access')
        # The 'config:permissions' form can only be modified by admins
        names = [attrs.get('name', '')]
        if 'id' in attrs:
            form = app.dm.get_form_by(id=attrs['id'])
            names.append(form.name if form else '')
        if 'config:permissions' in names and not app.user.is_admin:
            raise Exception('Invalid access: only admins can do this')
        return form_func(**attrs).json()

    return _handle_item(handle, 'form')


def handle_project(project_func, check=None):
    def handle(**attrs):
        if check:
            check(attrs)
        fix_dates(attrs, 'date')
        return project_func(**attrs).json()

    return _handle_item(handle, 'project')


def save_entry_files(entry, data):
    """ Function used when creating or updating an Entry.
    It will handle the upload of new files.
    """
    for f in request.files:
        file = request.files[f]

        fn = file.filename
        if fn:
            data[f] = fn
            file.save(app.dm.get_entry_path(entry, fn))


def clean_files(paths):
    for p in paths:
        if os.path.exists(p):
            os.remove(p)


def handle_puck(puck_func, managerOnly=False):
    def handle(**attrs):
        if not app.dm.check_user_access('pucks'):
            raise Exception('Invalid access')
        if managerOnly:
            if not app.user.is_manager:
                raise Exception('Invalid access: only managers can do this')
        else:
            app.dm.check_puck_update(attrs)
        return puck_func(**attrs).json()

    return _handle_item(handle, 'puck')


def create_item(name):
    def handle(**attrs):
        create_func = getattr(app.dm, 'create_%s' % name)
        item = create_func(**attrs)
        # For created items let's just return back the id
        return {'id': item.id}

    return _handle_item(handle, name)
