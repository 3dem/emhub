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

import copy
import os
import datetime as dt
import json
import sys
from collections import defaultdict
from glob import glob
from functools import wraps

import flask
import flask_login
from flask import current_app as app

from emhub.utils import (pretty_datetime, datetime_to_isoformat, pretty_date,
                         datetime_from_isoformat, get_quarter, pretty_quarter,
                         shortname, parse_int_range)

from emtools.utils import Pretty, Timer
from emtools.image import Thumbnail
from emtools.metadata import Bins, TsBins, EPU

from .report_sessions import session_people
from .project_activity import (project_activity, group_sessions_by_month,
                               split_days)

# Colors for non-regular booking types (shown in calendar and dashboard)
BOOKING_TYPES_COLORS = {
    'downtime': 'rgba(181,4,0,1.0)',
    'cryo-cycle': 'rgb(255,213,128,1.0)',
    'maintenance': 'rgba(255,107,53,1.0)',
    'repair': 'rgba(255,75,51,1.0)',
    'training': '#702963',
    'special': 'rgba(98,50,45,1.0)'
}

# Base64 thumbnails of resource images, keyed by (path, mtime)
_RESOURCE_THUMBNAILS = {}


class DataContent:
    """ This class acts as an intermediary between the DataManager and
    the Flask application.

    Here information is retrieved from the DataManager (dealing with stored
    data structure) and prepare the "content" for required views.
    """

    def __init__(self):
        """ Create a new content for the given Flask application. """
        self.app = app
        self._contentDict = {}

    def _dateStr(self, datetime):
        return

    def get_content_func(self, name):
        return self._contentDict.get(name, getattr(self, name, None))

    def get_data(self, name, **kwargs):
        if get_func := self.get_content_func(name):
            return get_func(**kwargs)
        else:
            raise Exception(f"Missing content function for '{name}'")

    def get(self, **kwargs):
        content_id = kwargs['content_id']
        get_func_name = content_id.replace('-', '_')
        return self.get_data(get_func_name, **kwargs)

    def content(self, func):
        self._contentDict[func.__name__] = func
        # No need for a do-nothing wrapper
        return func

    def get_lab_members(self, user):
        # FIXME: Check how we want to display units/teams or staff members
        # unit = user.staff_unit
        # if user.is_staff(unit):
        #     return [u.json() for u in self._get_facility_staff(unit)]

        pi = user.get_pi()
        if pi is None:
            return []
        members = [u.json() for u in pi.get_lab_members()]
        members.insert(0, pi.json())
        return members

    def set_form_values(self, form, values):
        """ Load values to form parameters based on the ids.
        """
        definition = form.definition
        values = values or {}  # Stored None in some booking.experiment

        def set_value(p):
            if 'id' not in p:
                return
            p['value'] = values.get(p['id'], p.get('default', ''))
            # Checkbox widgets (e.g. param_checkboxes.html) store each
            # option as a separate boolean value under the option id
            for o in p.get('options', []):
                if 'id' in o:
                    o['value'] = bool(values.get(o['id'], o.get('default', False)))

        if 'params' in definition:
            for p in definition['params']:
                set_value(p)
        else:
            for section in definition['sections']:
                for p in section['params']:
                    set_value(p)

    def load_form_content(self, form, data):
        """ Forms can define several 'content' to be loaded when
        rendering the form and its components.
        """
        if 'content' in form.definition:
            for contentFunc in form.definition['content']:
                data.update(self.get(content_id=contentFunc['func'],
                                     **contentFunc.get('kwargs', {})))

    def dynamic_form(self, form, **kwargs):
        form_values = kwargs.get('form_values', None) or {}
        if isinstance(form_values, str):
            form_values = json.loads(form_values)
        self.set_form_values(form, form_values)
        data = {'form': form,
                'definition': form.definition}
        self.load_form_content(form, data)
        return data

    def get_period(self, kwargs):
        """ Helper function to update period in kwargs if not present. """
        dm = self.app.dm  # shortcut
        period = None
        period_id = kwargs.get('period', None)

        if period_id is None:
            for p in dm.get_invoice_periods():
                if p.status == 'active':
                    period = p
        else:
            period = dm.get_invoice_period_by(id=int(period_id))

        kwargs['start'] = pretty_date(period.start)
        kwargs['end'] = pretty_date(period.end)

        return period

    def get_pi_user(self, kwargs):
        """ Helper function to get pi user. """
        u = self.app.user
        pi_id_value = kwargs.get('pi_id', u.id)
        bag_visible = kwargs.get('bag_visible', True)

        try:
            pi_id = int(pi_id_value)

        except Exception:
            raise Exception("Provide a valid integer id.")

        pi_user = self.app.dm.get_user_by(id=pi_id)
        if pi_user is None:
            raise Exception("Invalid user id: %s" % pi_id)

        def _has_access():
            if u.is_manager:
                return True

            if not u.is_pi:
                return False

            # When bag_visible is False, only the own PI can bee seen
            if not bag_visible and u.id != pi_user.id:
                return False

            pi_apps = set(a.id for a in pi_user.get_applications())
            u_apps = set(a.id for a in u.get_applications())

            return bool(pi_apps.intersection(u_apps))

        if not _has_access():
            raise Exception("You do not have access to this information. u.is_pi: %s" % u.is_pi)

        return pi_user

    def booking_to_event(self, booking, **kwargs):
        """ Return a dict that can be used as calendar Event object. """
        resource = booking.resource
        # Bookings should have resources, just in case an erroneous one
        if resource is None:
            resource = self.app.dm.Resource(
                name='Error: MISSING',
                status='inactive',
                tags='',
                image='',
                color='rgba(256, 256, 256, 1.0)',
                extra={})

        owner = booking.owner
        operator = booking.operator  # shortcut
        creator = booking.creator
        a = booking.application
        user = self.app.user
        dm = self.app.dm
        b_title = booking.title
        b_description = booking.description

        user_can_book = False
        # Define which users are allowed to modify the booking
        # - managers
        # - application creators
        # - the owner and pi of the owner
        can_modify_list = [owner.id] if owner else []

        if a is not None:
            can_modify_list.append(a.creator.id)

        if user.is_manager and (a is None or a.allows_access(user)):
            can_modify_list.append(user.id)

        pi = owner.get_pi() if owner else None
        if pi is not None:
            can_modify_list.append(pi.id)

        user_can_modify = user.id in can_modify_list
        user_can_view = user_can_modify or user.same_pi(owner)
        color = resource.color if resource else 'grey'

        application_label = 'None'

        types_colors = BOOKING_TYPES_COLORS
        # Short text for the calendar, shown after the resource name
        label = b_title or ''

        if booking.type in types_colors:
            color = types_colors[booking.type]
            title = f"{resource.name} ({booking.type.upper()}): {b_title}"
        elif booking.type == 'slot':
            label = ''
            color = color.replace('1.0', '0.5')  # transparency for slots
            title = "%s (SLOT): %s" % (resource.name,
                                       booking.slot_auth.get('applications', ''))
            user_can_book = user.can_book_slot(booking)
        else:
            # Show all booking information in title in some cases only
            display = dm.get_config('bookings')['display']
            emptyApp = a is None or not display['show_application']
            appStr = '' if emptyApp else ', %s' % a.code
            emptyPi = (owner is None or owner.is_manager or owner.is_pi or
                       pi is None or not display.get('show_pi', False))
            piStr = '' if emptyPi else shortname(pi) + '/'
            emptyOp = operator is None or not display.get('show_operator', False)
            opStr = '' if emptyOp else ' -> ' + shortname(operator)

            extra = "%s%s%s%s" % (piStr, shortname(owner), appStr, opStr)
            # Label: the operator only when it is not the owner
            sameOp = emptyOp or (owner is not None and operator.id == owner.id)
            label = "%s%s%s%s" % (piStr, shortname(owner), appStr,
                                  '' if sameOp else ' → ' + shortname(operator))
            if user_can_view:
                title = "%s (%s) %s" % (resource.name, extra, b_title)
                if b_title:
                    label += ' · ' + b_title
                if a:
                    application_label = a.code
                    if a.alias:
                        application_label += "  (%s)" % a.alias
            else:
                title = "%s (%s)" % (resource.name, extra)
                b_title = "Hidden title"
                b_description = "Hidden description"

        bd = {
            'id': booking.id,
            'title': title,
            'resource': {'id': resource.id},
            'start': datetime_to_isoformat(booking.start),
            'end': datetime_to_isoformat(booking.end),
            'color': color,
            'textColor': 'white',
            'booking_title': b_title,
            'type': booking.type,
            'label': label
        }
        if booking.type == 'slot':  # slot -> booking keeps the slot's operator
            bd['operator_id'] = operator.id if operator else None

        if kwargs.get('prettyDate', False):
            bd['pretty_start'] = pretty_datetime(booking.start)
            bd['pretty_end'] = pretty_datetime(booking.end)

        if kwargs.get('piApp', False):
            if pi is not None:
                bd['pi_id'] = pi.id
                bd['pi_name'] = pi.name

            app = booking.application
            if app is not None:
                bd['app_id'] = app.id

        return bd

    def _request_cached(self, key, func):
        """ Return func() cached for the current request (in flask.g), or
        just func() when there is no request context (e.g. scripts). """
        try:
            cache = flask.g.setdefault('_emhub_request_cache', {})
        except RuntimeError:
            return func()
        if key not in cache:
            cache[key] = func()
        return cache[key]

    def booking_from_entry(self, entry, scopes):
        """ Create a booking instance from an existing entry of type
        'microscope_access'
        """
        dm = self.app.dm  # shortcut

        if entry.type == 'access_microscopes':

            data = entry.extra['data']
            dstr = data.get('suggested_date', None)
            rid = int(data.get('microscope_id', 0))
            if dstr and rid:
                r = scopes[rid]
                days = data.get('days', '1')
                # When using 'default', we read the config in the entry form
                # (once per request, this is called for many entries)
                if days == 'default':
                    formDef = self._request_cached(
                        'form:access_microscopes',
                        lambda: dm.get_form_definition('access_microscopes'))
                    reqResources = formDef['config']['request_resources']
                    days = reqResources.get(r.name, {'days': '1'})['days']

                sdate = dm.date(dt.datetime.strptime(dstr, '%Y/%m/%d'))
                endDay = sdate + dt.timedelta(days=int(days) - 1)  # - 1
                p = entry.project

                edate = endDay.replace(hour=23, minute=59)
                return dm.Booking(
                    title='',
                    type='request',
                    start=sdate.replace(hour=9),
                    end=edate,
                    owner=p.user,
                    owner_id=p.user.id,
                    resource=r,
                    resource_id=rid,
                    project_id=p.id,
                    project=p,
                    extra={
                        'entry_id': entry.id
                    },
                    experiment={
                        'session_type': data.get('session_type', ''),
                        'bsl2': data.get('bsl2', False)
                    }
                )

    def booking_active_today(self, b):
        """ Return True if booking is active today. """
        dm = self.app.dm
        now = dm.now().date()
        # Allow users to create sessions during a grace time
        grace = dt.timedelta(hours=23)

        def _local(dt):
            return dm.dt_as_local(dt).date()

        # Started (today or before) and not ended, or ended within the grace
        # time; future bookings are not active
        started = _local(b.start) <= now
        return started and (now <= _local(b.end) or dm.now() - dm.dt_as_local(b.end) < grace)

    def user_profile_image(self, user):
        if image := getattr(user, 'profile_image', None):
            # The file name is the same after a new upload: add its
            # modification time so browsers do not show a cached one
            try:
                path = os.path.join(self.app.config['USER_IMAGES'], image)
                version = int(os.path.getmtime(path))
            except (KeyError, OSError):
                version = 0
            return flask.url_for('images.user_profile', user_id=user.id, v=version)
        else:
            return flask.url_for('images.static', filename='user-icon.png')

    def get_users_list(self, **kwargs):
        status = kwargs.get('status', 'active')
        all_users = self.app.dm.get_users()
        resources = {r.id: r.name for r in self.app.dm.get_resources()}
        users = []
        for u in all_users:
            if status == 'all' or u.status == status:
                u.image = self.user_profile_image(u)
                u.project_codes = [p.code for p in u.get_applications()]
                u.independent_names = [resources[rid] for rid in u.independent_resources
                                       if rid in resources]
                u.restricted_names = [resources[rid] for rid in u.restricted_resources
                                      if rid in resources]
                users.append(u)

        return {'users': users}

    def check_user_access(self, permissionKey, defaultRoles=None):
        if not self.app.dm.check_user_access(permissionKey, defaultRoles):
            raise Exception('Invalid access')

    def _get_facility_staff(self, unit):
        """ Return the list of facility personnel.
        First users in the list should  be the facility Head.
        """
        staff = []

        for u in self.app.dm.get_users():
            if u.is_staff(unit):
                if 'head' in u.roles:
                    staff.insert(0, u)
                else:
                    staff.append(u)

        return staff

    def _get_display_condition(self):
        """ Compose condition str for the get_sessions query.
        Depending on the user role we show specific sessions only.
        """
        user = self.app.user

        if user.is_manager:
            return None

        condition = 'operator_id == %s' % user.get_id()
        lab_members = user.get_lab_members()
        if user.is_pi and len(lab_members):
            membersId = ",".join(u.get_id() for u in lab_members)
            condition = "operator_id IN (%s)" % membersId

        return condition

    # NOTE: '_get_users_from_portal' used to live here. It fetched users
    # from the SciLifeLab Order Portal via self.app.sll_pm and was entirely
    # SLL-specific. Moved to emhub-sll-cryoem/data_content.py on
    # 2026-09-22, alongside PortalManager and the rest of the Portal
    # integration. See that repo's README.rst, section 6.

    def get_pi_labs(self, all=False):
        # Send a list of labs( used for possible owners of bookings or collaborators)
        # 1) Managers or admins can change the ownership to any user
        # 2) Application managers can change the ownership to any user in their
        #    application
        # 3) Other users can not change the ownership
        # If all = True, all labs will be returned
        user = self.app.user  # shortcut
        dm = self.app.dm

        if not user.is_authenticated:
            return []

        if user.is_manager or all:
            piList = [u for u in dm.get_users(condition='status="active"') if u.is_pi]
        elif user.is_application_manager:
            apps = [a for a in user.created_applications if a.is_active]
            piSet = {user.get_id()}
            piList = [user]
            for a in apps:
                for pi in a.users:
                    if pi.get_id() not in piSet:
                        piList.append(pi)
        elif user.is_pi:
            piList = [user]
        else:
            piList = []

        def _userjson(u):
            return {'id': u.id, 'name': u.name}

        # Group users by PI
        labs = []
        for u in piList:
            if u.is_pi:
                lab = [_userjson(u)] + [_userjson(u2) for u2 in u.get_lab_members()]
                labs.append(lab)

        # Group managers by staff units
        if user.is_manager:
            for unit in dm.get_staff_units():
                unit_members = [_userjson(u) for u in self._get_facility_staff(unit)]
                if unit_members:
                    labs.append(unit_members)

        return labs

    def get_possible_operators(self):
        dm = self.app.dm

        if self.app.user.is_authenticated and self.app.user.is_manager:
            return [{'id': u.id, 'name': u.name, 'roles': u.roles}
                    for u in dm.get_users() if 'manager' in u.roles]
        return []

    def get_booking_in_range(self, kwargs,
                             asJson=True, filter=None, bookingFunc=None):
        """ Return the list of bookings in the given time range.

         It will also attach PI information to each booking.
         This function is used from report functions.
         If 'start' and 'end' keys are not in kwargs, the current
         year quarter will be used for the range.

         Args:
             kwargs (dict): dict from where to read 'start' and 'end'
             asJson (bool): if True return json entries for each booking
             filter: function to filter bookings. If None, the non-slot bookings
                with non-zero cost resource will be used.
            bookingFunc: if asJson is True, function used to convert
                booking into a jsonDict. If it is none, booking_to_event is used.
        """

        if 'start' in kwargs and 'end' in kwargs:
            # d = request.json or request.form
            d = {'start': kwargs['start'], 'end': kwargs['end']}
        else:
            # If date range is not passed, let's use by default the
            # current quarter
            now = dt.datetime.now()
            qi = (now.month - 1) // 3
            # Dates are formatted as YYYY/MM/DD
            start, end = [
                ('01/01', '03/31'),
                ('04/01', '06/30'),
                ('07/01', '09/30'),
                ('10/01', '12/31')
            ][qi]
            d = {'start': '%d/%s' % (now.year, start),
                 'end': '%d/%s' % (now.year, end)
                 }

        bookings = self.app.dm.get_bookings_range(
            datetime_from_isoformat(d['start'].replace('/', '-')),
            datetime_from_isoformat(d['end'].replace('/', '-'))
        )

        bookingFunc = bookingFunc or self.booking_to_event

        def process_booking(b):
            if not asJson:
                return b
            return bookingFunc(b, prettyDate=True, piApp=True)

        def _filter(b):
            return b.resource.daily_cost > 0 and not b.is_slot

        filterFunc = filter or _filter
        bookings = [process_booking(b) for b in bookings if filterFunc(b)]

        return bookings, d

    def get_resources(self, **kwargs):
        user = self.app.user
        dm = self.app.dm

        if not user.is_authenticated:
            return {'resources': []}

        all = kwargs.get('all', False)
        get_image = kwargs.get('image', False)
        # Return only one resource with that id
        resource_id = kwargs.get('resource_id', None)

        def _image(r):
            if not get_image or r.id is None:
                return None

            fn = dm.get_resource_image_path(r)
            if os.path.exists(fn):
                # Thumbnails are rebuilt only when the image file changes
                key = (fn, os.path.getmtime(fn))
                if key not in _RESOURCE_THUMBNAILS:
                    thumb = Thumbnail(output_format='base64', max_size=(128, 128))
                    _RESOURCE_THUMBNAILS[key] = thumb.from_path(fn)
                return 'data:image/%s;base64, ' + _RESOURCE_THUMBNAILS[key]
            else:
                return flask.url_for('images.static', filename=r.image)

        def _filter(r):
            return (all or r.is_active) and ((not resource_id) or r.id == int(resource_id))

        resource_list = [
            {'id': r.id,
             'name': r.name,
             'status': r.status,
             'tags': r.tags,
             'requires_slot': r.requires_slot,
             'latest_cancellation': r.latest_cancellation,
             'color': r.color,
             'image': _image(r),
             # Restricted users can only book (or request) some instruments
             'user_allowed': user.is_manager or user.can_book_resource(r.id),
             'user_can_book': (dm.check_resource_access(r, 'create_booking')
                               and (user.is_manager or user.can_book_resource(r.id))),
             'is_microscope': r.is_microscope,
             'is_active': r.is_active,
             'min_booking': r.min_booking,
             'max_booking': r.max_booking,
             'daily_cost': r.daily_cost
             }
            for r in dm.get_resources() if _filter(r)
        ]
        return {'resources': resource_list}


    @Timer.timeit
    def get_user_projects(self, user, **kwargs):
        dm = self.app.dm
        status = kwargs.get('status', 'active')
        extra = 'extra' in kwargs
        pid = int(kwargs.get('pid', 0))
        scope = kwargs.get('scope', 'lab')
        stats = bool(int(kwargs.get('stats', 0)))

        project_perms = dm.get_config("permissions")['projects']
        project_config = dm.get_config("projects")

        view_options = project_perms['view_options']

        # FIXME Define access/permissions for other users
        projects = {}
        is_manager = user.is_manager

        if 'pid' in kwargs and not is_manager:
            raise Exception("You do not have permissions to see these projects")

        scopes_set = set(ps['key'] for ps in view_options)
        if 'scope' in kwargs and not scope in scopes_set:
            raise Exception(f"Invalid scope '{scope}', or invalid permissions.")

        pi_select = {}

        for p in dm.get_projects():
            if status and p.status != status:
                continue

            pi = p.user.get_pi()

            if pi:
                if pi.id not in pi_select:
                    pi_select[pi.id] = {'name': pi.name, 'count': 1}
                else:
                    pi_select[pi.id]['count'] += 1

            # Check filters to exclude projects from the list
            if pid and (not pi or pi.id != pid):
                continue

            # Show as visible if the user is manager or can edit a project
            # If not, some filters will be applied, based on user's lab
            if not is_manager and not user.can_edit_project(p):
                if scope == 'mine':
                    if user != p.user:
                        continue
                elif scope == 'lab':
                    if not user.same_pi(p.user):
                        continue

            if pi:
                apps = pi.get_applications()
                # skip this project from the list if the application is confidential
                # and the user has not access to it
                if apps and not apps[0].allows_access(user):
                    continue
            p.sessions = []
            p.samples = []
            projects[p.id] = p

        # Sample entries of the listed projects (one query for all of them),
        # only if config:projects has the 'samples' section (samples_config)
        samples_config = self.samples_config()
        show_samples = samples_config is not None
        if show_samples:
            for e in dm.get_entries(condition="type='sample'"):
                if e.project_id in projects:
                    projects[e.project_id].samples.append(
                        self.sample_info(e, samples_config))
            for p in projects.values():
                p.samples.sort(key=lambda si: si['id'])


        display_table = project_config.get('display_table', {})
        resource_days_tag = display_table.get('resource_days_tag', 'instrument')
        extra_columns = display_table.get('extra_columns',
                                          ['days', 'sessions', 'images', 'data'])

        if stats:
            # Load bookings, sessions and resources once and group them here,
            # instead of lazy-loading p.bookings / b.session / s.project
            # per item (that was thousands of queries for all projects)
            resources = {r.id: r for r in dm.get_resources()}
            bookings_by_project = defaultdict(list)
            bookings_by_id = {}
            for b in dm.get_bookings():
                bookings_by_id[b.id] = b
                if b.project_id in projects:
                    bookings_by_project[b.project_id].append(b)

            sessions = dm.get_sessions()
            session_projects = dm.get_session_project_ids(sessions)
            for s in sessions:
                if (s_pid := session_projects[s.id]) in projects:
                    projects[s_pid].sessions.append(s)

            # Dates of the project entries for the activity span (one query)
            entry_dates = defaultdict(list)
            for e in dm.get_entries(condition="project_id IS NOT NULL"):
                if e.project_id in projects:
                    entry_dates[e.project_id].append(e.date)

            def _microscope_days(b):
                r = resources.get(b.resource_id)
                # Only count days for microscopes
                if r is None or resource_days_tag not in r.tags:
                    return 0
                return b.units(hours=24)

            # Microscope days of each project: a booking counts for the
            # projects of its sessions (each session belongs to a single
            # project), split by number of sessions in half-day units, or
            # for the booking's project when it has no sessions
            booking_session_projects = defaultdict(lambda: defaultdict(int))
            for s in sessions:
                if s.booking_id and (s_pid := session_projects[s.id]):
                    booking_session_projects[s.booking_id][s_pid] += 1
            project_days = defaultdict(float)
            for b in bookings_by_id.values():
                owners = (booking_session_projects.get(b.id)
                          or ({b.project_id: 1} if b.project_id else {}))
                if not owners or not (b_days := _microscope_days(b)):
                    continue
                for prj_id, d in split_days(b_days, owners).items():
                    if prj_id in projects:
                        project_days[prj_id] += d

            now = dm.now()

            def _session_date(s):
                if s.start:
                    return s.start
                b = bookings_by_id.get(s.booking_id)
                return b.start if b else None

            # Update Sessions stats
            for p in projects.values():
                days = project_days[p.id]
                days = int(days) if days == int(days) else days

                # Images and size from all sessions of the project, the
                # same ones listed in the sessions dialog
                session_items = []
                for s in p.sessions:
                    r = resources.get(s.resource_id)
                    owner, staff = session_people(bookings_by_id.get(s.booking_id))
                    session_items.append({
                        'session': s,
                        'owner': owner,
                        'staff': staff,
                        'date': _session_date(s),
                        'resource': r.name if r else '',
                        'images': s.images or 0,
                        'size': s.size or 0
                    })
                images = sum(si['images'] for si in session_items)
                size = sum(si['size'] for si in session_items)

                # Activity: project entries plus bookings and sessions
                # that already started (upcoming bookings are not counted)
                events = [(d, False) for d in entry_dates[p.id]]
                events.extend((b.start, False)
                              for b in bookings_by_project[p.id]
                              if b.start and b.start <= now)
                events.extend((si['date'], True) for si in session_items
                              if si['date'] and si['date'] <= now)

                p.session_groups = group_sessions_by_month(session_items)
                p.activity = project_activity(events)
                p.stats = {
                    'days': days,
                    'sessions': len(session_items),
                    'images': images,
                    'size': Pretty.size(size),
                    'size_bytes': size
                }
                p.user_can_edit = user.can_edit_project(p)
                p.display_title = 'Hidden title' if (p.is_confidential and not p.user_can_edit) else p.title


        can_create = self.app.dm.user_can_create_projects(self.app.user)
        # Local creation date of each project (month bars of the header)
        created = {p.id: dm.dt_as_local(p.date).isoformat()
                   for p in projects.values() if p.date}
        return {'projects': projects.values(),
                'created': created,
                'user_can_create_projects': can_create,
                'show_extra': extra and user.is_admin,
                'pi_select': pi_select,
                'pid': pid,
                'possible_scopes': view_options,
                'scope': scope,
                'resource_days_tag': resource_days_tag,
                'extra_columns': extra_columns,
                'show_samples': show_samples,
                'samples_required': self.samples_required(samples_config),
                'stats': stats
                }

    def samples_config(self):
        """ The 'samples' section of config:projects, or None. Without it,
        the samples of a project (entries of type 'sample') are not shown
        in the projects list, the project page and dialog and the booking
        form. All its keys are optional:
            "samples": {
                "required": true,
                "status_colors": {"Ready": "info", "Approved": "success"}
            }
        required: a project without samples is shown as a warning (the rule
            itself, if any, is of the instance: core does not check it).
        status_colors: color of the sample pill by the value of its
            'status' field (Bootstrap badge colors), gray if not listed.
        """
        config = self.app.dm.get_config('projects').get('samples', None)
        return config if isinstance(config, dict) else None

    @staticmethod
    def samples_required(samples_config):
        return bool((samples_config or {}).get('required', False))

    @staticmethod
    def sample_info(entry, samples_config=None):
        """ Name and status of a 'sample' entry, to display it as a pill
        (colored by its status, see samples_config). """
        data = (entry.extra or {}).get('data', {})
        status = data.get('status', '')
        colors = (samples_config or {}).get('status_colors', None) or {}
        return {
            'id': entry.id,
            'project_id': entry.project_id,
            'name': data.get('name') or entry.title or f'Sample {entry.id}',
            'status': status,
            'status_class': f"badge-{colors.get(status, 'secondary')}"
        }

    def get_session_data(self, session, **kwargs):
        result = kwargs.get('result', 'micrographs')

        defocus = []
        defocusAngle = []
        resolution = []
        astigmatism = []
        timestamps = []
        gridsquares = []
        tsRange = {}
        beamshifts = []
        tsList = []
        micIds = []  # Ids used to load each micrograph (load_micrograph_data)

        # The OTF project might not be ready yet, e.g. its folder is being
        # created again after a clean restart of the OTF
        try:
            sdata = self.app.dm.get_processing_project(session_id=session.id)['project']
            otfMessage = '' if sdata else 'The OTF project is not created yet.'
        except Exception as e:
            sdata = None
            otfMessage = f'The OTF project is not ready yet ({e}).'
        # Error from the session worker (e.g. creating the OTF project)
        otfConf = (session.extra or {}).get('otf') or {}
        if otfConf.get('status') == 'failed' and otfConf.get('error'):
            otfMessage = f"OTF failed: {otfConf['error']}"

        def _microns(v):
            return round(v * 0.0001, 3)

        def _ts(fn):
            # The micrograph .mrc might be removed, keeping its thumbnail
            return Thumbnail.MicrographCache(sdata.path).mtime(fn)

        data = {
            'session': session.json(),
            'classes2d': []
        }

        if sdata:
            data['stats'] = sdata.get_stats()
        else:
            data['stats'] = {'movies': {'count': 0}, 'ctfs': {'count': 0},
                             'classes2d': 0, 'coordinates': {'count': 0}}
            data['otf_message'] = otfMessage

        if result == 'micrographs':
            firstMic = lastMic = None
            dbins = Bins([1, 2, 3])
            rbins = Bins([3, 4, 6])
            epuData = None

            if sdata and data['stats']['ctfs']['count'] > 0:
                for i, mic in enumerate(sdata.get_micrographs()):
                    micFn = mic['micrograph']
                    micName = mic.get('micName', micFn)
                    micIds.append(mic.get('micId') or i + 1)
                    gridsquares.append(mic.get('gs', None))
                    if not defocus:
                        firstMic = micFn
                    lastMic = micFn
                    d = _microns(mic['ctfDefocus'])
                    defocus.append(d)
                    dbins.addValue(d)
                    defocusAngle.append(mic['ctfDefocusAngle'])
                    astigmatism.append(_microns(mic['ctfAstigmatism']))
                    r = round(mic['ctfResolution'], 3)
                    resolution.append(r)
                    rbins.addValue(r)
                    if 'ts' in mic:
                        tsList.append(mic['ts'] * 1000)  # Timestamp in milliseconds

                tsFirst = _ts(firstMic) if firstMic else None
                tsLast = _ts(lastMic) if lastMic else None
                if tsFirst is not None and tsLast is not None:
                    step = (tsLast - tsFirst) / len(defocus)
                else:
                    tsFirst = dt.datetime.timestamp(dt.datetime.now())
                    step = 1000
                    tsLast = tsFirst + len(defocus) * step

                epuData = sdata.getEpuData()
                if epuData is None:
                    beamshifts = []
                else:
                    beamshifts = [{'x': row.beamShiftX, 'y': row.beamShiftY}
                                  for row in epuData.moviesTable]
                tsRange = {'first': tsFirst * 1000,  # Timestamp in milliseconds
                           'last': tsLast * 1000,
                           'step': step * 1000}
            data.update({
                'defocus': defocus,
                'defocusAngle': defocusAngle,
                'astigmatism': astigmatism,
                'resolution': resolution,
                'tsRange': tsRange,
                'timestamps': tsList,
                'micIds': micIds,
                'beamshifts': beamshifts,
                'defocus_bins': dbins.toList(),
                'resolution_bins': rbins.toList(),
                'gridsquares': gridsquares,
                'gs_info': True,  # epuData is not None,
                'ctfs_run_id': sdata.get_ctfs_runid() if sdata else ''
            })

        elif result == 'classes2d':
            if not sdata:
                raise Exception(otfMessage)
            runId = int(kwargs.get('run_id', -1))

            if selection := kwargs.get('selection', None):  # Save selection file, not load classes 2d
                data['selection_file'] = sdata.save_classes2d_selection(runId, selection)
            else:
                data['classes2d'] = sdata.get_classes2d(runId=runId)

        return data

    def get_news(self, **kwargs):
        """ Return news after creating HTML markup. """
        from markupsafe import Markup
        status = kwargs.get('status', 'all')
        dm = self.app.dm  # shortcut
        news = ([], [])  # active/inactive lists

        project = dm.get_project_by(status='special:news')
        if project is not None:
            for e in project.entries:
                data = e.extra['data']
                active = data.get('active', False)
                i = 0 if active else 1
                updated = dm.dt_as_local(e.last_update_date or e.date)
                news[i].append({
                    'id': e.id,
                    'title': e.title,
                    'text': e.description,
                    'html': Markup(e.description),
                    # Plain text of the HTML, for one line excerpts
                    'excerpt': Markup(e.description or '').striptags(),
                    'active': active,
                    'type': data['type'],
                    'updated': updated.strftime('%b %d, %Y'),
                    'updated_iso': updated.isoformat(),
                    'updated_by': shortname(e.last_update_user),
                    'data': data
                })

        return {
            'news': news,
            'display': kwargs.get('display', 'table'),
            'project_id': project.id if project else 0
        }

    INVENTORY_STATUS = 'special:inventory'

    def get_inventory_projects(self):
        dm = self.app.dm
        return dm.get_projects(
            condition=f'status="{self.INVENTORY_STATUS}"',
            orderBy='title',
        )

    def get_inventory_project(self, project_id):
        """Return an inventory project by id."""
        dm = self.app.dm
        project_id = int(project_id)
        project = dm.get_project_by(id=project_id)
        if project is None or project.status != self.INVENTORY_STATUS:
            raise Exception(f"Invalid inventory id: {project_id}")
        return project

    @staticmethod
    def _inventory_item_availability(quantity, data):
        low_val = data.get('low')
        medium_val = data.get('medium')

        low = medium = None
        if low_val not in (None, ''):
            try:
                low = int(low_val)
            except (TypeError, ValueError):
                pass
        if medium_val not in (None, ''):
            try:
                medium = int(medium_val)
            except (TypeError, ValueError):
                pass

        if low is None and medium is None:
            return None
        if low is not None and quantity < low:
            return 'low'
        if medium is not None and quantity < medium:
            return 'medium'
        return 'in-stock'

    @staticmethod
    def get_inventory_info_columns(project):
        """Return the info columns defined for an inventory (list of
        {'id': ..., 'label': ...}). All items share the same columns and
        they are displayed in the inventory table."""
        cols = (project.extra or {}).get('info_columns') or []
        return [c for c in cols if c.get('id')]

    @staticmethod
    def get_inventory_extra_columns(project):
        """Return the extra columns defined for an inventory. They are not
        displayed in the table, only in the item form and details."""
        cols = (project.extra or {}).get('extra_columns') or []
        return [c for c in cols if c.get('id')]

    def inventory_item_form_definition(self, project, definition, values):
        """Return a copy of the inventory_item form definition organized in
        sections: built-in, info columns and extra columns."""
        definition = copy.deepcopy(definition)

        def params(columns):
            return [{'id': c['id'], 'label': c['label'],
                     'value': values.get(c['id'], '')} for c in columns]

        builtin = definition.pop('params')
        sections = [{'label': 'Built-in', 'params': builtin}]
        info = params(self.get_inventory_info_columns(project))
        extra = params(self.get_inventory_extra_columns(project))
        if info:
            sections.append({'label': 'Info', 'params': info})
        if extra:
            sections.append({'label': 'Extra', 'params': extra})
        definition['sections'] = sections
        return definition

    def get_inventory_item_details(self, item_id):
        """Return all the information of an item as sections of
        (label, value) pairs for display."""
        dm = self.app.dm
        entry = dm.get_entry_by(id=int(item_id))
        if entry is None or entry.type != 'inventory_item':
            raise Exception(f"Invalid inventory item id: {item_id}")
        project = entry.project
        if project.status != self.INVENTORY_STATUS:
            raise Exception(f"Entry {item_id} does not belong to an inventory project")

        item = next(i for i in self.get_inventory_items_with_operations(project)
                    if i['id'] == entry.id)
        data = item['data']
        currency = dm.get_config('resources').get('currency', '')
        cost = f"{item['total_cost']} {currency}".strip()

        builtin = [
            ('Title', item['title']),
            ('Description', item['description']),
            ('Quantity', item['quantity']),
            ('Low value', data.get('low', '')),
            ('Medium value', data.get('medium', '')),
            ('Status', item['availability'] or ''),
            ('Total cost', cost),
            ('Last updated', item['date']),
        ]

        def pairs(columns):
            return [(c['label'], data.get(c['id'], '')) for c in columns]

        sections = [('Built-in', builtin)]
        for label, cols in [
                ('Info', self.get_inventory_info_columns(project)),
                ('Extra', self.get_inventory_extra_columns(project))]:
            if cols:
                sections.append((label, pairs(cols)))

        return {'item': item, 'inventory': project, 'sections': sections}

    def get_inventory_items(self, project):
        items = []
        entry_type = 'inventory_item'
        info_columns = self.get_inventory_info_columns(project)
        # Skip entries that are being created
        entries = [e for e in project.entries if e.id]


        for e in sorted(entries, key=lambda x: x.id, reverse=True):
            if e.type != entry_type:
                continue
            data = e.extra.get('data', {})
            icon = data.get('icon')
            icon_url = None
            if icon:
                icon_url = flask.url_for('images.entry', entry=e.id, file=icon)
            items.append({
                'id': e.id,
                'title': e.title,
                'quantity': int(data.get('quantity', 0)),
                'total_cost': 0.0,
                'history': [],
                'date': e.date,
                'description': e.description,
                'data': data,
                'info': [data.get(c['id'], '') for c in info_columns],
                'icon_url': icon_url,
            })

        return items

    @staticmethod
    def _inventory_operation_item_id(data, inventory_items):
        """Resolve item id from operation data (``item`` or backup ``item_index``)."""
        item_id = data.get('item')
        if item_id not in (None, ''):
            return int(item_id)

        item_index = data.get('item_index')
        if item_index in (None, ''):
            return None

        sorted_ids = sorted(item['id'] for item in inventory_items)
        item_index = int(item_index)
        if item_index < 0 or item_index >= len(sorted_ids):
            return None
        return sorted_ids[item_index]

    def _apply_inventory_operations(self, project, inventory_items):
        items_dict = {item['id']: item for item in inventory_items}
        entry_type_operations = {
            'inventory_add': 1,
            'inventory_remove': -1,
        }

        for e in project.entries:
            if not e.id:
                continue

            data = e.extra.get('data', {})

            if sign := entry_type_operations.get(e.type, None):
                item_id = self._inventory_operation_item_id(data, inventory_items)
                if item_id is None:
                    continue

                quantity = sign * int(data.get('quantity', 0))
                if item := items_dict.get(item_id, None):
                    item['quantity'] += quantity
                    if e.type == 'inventory_add':
                        cost_val = data.get('total_cost', 0)
                        try:
                            item['total_cost'] += float(cost_val) if cost_val not in (None, '') else 0.0
                        except (TypeError, ValueError):
                            pass
                    item['history'].append({
                        'type': e.type,
                        'quantity': quantity,
                        'date': e.date,
                        'user': e.last_update_user.email,
                    })
                else:
                    raise Exception(f"Item ID {item_id} not found in inventory items")

        return inventory_items

    def get_inventory_items_with_operations(self, project):
        inventory_items = self.get_inventory_items(project)
        inventory_items = self._apply_inventory_operations(project, inventory_items)
        for item in inventory_items:
            item['availability'] = self._inventory_item_availability(
                item['quantity'], item['data'])
        return inventory_items

    def get_inventory_summary(self, project):
        inventory_items = self.get_inventory_items_with_operations(project)
        low_count = medium_count = 0
        for item in inventory_items:
            status = self._inventory_item_availability(item['quantity'], item['data'])
            if status == 'low':
                low_count += 1
            elif status == 'medium':
                medium_count += 1

        return {
            'id': project.id,
            'title': project.title,
            'description': project.description or '',
            'info_columns': self.get_inventory_info_columns(project),
            'total_items': len(inventory_items),
            'low_count': low_count,
            'medium_count': medium_count,
        }

    NO_GROUP = {'id': 'none', 'label': 'No group'}

    def get_inventory_groups(self):
        """Return the inventory groups defined in config:inventories."""
        return self.app.dm.get_config('inventories').get('groups', [])

    @staticmethod
    def get_inventory_project_group(project):
        """Return the group id of an inventory ('' if none)."""
        extra = project.extra or {}
        if 'group' in extra:
            return extra['group'] or ''
        groups = extra.get('groups')  # older multi-group value
        return groups[0] if groups else ''

    def get_inventories_by_group(self):
        """Return a list of {'group': ..., 'inventories': [...]} with the
        inventory summaries of each group (config order). Inventories without
        a valid group go into a final 'No group' section, if any."""
        groups = self.get_inventory_groups()
        group_ids = {g['id'] for g in groups}

        by_group = defaultdict(list)
        for p in self.get_inventory_projects():
            group = self.get_inventory_project_group(p)
            if group not in group_ids:
                group = self.NO_GROUP['id']
            by_group[group].append(self.get_inventory_summary(p))

        all_groups = list(groups)
        if by_group[self.NO_GROUP['id']]:
            all_groups.append(self.NO_GROUP)

        return [{'group': g, 'inventories': by_group[g['id']]}
                for g in all_groups]

    def get_inventories(self, **kwargs):
        """Return the inventories organized by group (one section per group).
        The ``group`` argument is the group shown by default ('' for all)."""
        sections = self.get_inventories_by_group()
        all_groups = [s['group'] for s in sections]

        # Group shown by default (all of them if not given or unknown)
        all_ids = [g['id'] for g in all_groups]
        active_group = kwargs.get('group', '')
        if active_group not in all_ids:
            active_group = ''

        return {
            'groups': all_groups,
            'active_group': active_group,
            'sections': sections,
        }

    @staticmethod
    def parse_inventory_ids(inventory_param, all_projects):
        """Parse ``inventory`` kwarg: all inventories, or comma-separated ids."""
        if inventory_param in (None, '', '0'):
            return [p.id for p in all_projects]

        ids = []
        seen = set()
        for part in str(inventory_param).split(','):
            part = part.strip()
            if not part:
                continue
            try:
                inv_id = int(part)
            except (TypeError, ValueError):
                raise Exception(f"Invalid inventory id: {part!r}")
            if inv_id in seen:
                continue
            seen.add(inv_id)
            ids.append(inv_id)

        if not ids:
            raise Exception("Please specify an inventory (inventory id).")
        return ids

    def get_inventory(self, **kwargs):
        """Return items for one or more inventory projects.

        The ``inventory`` (or ``project_id``) argument may be a single id or a
        comma-separated list of ids. Use ``0`` or omit it to select all
        inventories.
        """
        inventory_param = kwargs.get('inventory') or kwargs.get('project_id')
        all_projects = self.get_inventory_projects()
        valid_ids = {p.id for p in all_projects}

        selected_ids = self.parse_inventory_ids(inventory_param, all_projects)
        for inv_id in selected_ids:
            if inv_id not in valid_ids:
                raise Exception(f"There is no inventory with id: {inv_id}")

        group_labels = {g['id']: g['label'] for g in self.get_inventory_groups()}
        sections = []
        for inv_id in selected_ids:
            project = self.get_inventory_project(inv_id)
            group = self.get_inventory_project_group(project)
            sections.append({
                'inventory': {
                    'id': project.id,
                    'title': project.title,
                    'group_label': group_labels.get(group, ''),
                },
                'info_columns': self.get_inventory_info_columns(project),
                'project_id': project.id,
                'inventory_items': self.get_inventory_items_with_operations(project),
            })

        if not sections:
            raise Exception("No inventories found.")

        dm = self.app.dm
        currency = dm.get_config('resources').get('currency', '')

        first = sections[0]
        return {
            'inventory_sections': sections,
            'inventory_groups': self.get_inventories_by_group(),
            'selected_inventory_ids': selected_ids,
            'inventory_items': first['inventory_items'],
            'project_id': first['project_id'],
            'inventory': first['inventory'],
            'currency': currency,
        }

    def get_inventory_item_history(self, item_id):
        """Return add/remove history for an inventory item with running balance."""
        dm = self.app.dm
        item_id = int(item_id)
        item_entry = dm.get_entry_by(id=item_id)

        if item_entry is None or item_entry.type != 'inventory_item':
            raise Exception(f"Invalid inventory item id: {item_id}")

        project = dm.get_project_by(id=item_entry.project_id)
        if project is None or project.status != self.INVENTORY_STATUS:
            raise Exception(f"Entry {item_id} does not belong to an inventory project")

        initial_qty = int(item_entry.extra.get('data', {}).get('quantity', 0))
        operations = []
        total_cost = 0.0
        inventory_items = self.get_inventory_items(project)

        for e in project.entries:
            if e.type not in ('inventory_add', 'inventory_remove'):
                continue

            data = e.extra.get('data', {})
            op_item_id = self._inventory_operation_item_id(data, inventory_items)
            if op_item_id != item_id:
                continue

            qty = int(data.get('quantity', 0))
            is_add = e.type == 'inventory_add'
            signed_qty = qty if is_add else -qty

            if is_add:
                cost_val = data.get('total_cost', 0)
                try:
                    cost = float(cost_val) if cost_val not in (None, '') else 0.0
                except (TypeError, ValueError):
                    cost = 0.0
                total_cost += cost
            else:
                cost = 0.0

            operations.append({
                'entry_id': e.id,
                'entry_type': e.type,
                'date': e.date,
                'operation': 'Add' if is_add else 'Remove',
                'quantity': signed_qty,
                'quantity_display': f"+{qty}" if is_add else f"-{qty}",
                'cost': cost,
            })

        operations.sort(key=lambda x: x['date'])
        balance = initial_qty
        for op in operations:
            balance += op['quantity']
            op['balance'] = balance

        operations.sort(key=lambda x: x['date'], reverse=True)

        currency = dm.get_config('resources').get('currency', '')

        return {
            'item': {
                'id': item_id,
                'title': item_entry.title,
            },
            'inventory': {
                'id': project.id,
                'title': project.title,
            },
            'history': operations,
            'total_cost': total_cost,
            'currency': currency,
            'project_id': project.id,
        }


