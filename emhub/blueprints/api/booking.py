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
REST API: templates, applications, resources and bookings.
"""

import traceback

import flask_login
from flask import current_app as app, request

from emhub.utils import datetime_from_isoformat, send_error, send_json_data

from .common import (_handle_item, api_bp, filter_request, handle_application,
                     handle_booking, handle_resource, handle_template,
                     manager_required)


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
