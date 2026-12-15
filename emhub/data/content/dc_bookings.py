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

import os
import json

from emtools.utils import Timer
from emhub.utils import datetime_from_isoformat


EXPERIMENT_DISPLAYS = ('embedded', 'modal')


def experiment_forms_config(bconfig):
    """ Experiment form of each resource (by name) from config:bookings.

    'experiment_forms' values are either the form name, shown with the
    global 'display.show_experiment' mode ('embedded' or 'modal'), or a dict
    {"form": <name>, "display": "embedded" | "modal"} to set the mode of
    that resource. Resources with no form or with an unknown mode are left out.

    Returns:
         {resource_name: {'form': <form name>, 'display': <mode>}}
    """
    default = (bconfig.get('display') or {}).get('show_experiment', None)
    result = {}
    for name, value in (bconfig.get('experiment_forms') or {}).items():
        if isinstance(value, dict):
            form = value.get('form', None)
            display = value.get('display', default)
        else:
            form, display = value, default
        if form and display in EXPERIMENT_DISPLAYS:
            result[name.strip()] = {'form': form, 'display': display}
    return result


def register_content(dc):

    @dc.content
    def resources_list(**kwargs):
        """ Resources grouped by category (cards or list view). """
        from emhub.data.resource_categories import (get_categories,
                                                    group_by_category)
        from .dc_issues import resource_type
        kwargs['all'] = True  # show all resources despite status
        kwargs['image'] = True  # load resource image
        data = dc.get_resources(**kwargs)
        resources = data['resources']
        issues = dc.app.dm.get_config('issues', default={}) or {}
        type_labels = issues.get('instrument_types') or {}
        for r in resources:
            r['type_label'] = type_labels.get(resource_type(issues, r), '')
        categories = get_categories(dc.app.dm, resources)
        data.update({
            'groups': group_by_category(categories, resources),
            'categories': categories,
            'dashboards': [],
            'roles': [],
            'currency': dc.app.dm.get_config('resources').get('currency', '$'),
        })
        if dc.app.user.is_manager:  # For the Dashboards dialog
            from emhub.data.resource_dashboards import get_dashboards
            dashboards = get_dashboards(dc.app.dm, resources)
            roles = {r for u in dc.app.dm.get_users() for r in u.roles}
            roles.update(r for d in dashboards for r in d['roles'])
            data.update(dashboards=dashboards, roles=sorted(roles))
        return data

    @dc.content
    def resource_form(**kwargs):
        copy_resource = json.loads(kwargs.pop('copy_resource', 'false'))

        r = dc.app.dm.get_resource_by(id=kwargs['resource_id'])

        if r is None:
            r = dc.app.dm.Resource(
                name='',
                status='inactive',
                tags='',
                image='',
                color='rgba(256, 256, 256, 1.0)',
                extra={})

        if copy_resource:
            r.id = None
            r.name = 'COPY ' + r.name

        params = []

        def _add(attr, label, **kwargs):
            p = {'id': attr,
                 'label': label,
                 'value': getattr(r, attr)
                 }
            p.update(kwargs)
            params.append(p)

        _add('name', 'Name')
        _add('status', 'Status',
             enum={'display': 'combo',
                   'choices': ['active', 'inactive']})
        _add('tags', 'Tags')
        _add('image', 'Icon image', type='file_image')
        _add('color', 'Color')
        _add('latest_cancellation', 'Latest cancellation (h)')
        _add('min_booking', 'Minimum booking time (h)')
        _add('max_booking', 'Maximum booking time (h)')
        _add('daily_cost', 'Daily cost')
        _add('requires_slot', 'Requires Slot', type='bool')
        _add('requires_application', 'Requires Application', type='bool')

        # Thumbnail of the current image (not for new resources or copies)
        image_url = None
        if r.id and r.image:
            found = dc.get_resources(resource_id=r.id, image=True,
                                     all=True)['resources']
            image_url = found[0]['image'] if found else None

        return {
            'resource': r, 'params': params, 'image_url': image_url,
            'currency': dc.app.dm.get_config('resources').get('currency', '$')
        }

    @dc.content
    def booking_calendar(**kwargs):
        dm = dc.app.dm  # shortcut
        data = dc.get_resources()
        selected = [int(v) for v in kwargs['r'].split(',')] if 'r' in kwargs else []
        if not selected and kwargs.get('resource_id'):  # e.g. from the dashboard
            selected = [int(kwargs['resource_id'])]
        data['selected_resources'] = selected
        data['applications'] = [{'id': a.id, 'code': a.code, 'alias': a.alias}
                                for a in dm.get_applications() if a.is_active]
        data['slots'] = bool(int(kwargs.get('slots', 1)))  # 0 to disable

        # Instrument groups of the filter select, from the resource tags
        def _group(r):
            tags = (r['tags'] or '').split()
            if 'microscope' in tags:
                return 'TEM'
            return 'FIB-SEM' if 'fibsem' in tags else 'Prep'

        for r in data['resources']:
            r['group'] = _group(r)
        return data

    @dc.content
    def booking_form(**kwargs):
        dm = dc.app.dm  # shortcut
        user = dc.app.user
        select_resource = int(kwargs.pop('select_resource', 1))
        read_only = bool(int(kwargs.pop('read_only', 0)))
        entry_resources = []
        # New booking from the calendar filtered by instruments: only those
        # instruments are offered (the first one is selected via resource_id)
        resource_ids = [int(v) for v in str(kwargs.pop('resource_ids', '') or '').split(',')
                        if v.strip()]

        if 'start' in kwargs and 'end' in kwargs:
            dates = {
                'start': datetime_from_isoformat(kwargs.get('start', None)),
                'end': datetime_from_isoformat(kwargs.get('end', None))
            }
        else:
            dates = None

        if 'booking_id' in kwargs:
            booking_id = kwargs['booking_id']
            booking = dm.get_booking_by(id=booking_id)
            pi = user.get_pi()
            pid = 0 if pi is None else pi.id
            if user.is_manager:
                read_only = False
            elif not read_only:
                if booking.type != 'booking':
                    read_only = True
                else:
                    read_only = not (user.id == booking.owner.id or user.id == pid)

            if dates:
                booking.start = dates['start']
                booking.end = dates['end']
            if booking is None:
                raise Exception("Booking with id %s not found." % booking_id)
        elif 'entry_id' in kwargs:
            entry = dm.get_entry_by(id=kwargs['entry_id'])
            # Any resource can be requested (e.g. FIB-SEMs are not tagged
            # as 'microscope'), see 'request_resources' of the request form
            scopes = {r.id: r for r in dm.get_resources()}
            booking = dc.booking_from_entry(entry, scopes)
            
        else:  # New Booking
            args = dict(kwargs)
            args.pop('content_id')
            args.update(dates)
            if 'extra' in kwargs:
                args['extra'] = json.loads(kwargs['extra'])
            booking = dm.create_basic_booking(args)

        bconfig = dm.get_config('bookings')
        applications = [a for a in dm.get_visible_applications() if a.is_active]

        # Experiment display mode by resource id: 'embedded', 'modal' or
        # missing (no experiment form for that resource)
        exp_forms = experiment_forms_config(bconfig)
        experiment_modes = {r.id: exp_forms[r.name.strip()]['display']
                            for r in dm.get_resources()
                            if (r.name or '').strip() in exp_forms}

        data = {'booking': booking,
                'applications': applications,
                'experiment_modes': experiment_modes,
                'read_only': read_only,
                'select_resource': select_resource
                }
        if resource_ids and 'booking_id' not in kwargs and 'entry_id' not in kwargs:
            data['resources'] = [r for r in dc.get_resources(image=True)['resources']
                                 if r['id'] in resource_ids]

        data.update(dc.get_user_projects(user, status='active'))
        return data

    @dc.content
    def experiment_form(**kwargs):
        dm = dc.app.dm
        if kwargs['booking_id']:
            booking_id = int(kwargs['booking_id'])
            booking = dm.get_booking_by(id=booking_id)
        else:
            booking = None

        resource = dm.get_resource_by(id=int(kwargs['resource_id']))

        if 'form_values' not in kwargs and booking:
            kwargs['form_values'] = json.dumps(booking.experiment)

        exp_forms = experiment_forms_config(dm.get_config('bookings'))
        formName = exp_forms.get((resource.name or '').strip(), {}).get('form', None)

        if not formName:
            raise Exception("There is no Experiment form defined for this Instrument.")
        form = dm.get_form_by(name=formName)
        data = dc.dynamic_form(form, **kwargs)
        data['mode'] = kwargs.get('mode', 'modal')
        return data