def _pucks_range_condition(kwargs):
    """ Return the normalized 'min-max' pucks_range and the condition
    to query the pucks. pucks_range comes from the URL, so it is parsed
    to int before going into the SQL condition. """
    min_id, max_id = parse_int_range(kwargs.get('pucks_range'), (1, 9999))
    return '%d-%d' % (min_id, max_id), 'id>=%d and id<=%d' % (min_id, max_id)


# Inventory operations: entry type -> sign of the quantity change
INVENTORY_OPS = {'inventory_add': 1, 'inventory_remove': -1}


def register_content(dc):

    def _check_pucks_manager():
        if not app.user.is_manager:
            raise Exception('Invalid access: only managers can do this')

    def _get_puck(puck_id):
        """ Return the puck if the current user can see it. """
        puck = app.dm.get_puck_by(id=puck_id)
        if puck is None:
            raise Exception("Puck %s not found" % puck_id)
        if not puck.can_view(app.user):
            raise Exception("Invalid access to puck %s" % puck_id)
        return puck

    @dc.content
    def pucks(**kwargs):
        dc.check_user_access('pucks')
        # The page opens with the first cane selected (not the ajax parts)
        kwargs.setdefault('default_cane', True)

        dm = app.dm  # shortcut
        dewar = cane = puck = None
        
        # JMRT: 2026-05-27: range is used to limit the number of pucks to load
        pucks_range, condStr = _pucks_range_condition(kwargs)
        pucks = dm.get_pucks(condition=condStr, orderBy='id')
        # All pucks are loaded to show the occupancy, but non-managers
        # can only see details of the pucks assigned to their lab
        storage = dm.PuckStorage(pucks, user=app.user)

        # This function is used when selecting a dewar or a cane or a puck
        if dewar_id := int(kwargs.get('dewar', 0) or 0):
            dewar = storage.get_dewar(dewar_id)
            if cane_id := int(kwargs.get('cane', 0) or 0):
                cane = storage.get_cane(dewar_id, cane_id)
        elif kwargs.get('default_cane'):
            # Open the page with the first visible cane selected
            for d in storage.visible_dewars():
                if d['canes']:
                    dewar, cane = storage.get_dewar(d['id']), d['canes'][0]
                    break
        if puck_id := int(kwargs.get('puck', 0) or 0):
            puck = storage.get_puck(puck_id)
            if not storage.can_view(puck):
                raise Exception("Invalid access to puck %s" % puck_id)

        return {
            'storage': storage,
            'dewar': dewar,
            'cane': cane,
            'puck': puck,
            'pucks_range': pucks_range,
            'dewars_form': dm.get_form_by_name('config:dewars'),
        }

    @dc.content
    def pucks_cane(**kwargs):
        return pucks(default_cane=False, **kwargs)

    @dc.content
    def pucks_cane_details(**kwargs):
        return pucks(default_cane=False, **kwargs)

    @dc.content
    def pucks_all_table(**kwargs):
        return pucks(default_cane=False, **kwargs)

    @dc.content
    def puck_details(**kwargs):
        return pucks(default_cane=False, **kwargs)

    def _cane_role_options(cane):
        """ Roles that can be granted access to a cane's pucks (managers
        and admins already have full access), plus the ones already set. """
        roles = [r for r in app.dm.USER_ROLES if r not in ('admin', 'manager')]
        return roles + [r for r in cane.get('roles') or [] if r not in roles]

    @dc.content
    def dewar_form(**kwargs):
        """ Add (dewar_id=0) or edit a dewar of config:dewars, managers only. """
        dc.check_user_access('pucks')
        _check_pucks_manager()

        dm = app.dm
        config_form = dm.get_form_by_name('config:dewars')
        if config_form is None:
            raise Exception("Missing config:dewars form")

        pucks_range, condStr = _pucks_range_condition(kwargs)
        storage = dm.PuckStorage(dm.get_pucks(condition=condStr, orderBy='id'))
        dewar_id = int(kwargs.get('dewar_id', 0) or 0)
        is_new = dewar_id <= 0
        if is_new:
            dewar = {'id': storage.next_dewar_id(), 'label': '', 'canes': []}
        else:
            dewar = storage.get_dewar(dewar_id)

        return {
            'dewar': dewar,
            'is_new': is_new,
            'form_id': config_form.id,
            'canes_count': len(dewar.get('canes', [])),
            'pucks_count': len(list(storage.pucks(dewar['id']))) if not is_new else 0,
            'storage': storage,
        }

    @dc.content
    def cane_form(**kwargs):
        dc.check_user_access('pucks')
        _check_pucks_manager()

        dm = app.dm
        dewar_id = int(kwargs.get('dewar_id', 0) or 0)
        cane_id = int(kwargs.get('cane_id', 0) or 0)
        is_new = cane_id <= 0

        config_form = dm.get_form_by_name('config:dewars')
        if config_form is None:
            raise Exception("Missing config:dewars form")

        pucks_range, condStr = _pucks_range_condition(kwargs)
        pucks = dm.get_pucks(condition=condStr, orderBy='id')
        storage = dm.PuckStorage(pucks)

        if is_new:
            if not dewar_id:
                raise Exception("dewar_id is required to add a cane")
            storage.get_dewar(dewar_id)
            cane = {
                'id': storage.next_cane_id(dewar_id),
                'label': '',
                'color': '#d3d3d3',
            }
            cane_pucks = []
        else:
            cane = storage.get_cane(dewar_id, cane_id)
            cane_pucks = [
                {'id': p.id, 'label': p.label, 'position': p.position}
                for p in storage.pucks(dewar_id, cane_id)
            ]
            location_value = storage.cane_location_value(dewar_id, cane_id)
            location_options = storage.cane_location_options(dewar_id, cane_id)

        dewar = storage.get_dewar(dewar_id)
        result = {
            'cane': cane,
            'dewar_id': dewar_id,
            'dewar_label': storage.dewar_display_label(dewar),
            'cane_id': cane['id'],
            'is_new': is_new,
            'form_id': config_form.id,
            'color_value': cane.get('color') or '#d3d3d3',
            'cane_pucks': cane_pucks,
            # Roles granted access to the pucks of this cane
            'cane_roles': cane.get('roles') or [],
            'roles_level': cane.get('roles_level') or dm.Puck.ACCESS_READ,
            'role_options': _cane_role_options(cane),
            'access_levels': dm.Puck.ACCESS_LEVELS,
            'storage': storage,
        }
        if not is_new:
            result['location_value'] = location_value
            result['location_options'] = location_options
        return result

    @dc.content
    def puck_form(**kwargs):
        from types import SimpleNamespace
        dc.check_user_access('pucks')

        dm = app.dm
        puck_id = int(kwargs.get('puck_id', 0) or 0)

        pucks_range, condStr = _pucks_range_condition(kwargs)
        pucks = dm.get_pucks(condition=condStr, orderBy='id')
        storage = dm.PuckStorage(pucks)

        is_new = puck_id <= 0
        if is_new:
            dewar_id = int(kwargs.get('dewar', 0) or 0)
            cane_id = int(kwargs.get('cane', 0) or 0)
            position = int(kwargs.get('position', 0) or 0)
            _check_pucks_manager()
            if not dewar_id or not cane_id or not position:
                raise Exception("dewar, cane and position are required for a new puck")
            if storage.puck_at(dewar_id, cane_id, position):
                raise Exception("Position %s is already occupied" % position)

            dewar = storage.get_dewar(dewar_id)
            dewar_label = storage.dewar_display_label(dewar)
            cane = storage.get_cane(dewar_id, cane_id)
            cane_label = storage.cane_display_label(cane)
            location_value = storage.location_value(dewar_id, cane_id, position)
            location_options = [{
                'value': location_value,
                'label': '%s / %s / %s' % (dewar_label, cane_label, position),
            }]
            puck = SimpleNamespace(
                id=None,
                label='',
                color='#d3d3d3',
                dewar=dewar_id,
                cane=cane_id,
                position=position,
            )
            puck_extra = {}
        else:
            puck = _get_puck(puck_id)
            if not puck.can_edit_label(app.user):
                raise Exception("Invalid access: can not edit puck %s" % puck_id)
            location_value = storage.location_value(
                puck.dewar, puck.cane, puck.position)
            location_options = storage.location_options(puck_id=puck.id)
            puck_extra = dict(puck.extra or {})

        can_manage = app.user.is_manager
        access = {}
        pis = []
        if can_manage:
            # Lab access is edited in its own widget, not in the extra JSON
            access = {int(k): v for k, v in puck_extra.pop('access', {}).items()}
            pis = [u for u in dm.get_users(orderBy='name') if u.is_pi
                   and (u.is_active or u.id in access)]

        return {
            'puck': puck,
            'storage': storage,
            'is_new': is_new,
            'location_value': location_value,
            'location_options': location_options,
            'puck_extra': puck_extra,
            'can_manage': can_manage,
            'access': access,
            'access_levels': dm.Puck.ACCESS_LEVELS,
            'pis': pis,
        }

    def _gridbox_modified_date(gridbox):
        """ Local date-time string when the gridbox was last modified. """
        if not gridbox or not gridbox.get('modified_date'):
            return ''
        modified = datetime_from_isoformat(gridbox['modified_date'])
        return app.dm.dt_as_local(modified).strftime('%Y-%m-%d %H:%M')

    @dc.content
    def puck_gridbox_form(**kwargs):
        dc.check_user_access('pucks')

        dm = app.dm
        puck_id = int(kwargs.get('puck_id', 0) or 0)
        position = int(kwargs.get('position', 0) or 0)
        puck = _get_puck(puck_id)

        form = dm.get_form_by_name('form:puck_gridbox')
        if form is None:
            raise Exception("Missing form:puck_gridbox")

        gridboxes_snapshot = copy.deepcopy(puck.gridboxes())
        gridbox = puck.get_gridbox(position)
        if 'form_values' not in kwargs and gridbox:
            kwargs['form_values'] = json.dumps(gridbox)

        data = dc.dynamic_form(form, **kwargs)
        data.update({
            'puck_id': puck_id,
            'position': position,
            'has_gridbox': gridbox is not None,
            'gridbox': gridbox,
            'modified_date': _gridbox_modified_date(gridbox),
            'gridboxes_snapshot': gridboxes_snapshot,
            'can_edit': puck.can_edit_occupancy(app.user),
            'puck': puck,
            'storage': dm.PuckStorage([puck]),
        })
        return data

    @dc.content
    def grids_cane(**kwargs):
        dc.check_user_access('pucks')
        _check_pucks_manager()

        dm = app.dm  # shortcut

        pucks_range, condStr = _pucks_range_condition(kwargs)

        pucks = dm.get_pucks(condition=condStr, orderBy='id')

        dewars = defaultdict(lambda: defaultdict(dict))

        dewar = int(kwargs.get('dewar', 0) or 0)
        cane = int(kwargs.get('cane', 0) or 0)

        storage = dm.PuckStorage(pucks)

        for puck in storage.pucks():
            puck['gridboxes'] = defaultdict(dict)

        cond = "type=='grids_storage'"
        for entry in dm.get_entries(condition=cond):
            table = entry.extra['data']['grids_storage_table']
            for row in table:
                try:
                    slot = int(row['box_position'])
                    puck = storage.get_puck(int(row['puck_id']))
                    slot_key = ','.join(row['grid_position'])
                    row['entry'] = entry
                    puck['gridboxes'][slot][slot_key] = row
                except:
                    pass

        return {
            'storage': storage,
            'pucks_range': pucks_range,
            'dewar': storage.get_dewar(dewar),
            'cane': storage.get_cane(dewar, cane)
        }

    @dc.content
    def grids_puck(**kwargs):
        data = grids_cane(**kwargs)
        data['puck'] = int(kwargs.get('puck', 0) or 0)
        return data

    @dc.content
    def grids_storage(**kwargs):
        return grids_cane(**kwargs)

    @dc.content
    def dashboard(**kwargs):
        from emhub.data.resource_dashboards import (resolve_dashboard, dashboard_resources,
                                                    dashboard_tabs, week_info, resource_ids,
                                                    status_today)
        dm = app.dm  # shortcut
        user = app.user  # shortcut
        dataDict = dc.get_resources(image=True)
        # Instruments of the selected dashboard (config:resources 'dashboards'),
        # in its order; all resources when no dashboards are configured
        all_resources = dataDict['resources']
        dashboard, dashboards = resolve_dashboard(dm, user, kwargs.get('dashboard_id'),
                                                  dm.get_resources())
        if dashboard:
            dataDict['resources'] = dashboard_resources(dashboard, all_resources)
            status_resources = dashboard_resources(dashboard, all_resources, key='status')
        elif status := (dm.get_config('resources') or {}).get('status'):
            status_resources = dashboard_resources(
                {'status': resource_ids(status, all_resources)}, all_resources, key='status')
        else:
            status_resources = dataDict['resources']
        resource_bookings = {}

        # Provide upcoming bookings sorted by proximity
        bookings = [('Today', []),
                    ('Next 7 days', []),
                    ('Next 30 days', [])]

        def week_start(d):
            return (d - dt.timedelta(days=d.weekday())).date()

        if 'date' in kwargs:
            now = datetime_from_isoformat(kwargs['date'])
        else:
            now = dm.now()
        this_week = week_start(now)
        d7 = dt.timedelta(days=7)
        next_week = week_start(now + d7)
        prev7 = now - dt.timedelta(days=8)
        next7 = now + d7
        next30 = now + dt.timedelta(days=30)

        def is_same_week(d):
            return this_week == week_start(d)

        def is_next_week(d):
            return this_week == week_start(d - d7)

        def add_booking(b):
            start = dm.dt_as_local(b.start)
            end = dm.dt_as_local(b.end)

            r = b.resource
            if r.id not in resource_bookings:
                resource_bookings[r.id] = {
                    'today': [],
                    'this_week': [],
                    'next_week': []
                }

            if is_same_week(start):
                k = 'this_week'
            elif is_next_week(start):
                k = 'next_week'
            else:
                k = None

            if k:
                resource_bookings[r.id][k].append(b)

                if start.date() <= now.date() <= end.date():  # also add in today
                    resource_bookings[r.id]["today"].append(b)
                    bookings[0][1].append(b)
                elif k == 'next_week':
                    bookings[1][1].append(b)
            else:
                bookings[2][1].append(b)

        local_tag = dm.get_config('bookings').get('local_tag', '')
        local_scopes = {}
        resource_create_session = {}

        for b in dm.get_bookings_range(prev7, next30):
            # if not user.is_manager and not user.same_pi(b.owner):
            #     continue
            r = b.resource
            if not local_tag or local_tag in r.tags:
                local_scopes[r.id] = r
                add_booking(b)
                if r.name not in resource_create_session:
                    resource_create_session[r.name] = dm.get_create_session_template(r.name)

        scopes = {r.id: r for r in dm.get_resources()}

        # Retrieve open requests for each scope from entries and bookings
        # (bookings and entries of all active projects loaded at once,
        # users kept loaded for p.user)
        users = dm.get_users()
        active_projects = dm.preload_projects_items(
            [p for p in dm.get_projects() if p.is_active])
        for p in active_projects:
            if p.is_active:
                last_bookings = {}
                # Find last bookings for each scope
                for b in sorted(p.bookings, key=lambda b: b.end, reverse=True):
                    if len(last_bookings) < len(local_scopes) and b.resource_id not in last_bookings:
                        last_bookings[b.resource.id] = b

                reqs = {}
                for e in reversed(p.entries):
                    # Requests found for each scope, no need to continue
                    if len(reqs) == len(local_scopes):
                        break
                    if b := dc.booking_from_entry(e, scopes):
                        rid = b.resource_id
                        if (rid not in reqs and
                                (rid not in last_bookings or
                                 b.start.date() > last_bookings[rid].end.date())):
                            b.id = e.id
                            add_booking(b)
                            reqs[rid] = b

        # Sort all entries
        for rbookings in resource_bookings.values():
            for k, bookingValues in rbookings.items():
                bookingValues.sort(key=lambda b: b.start)

        dataDict.update({'bookings': bookings,
                         'dashboard': dashboard,
                         'dashboard_id': dashboard['id'] if dashboard else None,
                         'dashboard_tabs': dashboard_tabs(dashboards, all_resources),
                         'week_info': week_info(this_week, week_start(dm.now())),
                         'status_resources': status_resources,
                         'resource_status': status_today(dm, [r['id'] for r in status_resources]),
                         'view_issue_report': (dm.check_user_access('issue_report') and
                                               dm.get_form_by(name='config:issues') is not None),
                         'resource_bookings': resource_bookings,
                         'resource_create_session': resource_create_session,
                         'local_resources': local_scopes,
                         'types_colors': BOOKING_TYPES_COLORS
                         })
        dataDict.update(dc.get_news(**kwargs))
        return dataDict

    @dc.content
    def news(**kwargs):
        if not app.user.is_manager:
            raise Exception("You are not authorized to access this page")

        return dc.get_news(**kwargs)

    # News types, when the 'entry_form:news' form does not list them
    NEWS_TYPES = ['info', 'warning', 'danger', 'success']

    @dc.content
    def news_dialog(**kwargs):
        """ Dialog to create or update a news (see showEntryDialog): the HTML
        text with a live preview, as the Dashboard shows it. Arguments:
        entry_id (to edit a news, or to copy it with copy_entry=1), or none
        for a new news. """
        if not app.user.is_manager:
            raise Exception("You are not authorized to edit news")

        dm = app.dm
        entry = None
        if entry_id := int(kwargs.get('entry_id') or 0):
            entry = dm.get_entry_by(id=entry_id)
            if entry is None or entry.type != 'news':
                raise Exception(f"Invalid news id: {entry_id}")
            project = entry.project
        else:
            project = dm.get_project_by(status='special:news')
            if project is None:
                raise Exception("There is no News project (status 'special:news').")

        is_copy = bool(int(kwargs.get('copy_entry') or 0)) and entry is not None
        data = dict((entry.extra or {}).get('data', {})) if entry else {}
        if is_copy:
            data['active'] = False

        types = NEWS_TYPES
        for p in dm.get_form_definition('news').get('params', []):
            if p.get('id') == 'type':
                types = p.get('enum', {}).get('choices') or types

        date = entry.date if entry and not is_copy else dm.now()
        return {
            'entry': entry,
            'copy': is_copy,
            'news_project_id': project.id,
            'title': ('Copy of ' if is_copy else '') + (entry.title if entry else ''),
            'text': entry.description if entry else '',
            'data': data,
            'news_type': data.get('type') or types[0],
            'news_types': types,
            'active': bool(data.get('active', False)),
            'date': dm.dt_as_local(date).strftime('%Y-%m-%d'),
            'created_by': shortname(entry.creation_user) if entry else '',
            'created': (dm.dt_as_local(entry.creation_date).strftime('%b %d, %Y')
                        if entry else ''),
            'updated': (dm.dt_as_local(entry.last_update_date).strftime('%b %d, %Y')
                        if entry else ''),
        }

    # News open in their own dialog (see entry_dialog)
    dc.entry_dialogs = getattr(dc, 'entry_dialogs', {})
    dc.entry_dialogs['news'] = 'news_dialog'

    @dc.content
    def inventories(**kwargs):
        dc.check_user_access('inventories')

        return dc.get_inventories(**kwargs)

    @dc.content
    def inventory(**kwargs):
        dc.check_user_access('inventories')

        return dc.get_inventory(**kwargs)

    @dc.content
    def inventory_item_view(**kwargs):
        dc.check_user_access('inventories')

        return dc.get_inventory_item_details(kwargs['item_id'])

    @dc.content
    def inventory_item_history(**kwargs):
        dc.check_user_access('inventories')

        return dc.get_inventory_item_history(kwargs['item_id'])

    @dc.content
    def inventory_items(**kwargs):
        dc.check_user_access('inventories')

        project_id = (kwargs.get('inventory') or kwargs.get('project_id')
                      or kwargs.get('entry_project_id'))
        if not project_id:
            return {'inventory_items': []}
        project = dc.get_inventory_project(project_id)
        return {
            'inventory_items': dc.get_inventory_items_with_operations(project)
        }

    @dc.content
    def inventory_stock_dialog(**kwargs):
        """ Dialog to log a stock change of an inventory item: an
        'inventory_add' or 'inventory_remove' entry. Arguments: entry_id (to
        edit an operation), or entry_project_id (the inventory), entry_type
        and item_id (the item preselected) for a new one. """
        dc.check_user_access('inventories')

        dm = dc.app.dm
        entry = None
        if entry_id := int(kwargs.get('entry_id') or 0):
            entry = dm.get_entry_by(id=entry_id)
            if entry is None or entry.type not in INVENTORY_OPS:
                raise Exception(f"Invalid inventory operation id: {entry_id}")
            project = dc.get_inventory_project(entry.project_id)
            op = entry.type
            data = entry.extra.get('data', {})
        else:
            project = dc.get_inventory_project(kwargs.get('entry_project_id')
                                               or kwargs.get('inventory'))
            op = kwargs.get('entry_type') or 'inventory_add'
            if op not in INVENTORY_OPS:
                raise Exception(f"Invalid inventory operation: {op}")
            data = {}

        items = dc.get_inventory_items_with_operations(project)
        item_id = dc._inventory_operation_item_id(data, items) if entry else None
        if item_id is None and kwargs.get('item_id'):
            item_id = int(kwargs['item_id'])
        if item_id is None and items:
            item_id = items[0]['id']

        # Quantity already counted for this operation, to preview the new
        # balance of its item when it is edited
        own = None
        if entry:
            sign = INVENTORY_OPS[op]
            own = {'item': item_id,
                   'quantity': sign * int(data.get('quantity') or 0)}

        date = entry.date if entry else dm.now()
        return {
            'entry': entry,
            'op': op,
            'inventory': project,
            'items': [{'id': i['id'],
                       'title': i['title'],
                       'info': [v for v in i['info'] if v not in (None, '')],
                       'quantity': i['quantity'],
                       'low': i['data'].get('low', ''),
                       'medium': i['data'].get('medium', ''),
                       'availability': i['availability'],
                       'icon_url': i['icon_url']} for i in items],
            'item_id': item_id,
            'data': data,
            'own': own,
            'date_iso': (date if date.tzinfo else date.replace(tzinfo=dt.timezone.utc)
                         ).astimezone(dt.timezone.utc).isoformat().replace('+00:00', 'Z'),
            'currency': dm.get_config('resources').get('currency', ''),
        }

    # Stock changes open in their own dialog (see entry_dialog)
    dc.entry_dialogs = getattr(dc, 'entry_dialogs', {})
    for op in INVENTORY_OPS:
        dc.entry_dialogs[op] = 'inventory_stock_dialog'

    @dc.content
    def inventory_form(**kwargs):
        dc.check_user_access('inventories')

        dm = dc.app.dm
        user = dc.app.user
        inventory_id = int(kwargs.get('inventory_id', 0))

        if inventory_id:
            inventory = dc.get_inventory_project(inventory_id)
        else:
            now = dm.now()
            inventory = dm.Project(
                status=dc.INVENTORY_STATUS,
                date=now,
                last_update_date=now,
                last_update_user_id=user.id,
                title='',
                description='',
                extra={},
            )
            inventory.creation_user = inventory.user = user

        return {'inventory': inventory,
                'info_columns': dc.get_inventory_info_columns(inventory),
                'extra_columns': dc.get_inventory_extra_columns(inventory),
                'groups': dc.get_inventory_groups(),
                'inventory_group': dc.get_inventory_project_group(inventory)}

    @dc.content
    def validate_inventory_add(entry):
        dc.check_user_access('inventories')

        data = entry.extra.get('data', {})
        item_id = data.get('item')
        if item_id in (None, ''):
            raise Exception("Item is required")

        try:
            int(item_id)
        except (TypeError, ValueError):
            raise Exception("Item must be a valid inventory item")

        quantity = data.get('quantity')
        if quantity in (None, ''):
            raise Exception("Quantity is required")
        try:
            qty = int(quantity)
        except (TypeError, ValueError):
            raise Exception("Quantity must be an integer")
        if qty <= 0:
            raise Exception("Quantity must be greater than zero")

    @dc.content
    def validate_inventory_remove(entry):
        return validate_inventory_add(entry)
            

    @dc.content
    def validate_inventory_item(entry):
        dc.check_user_access('inventories')

        if not entry.title or not entry.title.strip():
            raise Exception("Title can not be empty")

        data = entry.extra.get('data', {})

        def _validate_int_field(key, label, *, required=False, positive=False):
            value = data.get(key)
            if value is None or value == '':
                if required:
                    raise Exception(f"{label} is required")
                return
            try:
                n = int(value)
            except (TypeError, ValueError):
                raise Exception(f"{label} must be an integer")
            if positive and n <= 0:
                raise Exception(f"{label} must be greater than zero")

        _validate_int_field('quantity', 'Quantity', required=True)
        _validate_int_field('low', 'Low', positive=True)
        _validate_int_field('medium', 'Medium', positive=True)

        low_raw = data.get('low')
        medium_raw = data.get('medium')
        if (low_raw not in (None, '') and medium_raw not in (None, '')):
            try:
                if int(low_raw) >= int(medium_raw):
                    raise Exception("Low value must be less than Medium value")
            except (TypeError, ValueError):
                pass
