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
REST API: login and users.
"""

import os
import re
import traceback

import flask_login
from flask import current_app as app, request

from emhub.utils import send_error, send_json_data
from emhub.data import RegistrationError

from .common import (_handle_item, api_bp, filter_request, handle_user,
                     manager_required)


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


def _register_user(attrs, extra=None, notify=True):
    """ Create the user of register_user (see there) and send the
    'account.registered' notification (only with 'notify'). 'extra' is the
    initial user.extra (e.g. from an approved registration request). """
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

    if notify:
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
            if pi is None or not pi.is_pi or not pi.is_active:
                raise Exception(f"Invalid PI: {pi_id}")
        # Only one approval: the users' unique email (from this request)
        # refuses a second account. The mail is sent only after the request
        # is marked approved: if another manager denied it meanwhile, the
        # new user is deleted again and nobody gets a mail.
        user = _register_user({'name': data['name'],
                               'email': data['email'],
                               'phone': str(data.get('phone', '')),
                               'auth_local': True,
                               'roles': roles,
                               'pi_id': pi_id},
                              extra=extra, notify=False)
        try:
            app.dm.approve_registration_request(id=attrs['id'],
                                                user_id=user.id, data=data)
        except Exception:
            app.dm.delete_user(id=user.id)
            raise
        app.notify('account.registered', user=user, password_set=False)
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
