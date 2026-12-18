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
Blueprint and helpers shared by all the modules of the REST API.
"""

import json
import os
import time
import traceback
from glob import glob

import flask
from flask import current_app as app, request

from emhub.data.data_manager import SqlFilterError
from emhub.utils import datetime_from_isoformat, send_error, send_json_data
from emwrap.base.job_form import JobValidationError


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
