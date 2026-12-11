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
import datetime as dt
from collections import defaultdict
from random import shuffle
import json

from emtools.utils import Pretty, Color
from emhub.utils import (shortname, get_quarter, pretty_quarter, pretty_date,
                         datetime_from_isoformat)

# Resource tags of the instruments in the Sessions Overview report
SESSION_RESOURCE_TAGS = ['microscope', 'fibsem']
# Dashboard option of the reports with all the instruments
ALL_DASHBOARD_ID = 'all'


def register_content(dc):
    import flask

    @dc.content
    def reports_time_distribution(**kwargs):

        def _booking_to_json(b, **kwargs):
            bj = dc.booking_to_event(b, **kwargs)
            bj.update({
                'total_cost': dc.app.booking_cost(b),
                'days': b.days,
                'type': b.type
            })
            return bj

        bookings, range_dict = dc.get_booking_in_range(kwargs, bookingFunc=_booking_to_json)

        from emhub.reports import get_booking_counters
        counters, cem_counters = get_booking_counters(bookings)

        details_key = kwargs.get('details', None) or 'Reminder'

        def _group(bookings):
            pi_bookings = {}
            for b in bookings:
                pi_id = b['pi_id']
                if pi_id not in pi_bookings:
                    pi_bookings[pi_id] = [[pi_id, b['pi_name'], 0, 0]]

                pi_list = pi_bookings[pi_id]
                pi_list.append(b)
                pi_list[0][2] += b['days']
                pi_list[0][3] += b['total_cost']

            return list(pi_bookings.values())

        app_dict = {a.code: a.alias for a in dc.app.dm.get_applications()}
        if details_key.startswith('CEM') and len(details_key) > 3:
            alias = app_dict.get(details_key, None)
            details_title = details_key + (' (%s)' % alias if alias else '')
            details_bookings = cem_counters[details_key].bookings
        else:
            details_title = {
                'Reminder': "Reminder: Uncategorized Bookings (Review and Update)",
                'DBB': "DBB Bookings",
                'Downtime': "Downtime",
                'Maintenance': "Maintenance",
                'Development': "Development"
            }[details_key]
            details_bookings = counters[details_key].bookings

        d = {
            'overall': counters,
            'cem': cem_counters,
            'app_dict': app_dict,
            'details_bookings': details_bookings,
            'details_title': details_title,
            'details_key': details_key,
            'details_groups': [],
        }

        d.update(range_dict)

        if details_key.startswith('CEM') or details_key.startswith('DBB'):
            d['details_groups'] = _group(details_bookings)

        return d

    @dc.content
    def reports_invoices(**kwargs):
        bookings, range_dict = dc.get_booking_in_range(kwargs, asJson=False)

        if hasattr(dc.app, 'sll_pm'):  # Portal Manager
            portal_users = {
                pu['email']: pu for pu in dc.app.sll_pm.fetchAccountsJson()
                if pu['pi']
            }
        else:
            portal_users = {}

        def create_pi_info_dict(a):
            return {pi.id: {
                'pi_name': pi.name,
                'pi_email': pi.email,
                'bookings': [],
                'sum_cost': 0,
                'sum_days': 0,
            } for pi in a.pi_list
            }

        def update_pi_info(pi_info, b):
            pi_info['bookings'].append(b)
            pi_info['sum_cost'] += dc.app.booking_cost(b)
            pi_info['sum_days'] += b.days

        # Create a dictionary where pi/bookings are grouped by Application
        # and another one grouped by pi
        apps_dict = {}
        pi_dict = {}

        for a in dc.app.dm.get_applications():
            apps_dict[a.code] = create_pi_info_dict(a)
            pi_dict.update(create_pi_info_dict(a))

        for b in bookings:
            if b.application is None:
                continue

            app_id = b.application.code

            if app_id not in apps_dict:
                continue

            pi = b.owner.get_pi()

            if pi is None:
                continue

            # Only take into account booking type (i.e no slot, downtime, etc)
            if not b.is_booking:
                continue

            try:
                update_pi_info(apps_dict[app_id][pi.id], b)
                update_pi_info(pi_dict[pi.id], b)
            except KeyError:
                pass  # PI not in the application (or the PI list)

        result = {
            'apps_dict': apps_dict,
            'pi_dict': pi_dict,
            'portal_users': portal_users,
            'group': int(kwargs.get('group', 1))
        }
        result.update(range_dict)

        return result

    @dc.content
    def reports_invoices_lab(**kwargs):
        period = dc.get_period(kwargs)
        pi_user = dc.get_pi_user(kwargs)
        app = pi_user.get_applications()[-1]

        data = dc.get_reports_invoices(**kwargs)
        data['apps_dict'] = {app.code: data['apps_dict'][app.code]}
        data['app'] = app
        data.update(transactions_list(period=period.id))
        data['period'] = period
        alias = app.alias
        data['details_title'] = app.code + (' (%s)' % alias if alias else '')

        return data

    @dc.content
    def invoices_per_pi(**kwargs):
        pi_id = kwargs.get('pi_id', None)

        data = {'pi_id': pi_id,
                'pi_list': [u for u in dc.app.dm.get_users() if u.is_pi],
                }

        if pi_id is None:
            return data

        pi_user = dc.get_pi_user(kwargs)
        dm = dc.app.dm  # shortcut

        def _filter(b):
            pi = b.owner.get_pi()
            return (b.resource.daily_cost > 0 and
                    b.start <= dm.now() and
                    b.is_booking and pi and pi.id == pi_user.id)

        entries = []

        for b in dm.get_bookings():
            if _filter(b):
                entries.append({'id': b.id,
                                'title': dc.booking_to_event(b)['title'],
                                'date': b.start,
                                'amount': dc.app.booking_cost(b),
                                'type': 'booking'
                                })

        for t in dm.get_transactions():
            if t.user.id == pi_user.id:
                entries.append({'id': t.id,
                                'title': t.comment,
                                'date': t.date,
                                'amount': t.amount,
                                'type': 'transaction'
                                })

        invoice_periods = dc.get_invoice_periods_list()['invoice_periods']
        for ip in invoice_periods:
            if ip['order'] > 0:
                entries.append({'id': ip['id'],
                                'title': ip['period'],
                                'date': ip['end'],
                                'amount': 0,
                                'type': 'summary'
                                })

        entries.sort(key=lambda e: e['date'])

        total = 0
        for e in entries:
            if e['type'] == 'summary':
                e['amount'] = total
                if total > 0:
                    total = 0
            else:
                total += e['amount']

        data.update({
            'pi': pi_user,
            'entries': entries,
            'total': total,
            'table_file_prefix': 'all_invoices_PI_' + pi_user.name.replace(' ', '_')
        })

        return data

    @dc.content
    def invoices_lab_list(**kwargs):

        def _booking(b, **kwargs):
            bjson = dc.booking_to_event(b, **kwargs)
            bjson['total_cost'] = dc.app.booking_cost(b)
            return bjson

        period = dc.get_period(kwargs)
        bookings, range_dict = dc.get_booking_in_range(kwargs, bookingFunc=_booking)

        pi_user = dc.get_pi_user(kwargs)

        apps_dict = {a.id: [] for a in pi_user.get_applications()}
        all_bookings = []
        for b in bookings:
            if b.get('pi_id', None) != pi_user.id:  # or b.get('type', '') != 'booking':
                continue

            app_id = b.get('app_id', None)

            if app_id not in apps_dict:
                continue

            apps_dict[app_id].append(b)
            all_bookings.append(b)

        result = {
            'pi': pi_user,
            'apps_dict': apps_dict,
            'all_bookings': all_bookings,
            'total': sum(b['total_cost'] for b in all_bookings)
        }

        result.update(range_dict)
        result.update(transactions_list(period=period.id, pi=pi_user.id))

        return result

    @dc.content
    def reports_bookings_extracosts(**kwargs):
        all_bookings, range_dict = dc.get_booking_in_range(kwargs)

        u = dc.app.user
        if not u.is_manager:
            raise Exception("Only manager users can access this page")

        bookings = []

        for b in all_bookings:
            if len(b['costs']):
                bookings.append(b)

        q1 = get_quarter()
        q0 = get_quarter(q1[0] - dt.timedelta(days=1))

        transactions_list(**kwargs)

        result = {
            'bookings': bookings,
            'q0': q0,
            'q1': q1
        }

        result.update(range_dict)

        return result

    def booking_costs_table(**kwargs):
        resources = dc.app.dm.get_resources()

        return {'data': [(r.name, r.status, r.tags) for r in resources]}

    def _report_group():
        """ Return a function giving the group of a PI in the reports: its
        center ('centers' of config:sessions, keyed by the PI email, several
        PIs can be in the same center) or the PI lab otherwise. The group is
        a dict with 'key', 'label' and 'center' (True for centers), or None
        if there is no PI. """
        centers = dc.app.dm.get_config('sessions').get('centers') or {}
        centers = {k.lower(): v for k, v in centers.items()}

        def _group(pi):
            if pi is None:
                return None
            if center := centers.get((pi.email or '').lower()):
                return {'key': f'center:{center}', 'label': center,
                        'center': True}
            return {'key': str(pi.id), 'label': pi.name, 'center': False}

        return _group

    @dc.content
    def report_microscopes_usage(**kwargs):
        metric = kwargs.get('metric', 'all')

        metric_all = {
            'data': {'_value': lambda b: b.total_size},
            'days': {'_value': lambda b: b.units(hours=12)},
            'images': {'_value': lambda b: b.total_images},
            'count': {'_value': lambda b: 1}
            #'hours': {'_value': lambda b: b.hours}
        }

        use_all = metric == 'all'
        use_data = metric == 'data'
        use_days = metric == 'days'

        dc.check_user_access('usage_report')

        dm = dc.app.dm  # shortcut
        report_group = _report_group()
        groups = dm.get_config('sessions').get('groups', {})

        colors = [
            '#3cb44b', '#4363d8', '#f58231', '#911eb4', '#46f0f0', '#ffe119',
            '#008080', '#f032e6', '#bcf60c', '#fabebe',  '#e6beff', '#9a6324',
            '#fffac8', '#800000', '#aaffc3', '#808000', '#ffd8b1', '#000075',
            '#808080', '#000000', '#e6194b'
        ]

        pi_colors = {}
        groups_colors = dm.get_config('reports').get('groups_colors', None)

        types_colors = {
            'downtime': '#B22222',
            'cryo-cycle': '#ffd580',
            'maintenance': '#FF7F50',
            'repair': '#FF4B33',
            'training': '#702963',
            'special': '#20B2AA'
        }

        def _pi_color(pi_email):
            if groups_colors:
                return groups_colors.get(groups.get(pi_email, ''), '#E8F0F2')
            else:
                if pi_email not in pi_colors:  # e.g. center PIs
                    pi_colors[pi_email] = colors[len(pi_colors) % len(colors)]
                return pi_colors[pi_email]

        def _filter(b):
            return not b.is_slot

        app_id = kwargs.get('application', 'all')

        applications = [a for a in dm.get_visible_applications() if a.is_active]
        app = applications[0]
        selected_apps = [app]

        pi_list = []
        pi_apps = {}
        for app in selected_apps:
            for pi in app.pi_list:
                pi_list.append(pi.id)
                pi_apps[pi.id] = app
                if pi.email not in pi_colors:
                    i = len(pi_colors) % len(colors)
                    pi_colors[pi.email] = colors[i]

        bookings, range_dict = dc.get_booking_in_range(kwargs,
                                                       asJson=False,
                                                       filter=_filter)
        # Load the sessions of all bookings at once, used by the
        # 'data' and 'images' metrics (b.total_size / b.total_images)
        dm.preload_bookings_sessions(bookings)
        entries_usage = {}
        entries_down = {}
        total_down = 0
        total_days = 0
        key = kwargs.get('key', '')
        selected_entry = None
        resources_data_usage = defaultdict(lambda: list())

        resources_dict, resources, selected_resources = _report_resources(kwargs)

        def _entry(key, label, app='', email='', total_days=0, color=''):
            return {
                'key': key,
                'app': app,
                'label': label,
                'email': email,
                'bookings': [],
                'values': {k: 0 for k in metric_all},
                'days': defaultdict(lambda: 0),
                'data': defaultdict(lambda: {'size': 0, 'files': 0}),
                'total_days': total_days,
                'total_data': {'size': 0, 'files': 0},
                'users': set(),
                'color': color,
                'projects': []
            }

        def _values(b):
            return {k: v['_value'](b) for k, v in metric_all.items()}

        def _add_values(e, values):
            for k, v in values.items():
                e['values'][k] += v
            e['total_days'] += values['days']

        total_entry = _entry('Total', 'Total', )

        calendar_days = defaultdict(lambda: defaultdict(lambda: 0))
        calendar_dates = {}
        from datetime import timedelta

        dm = dc.app.dm

        def _register(b, category):
            """ Register all day type of bookings. """
            start = dm.dt_as_local(b.start)
            end = dm.dt_as_local(b.end)
            d = start.date()
            while d <= end.date():
                dkey = Pretty.date(d)
                calendar_days[dkey][category] += b.hours
                calendar_dates[dkey] = d
                d += timedelta(days=1)

        for b in bookings:
            rid = b.resource.id
            if rid not in selected_resources:
                continue

            b_values = _values(b)
            entry_app = ''
            entry_project = None

            if b.type in types_colors:
                entry_key = b.type
                entry_label = entry_key.capitalize()
                entry_email = ''
                entries = entries_down
                total_down += b_values['days']
                entry_color = types_colors[entry_key]
                _register(b, b.type)
            else:
                # project_id=0 means no project, avoid a query for it
                if b.project_id and b.project:
                    pi = b.project.user.get_pi()
                    entry_project = b.project.id
                else:
                    pi = b.owner.get_pi()
                # PIs of the same center are grouped in a single entry,
                # centers are shown even if their PIs are not in the
                # application
                group = report_group(pi)
                if not pi or (pi.id not in pi_list and not group['center']):
                    # Still count toward calendar utilization (pie); only PI
                    # attribution for bar charts is skipped below.
                    _register(b, "used")
                    continue
                entry_key = group['key']
                entry_app = pi_apps[pi.id].code if pi.id in pi_apps else ''
                entry_label = group['label']
                entry_email = pi.email
                entry_color = _pi_color(entry_email)
                entries = entries_usage
                _add_values(total_entry, b_values)
                _register(b, "used")
                ts = dt.datetime.timestamp(b.end)
                resources_data_usage[rid].append((ts * 1000, b_values['data']))

            if entry_key not in entries:
                entries[entry_key] = _entry(entry_key, entry_label,
                                            entry_app, entry_email,
                                            color=entry_color)

            entry = entries[entry_key]
            entry['bookings'].append(b)
            _add_values(entry, b_values)
            entry['users'].add(b.owner.email)

            if entry_project:
                if entry_project not in entry['projects']:
                    entry['projects'].append(entry_project)
                if entry_project not in total_entry['projects']:
                    total_entry['projects'].append(entry_project)

            total_days += b_values['days']
            if key == entry_key:
                selected_entry = entry

        def _percent(value):
            return 100 / value if value > 0 else 0

        percent = _percent(total_days)
        total_usage = total_entry['total_days']
        total_sessions = total_entry['values']['count']
        percent_usage = _percent(total_sessions)

        def _name(e):
            return shortname(e['label'])  # PI or center name

        def _sorted_entries(values):
            for v in sorted(values, key=lambda x: x['total_days'], reverse=True):
                yield v

        def _days_value(v):
            return v / 2 if use_days else v

        entries_sorted = list(_sorted_entries(entries_usage.values()))

        # Compute used and unused days per microscope based on
        # total days minus usage (including maintenance, downtime, or special).
        # Use facility-local calendar bounds (same as get_bookings_range /
        # _get_range); _register uses local dates from dm.dt_as_local.
        range_start = datetime_from_isoformat(
            range_dict['start'].replace('/', '-'))
        range_end = datetime_from_isoformat(
            range_dict['end'].replace('/', '-'))
        start = dm.date(range_start.date())
        end = dm.date(range_end.date())

        period_days = (end.date() - start.date()).days + 1
        period_units = period_days * 2

        calendar_max = defaultdict(lambda: 0)

        for k in sorted(calendar_days):
            data = calendar_days[k]
            max_k = None
            max_v = 0
            for k2, v2 in data.items():
                if v2 > max_v:
                    max_v = v2
                    max_k = k2
            if max_k:
                d = calendar_dates[k]
                # Only update stats when the date is in range
                if not (d < start.date() or d > end.date()):
                    calendar_max[max_k] += 1

        for k, v in entries_down.items():
            v['total_days'] = calendar_max.get(k, 0) * 2
        total_usage = calendar_max.get('used', 0) * 2

        other_total = sum(e['total_days'] for e in entries_down.values())
        unused_total = period_units - total_usage - other_total

        used_entry = _entry(key='used', label='Used', total_days=total_usage,
                            color='#3CB371')
        unused_entry = _entry(key='unused', label='Unused', total_days=unused_total,
                              color='#D3D3D3')
        entries_down.update({'used': used_entry, 'unused': unused_entry})
        percent_pie = _percent(period_units)
        pie_data = [{'name': e['label'], 'y': e['total_days'] * percent_pie,
                     'color': e['color'],
                     'days': _days_value(e['total_days'])}
                    for e in entries_down.values()]

        drilldown_data = []
        bar_data = [{
            'name': _name(e),
            'color': e['color'],
            'days': e['values']['count'],
            'data': e['values']['data'],
            'y': e['values']['count'] * percent_usage,
            'drilldown': e['label']
        } for e in entries_sorted]

        for e in entries_sorted:
            percent = _percent(e['total_days'])
            usage = {}
            for b in e['bookings']:
                name = b.owner.name
                if name not in usage:
                    usage[name] = 0
                usage[name] += _values(b)['days']

            drilldown_data.append({
                'name': _name(e),
                'id': e['label'],
                'data': [(k, v * percent) for k, v in usage.items()]
            })

        # Add a total entry
        entries_sorted.insert(0, total_entry)
        periodStr = start.strftime('%b %y')
        if period_days > 31:
            periodStr += ' - ' + end.strftime('%b %y')

        overall_values = defaultdict(lambda: 0)
        overall_values.update({k: v['total_days'] / 2
                               for k, v in entries_down.items()})

        data = {
            'entries': entries_sorted,
            'entries_down': overall_values,
            # 'entries_overall': entries_overall,
            'total_days': total_days,
            'total_usage': total_usage,
            'resources_dict': resources_dict,
            #'resource': resource,
            'selected_resources': selected_resources,
            'selected_entry': selected_entry,
            'applications': applications,
            'selected_apps': selected_apps,
            'n_apps': len(selected_apps),
            'app_id': app_id,
            'pie_data': pie_data,
            'bar_data': bar_data,
            'drilldown_data': drilldown_data,
            'resources': resources,
            'metric': metric,
            'use_data': use_data,
            'use_days': use_days,
            'use_all': use_all,
            'start_date': start,
            'end_date': end,
            'period_days': period_days,
            'period': periodStr,
            'total_sessions': total_sessions,
            'types_colors': types_colors
        }
        data.update(range_dict)
        # Dashboard selector of the Microscopes Usage page
        dashboards, dashboard = _report_dashboards(kwargs.get('dashboard_id'),
                                                   resources_dict)
        data.update({'dashboards': dashboards, 'dashboard': dashboard,
                     # Page view: 'pie' (a card per instrument) or 'matrix'
                     'view': ('matrix' if kwargs.get('view') == 'matrix'
                              else 'pie')})
        return data

    def _report_resources(kwargs):
        """ Instruments of the reports: (resources_dict with all the
        resources, the ones of the reports (config:reports 'resources',
        else the instruments of the dashboards, in order; only the ones
        with any of kwargs['resource_tags']), the selected ids). """
        dm = dc.app.dm
        all_resources = dc.get_resources()['resources']
        # All resources, an instrument of a dashboard may not be in the list
        resources_dict = {r['id']: r for r in all_resources}
        report_resources = (dm.get_config('reports') or {}).get('resources')
        if report_resources is not None:
            resources = [r for r in all_resources
                         if r['name'] in report_resources]
        else:
            # The instruments of the dashboards (config:resources), in order
            from emhub.data.resource_dashboards import get_dashboards
            ids = []
            for d in get_dashboards(dm):
                ids.extend(i for i in d['instruments']
                           if i in resources_dict and i not in ids)
            resources = ([resources_dict[i] for i in ids] if ids
                         else all_resources)
        # Only resources with any of these tags (e.g. microscopes for the
        # Sessions Overview), also when selecting all of them by default
        if resource_tags := kwargs.get('resource_tags'):
            resources = [r for r in resources
                         if set(r['tags'].split()) & set(resource_tags)]

        if 'r' in kwargs:
            selected_resources = [int(v) for v in kwargs['r'].split(',')]
        elif 'selected_resources' in kwargs:
            selected_resources = [int(v) for v in json.loads(kwargs['selected_resources'])]
        else:
            selected_resources = [r['id'] for r in resources]
        return resources_dict, resources, selected_resources

    def _report_dashboards(dashboard_id, resources_dict):
        """ Dashboards (config:resources) the user can see, each with its
        instruments as resource dicts, and the selected one (dashboard_id,
        or the first). ([], None) when no dashboards are configured. """
        from emhub.data.resource_dashboards import resolve_dashboard

        dm = dc.app.dm
        if dashboard_id == ALL_DASHBOARD_ID:
            result, _ = _report_dashboards(None, resources_dict)
            return result, result[-1] if result else None
        try:
            dashboard, visible = resolve_dashboard(dm, dc.app.user,
                                                   dashboard_id or None,
                                                   dm.get_resources())
        except Exception:
            # No access to that dashboard (or to any): the first visible one
            dashboard, visible = None, []
            if dashboard_id:
                return _report_dashboards(None, resources_dict)
        result = [{'id': d['id'], 'name': d.get('name') or d['id'],
                   'instruments': [i for i in d['instruments']
                                   if i in resources_dict]}
                  for d in visible]
        result = [d for d in result if d['instruments']]
        if result:  # 'All' after the dashboards: every instrument, the
            # ones of the dashboards first, in their order
            shown = [i for d in result for i in d['instruments']]
            all_ids = list(dict.fromkeys(shown + list(resources_dict)))
            result.append({'id': ALL_DASHBOARD_ID, 'name': 'All',
                           'instruments': all_ids})
        selected = next((d for d in result
                         if dashboard and d['id'] == dashboard['id']),
                        result[0] if result else None)
        return result, selected

    def _session_items(bookings, resource_name):
        """ Sessions of the bookings, as items of the sessions dialog
        (sessions_dialog_macros.rows, after group_sessions_by_month). """
        from .report_sessions import session_people

        dm = dc.app.dm
        items = []
        for b in bookings:
            owner, staff = session_people(b)
            for s in b.session:
                items.append({
                    'session': s,
                    'owner': owner,
                    'staff': staff,
                    'date': dm.dt_as_local(s.start),
                    'can_view': dm.can_view_session(s),
                    'resource': resource_name,
                    'images': s.total_movies,
                    'size': s.total_size
                })
        return items

    @dc.content
    def report_microscopes_usage_matrix(**kwargs):
        """ Matrix view of the Microscopes Usage report: bookings, days,
        data and images of each PI (rows) on each selected instrument
        (columns), with the days used, in service and unused of each
        instrument, and the sessions of each cell for the dialog. """
        from .project_activity import group_sessions_by_month

        if 'selected_resources' in kwargs:
            rids = [int(v) for v in json.loads(kwargs['selected_resources'])]
        else:
            rids = report_microscopes_usage(**kwargs)['selected_resources']
        metrics = ['count', 'days', 'data', 'images']

        def _values():
            return {m: 0 for m in metrics}

        columns, rows = [], {}
        data = None
        for rid in rids:
            args = dict(kwargs, selected_resources=json.dumps([rid]))
            data = report_microscopes_usage(**args)
            resource = data['resources_dict'].get(rid)
            if resource is None:
                continue
            ed = data['entries_down']
            service = sum(ed[k] for k in data['types_colors'])
            col = {'resource': resource, 'used': ed['used'],
                   'service': service, 'unused': ed['unused'],
                   'period_days': data['period_days'], 'values': _values()}
            columns.append(col)
            for e in data['entries'][1:]:
                row = rows.setdefault(e['key'], {
                    'key': e['key'], 'label': e['label'], 'color': e['color'],
                    'cells': {}, 'values': _values(), 'items': []})
                items = _session_items(e['bookings'], resource['name'])
                v = e['values']
                cell = {'count': v['count'], 'days': v['days'] / 2,
                        'data': v['data'], 'images': v['images'],
                        'groups': group_sessions_by_month(items),
                        'n_sessions': len(items)}
                row['cells'][rid] = cell
                row['items'].extend(items)
                for m in metrics:
                    row['values'][m] += cell[m]
                    col['values'][m] += cell[m]

        rows = sorted(rows.values(),
                      key=lambda r: (-r['values']['count'], r['label']))
        for r in rows:
            r['groups'] = group_sessions_by_month(r.pop('items'))
            r['n_sessions'] = sum(c['n_sessions'] for c in r['cells'].values())
        totals = _values()
        for c in columns:
            for m in metrics:
                totals[m] += c['values'][m]
        period_days = columns[0]['period_days'] if columns else 0
        result = {
            'columns': columns,
            'rows': rows,
            'totals': totals,
            'used': sum(c['used'] for c in columns),
            'service': sum(c['service'] for c in columns),
            'unused': sum(c['unused'] for c in columns),
            'instrument_days': period_days * len(columns),
            'period_days': period_days,
            'metric': kwargs.get('metric_view', 'count'),
            'selected_apps': data['selected_apps'] if data else [],
            'start_date': data['start_date'] if data else None,
            'end_date': data['end_date'] if data else None,
        }
        return result

    @dc.content
    def report_microscopes_usage_content(**kwargs):
        """ Usage of one instrument (the first selected one): days used
        (pie), bookings per PI (table and bars, drilldown to the users of
        each lab) and the sessions of each PI for the sessions dialog. """
        from .report_sessions import usage_drilldown
        from .project_activity import group_sessions_by_month

        data = report_microscopes_usage(**kwargs)
        resources_dict = data['resources_dict']
        rid = data['selected_resources'][0] if data['selected_resources'] else None
        resource = resources_dict.get(rid, {})

        def _items(bookings):
            return _session_items(bookings, resource.get('name', ''))

        total = data['entries'][0]
        pis = data['entries'][1:]
        all_items = []
        for e in pis:
            items = _items(e['bookings'])
            all_items.extend(items)
            e['groups'] = group_sessions_by_month(items)
            e['n_sessions'] = len(items)
        # The total entry has no bookings of its own
        total['groups'] = group_sessions_by_month(all_items)
        total['n_sessions'] = len(all_items)

        # Days of each pie slice ('days' there is in half-day units)
        for p in data['pie_data']:
            p['days'] = round(p['y'] * data['period_days'] / 100, 1)

        data.update({
            'resource': resource,
            'total_entry': total,
            'pi_entries': pis,
            'has_data': total['values']['data'] > 0,
            'drilldown_data': usage_drilldown(pis)
        })
        return data

    @dc.content
    def report_sessions_distribution(**kwargs):
        """ Sessions Overview report: sessions (more than 100 images) of
        bookings within the period, on the selected instruments. """
        from .report_sessions import (image_bins, month_keys, label_every,
                                      session_runner, session_people)
        from .project_activity import group_sessions_by_month

        # Instruments with sessions: microscopes and FIB-SEMs
        data = report_microscopes_usage(resource_tags=SESSION_RESOURCE_TAGS,
                                        **kwargs)
        dm = dc.app.dm  # shortcut
        sessions = dm.get_sessions()
        # Set s.booking for all sessions at once (instead of a query each)
        dm.preload_bookings_sessions(dm.get_bookings(), sessions)
        selected_resources = data['selected_resources']
        resources_dict = data['resources_dict']
        start_date = data['start_date']
        end_date = data['end_date']

        all_users = {u.email: u for u in dm.get_users()}
        active_emails = set()
        for e in data['entries']:
            for u in e.get('users', []):
                active_emails.add(u)

        # Distinct booking owners per calendar year and instrument (all years)
        users_yearly_emails = defaultdict(lambda: defaultdict(set))
        items = []  # sessions in the report
        for s in sessions:
            b = s.booking
            if s.resource_id not in selected_resources or b is None:
                continue
            users_yearly_emails[s.start.year][s.resource_id].add(b.owner.email)
            movies = s.total_movies
            if movies <= 100 or b.start < start_date or b.end > end_date:
                continue
            r = resources_dict.get(s.resource_id, {})
            kind, runner = session_runner(b)
            owner, staff = session_people(b)
            items.append({
                'session': s,
                'owner': owner,
                'staff': staff,
                'date': dm.dt_as_local(s.start),
                'can_view': dm.can_view_session(s),
                'resource': r.get('name', ''),
                'resource_id': s.resource_id,
                'images': movies,
                'size': s.total_size,
                'kind': kind,
                'runner': runner,
                # Read by the dialogs of the 'Who ran the sessions' bars
                'data': {'kind': kind, 'runner': runner.id, 'rid': s.resource_id}
            })
            active_emails.add(b.owner.email)

        n = len(items)
        total_size = sum(it['size'] for it in items)
        total_images = sum(it['images'] for it in items)
        biggest = max(items, key=lambda it: it['images']) if items else None

        # Sessions and data per month, every month of the period
        months = {k: {'key': k, 'label': label, 'count': 0, 'size': 0}
                  for k, label in month_keys(start_date, end_date)}
        for it in items:
            m = months.get(it['date'].strftime('%Y-%m'))
            if m:
                m['count'] += 1
                m['size'] += it['size']
        months = list(months.values())
        every = label_every(len(months))
        for i, m in enumerate(months):
            m['show_label'] = i % every == 0
            if every > 1:  # Few labels shown: all of them with the year
                m['label'] = dt.datetime.strptime(m['key'], '%Y-%m').strftime("%b ’%y")

        # Images per session, with the sessions of each bin for its dialog
        bins = image_bins([it['images'] for it in items])
        for b in bins:
            b_items = [items[i] for i in b.pop('indexes')]
            b['groups'] = group_sessions_by_month(b_items)
            b['size'] = sum(it['size'] for it in b_items)

        # Who ran the sessions: staff members, or the users that booked them
        runners = {'staff': {}, 'users': {}}
        for it in items:
            u = it['runner']
            entries = runners[it['kind']]
            if u.id not in entries:
                entries[u.id] = {'id': u.id, 'name': u.name, 'email': u.email,
                                 'counts': defaultdict(int), 'total': 0}
            e = entries[u.id]
            e['counts'][it['resource_id']] += 1
            e['total'] += 1
        runners = {k: sorted(v.values(), key=lambda e: (-e['total'], e['name']))
                   for k, v in runners.items()}
        runners_count = {k: sum(e['total'] for e in v) for k, v in runners.items()}
        runners_max = max([e['total'] for v in runners.values() for e in v] or [1])

        active_pi = defaultdict(lambda: [])
        for userEmail in active_emails:
            if (user := all_users.get(userEmail)) is None:
                continue
            # Users without PI (e.g. staff) are grouped as their own PI
            pi = user.get_pi() or user
            active_pi[pi.email].append(user)

        active_users = {}
        for piEmail, users in active_pi.items():
            for user in [all_users[piEmail]] + users:
                active_users.setdefault(user.email, user)

        users_yearly = {}
        for year in sorted(users_yearly_emails.keys()):
            by_resource = {}
            year_emails = set()
            for rid in selected_resources:
                emails = users_yearly_emails[year].get(rid, set())
                by_resource[rid] = len(emails)
                year_emails.update(emails)
            users_yearly[year] = {
                'by_resource': by_resource,
                'total': len(year_emails),
            }
        # Instruments without users in any year are left out of the table
        users_yearly_resources = [
            rid for rid in selected_resources
            if any(row['by_resource'][rid] for row in users_yearly.values())]

        data.update({
            'items_count': n,
            'total_size': total_size,
            'avg_images': total_images // n if n else 0,
            'avg_size': total_size // n if n else 0,
            'biggest': biggest,
            'months': months,
            'months_max': max([m['count'] for m in months] or [0]),
            'months_size_max': max([m['size'] for m in months] or [0]),
            'image_bins': bins,
            'image_bins_max': max([b['count'] for b in bins] or [0]),
            'runners': runners,
            'runners_count': runners_count,
            'runners_max': runners_max,
            'active_users': active_users,
            'users_yearly': users_yearly,
            'users_yearly_resources': users_yearly_resources,
            'resource_names': ', '.join(resources_dict[rid]['name']
                                        for rid in selected_resources
                                        if rid in resources_dict)
        })
        return data

    @dc.content
    def report_sessions_distribution_content(**kwargs):
        return report_sessions_distribution(**kwargs)

    def _data_generation_filters(kwargs):
        """ Filters of the Data Generation report: period (local dates,
        this year by default), dashboards and instruments with sessions
        (microscopes and FIB-SEMs), the selected ones, their chart colours
        and the time step ('day', 'month' or 'year') of the charts. """
        from .report_data import granularities

        dm = dc.app.dm
        today = dm.dt_as_local(dm.now()).date()

        def _date(key, default):
            v = kwargs.get(key)
            return (datetime_from_isoformat(v.replace('/', '-')).date()
                    if v else default)

        start = _date('start', dt.date(today.year, 1, 1))
        end = _date('end', dt.date(today.year, 12, 31))
        if end < start:
            start, end = end, start

        args = {k: v for k, v in kwargs.items() if k != 'selected_resources'}
        args['resource_tags'] = SESSION_RESOURCE_TAGS
        resources_dict, resources, _ = _report_resources(args)
        tagged = [r['id'] for r in resources]
        tags = set(SESSION_RESOURCE_TAGS)
        dashboards, dashboard = _report_dashboards(kwargs.get('dashboard_id'),
                                                   resources_dict)
        # Only the instruments with sessions of each dashboard
        for d in dashboards:
            d['instruments'] = [
                rid for rid in d['instruments']
                if set(resources_dict[rid]['tags'].split()) & tags]
        dashboards = [d for d in dashboards if d['instruments']]
        if dashboard is not None and dashboard not in dashboards:
            dashboard = dashboards[0] if dashboards else None
        shown = dashboard['instruments'] if dashboard else tagged

        if 'selected_resources' in kwargs:
            selected = [int(v) for v in json.loads(kwargs['selected_resources'])]
        else:
            selected = list(shown)
        selected = [rid for rid in selected if rid in resources_dict]

        default_gran, grans = granularities(start, end)
        gran = kwargs.get('gran')
        if gran not in grans:
            gran = default_gran
        return {
            'start': start.strftime('%Y/%m/%d'),
            'end': end.strftime('%Y/%m/%d'),
            'start_date': start,
            'end_date': end,
            'today': today,
            'resources_dict': resources_dict,
            'dashboards': dashboards,
            'dashboard': dashboard,
            'shown_resources': shown,
            'selected_resources': selected,
            # Report instruments, then the others of the dashboards
            'instrument_order': list(dict.fromkeys(
                tagged + [rid for d in dashboards for rid in d['instruments']])),
            'gran': gran,
            'grans': grans,
            'metric_view': (kwargs.get('metric_view')
                            if kwargs.get('metric_view') in ('size', 'images', 'sessions')
                            else 'size'),
        }

    def _data_generation_items(filters, dialog=False):
        """ Sessions of the selected instruments whose (local) start date
        is in the period, as report items, and the date of the first
        session of each selected instrument (to count its days in
        service; None for the other instruments with sessions).
        With dialog=True the items have what the sessions dialog shows. """
        from .report_sessions import session_people
        from .report_data import session_kind

        dm = dc.app.dm
        rids = set(filters['selected_resources'])
        start, end = filters['start_date'], filters['end_date']
        resources_dict = filters['resources_dict']
        users = {u.id: u for u in dm.get_users()}
        sessions = dm.get_sessions()
        # Set s.booking for all sessions at once (instead of a query each)
        dm.preload_bookings_sessions(dm.get_bookings(), sessions)
        report_group = _report_group()

        first_dates = {}
        items = []
        for s in sessions:
            if s.start is None:
                continue
            if s.resource_id not in rids:
                first_dates.setdefault(s.resource_id, None)
                continue
            local = dm.dt_as_local(s.start)
            d = local.date()
            if first_dates.get(s.resource_id) is None or d < first_dates[s.resource_id]:
                first_dates[s.resource_id] = d
            if d < start or d > end:
                continue
            extra = s.extra or {}
            raw = extra.get('raw') or {}
            b = s.booking
            owner_id = int(extra.get('owner_id') or 0)
            owner = users.get(owner_id) or (b.owner if b else None)
            images = raw.get('movies') or 0
            pi = owner.get_pi() if owner else None
            it = {
                'session': s,
                'date': local,
                'rid': s.resource_id,
                'resource': resources_dict.get(s.resource_id, {}).get('name', ''),
                'size': s.total_size,
                'images': images,
                'kind': session_kind(raw.get('files'), images),
                'owner': owner,
                'pi': pi,
                # Lab of the PI, or its center
                'group': report_group(pi),
            }
            if dialog:
                it['staff'] = session_people(b)[1]
                it['can_view'] = dm.can_view_session(s)
            items.append(it)
        return items, first_dates

    def _data_generation(**kwargs):
        """ Data Generation report: data (decimal TB) and images of the
        sessions in the period, over time and per instrument. """
        from .report_data import (TB, TIB, time_buckets, aggregate, summary,
                                  per_day, size_bins, kinds, top_groups,
                                  nice_max, decimal_size, short_number,
                                  chart_colors, in_service_since, tick_label,
                                  heat_step, HEAT_RAMP, HEAT_DARK)

        dc.check_user_access('usage_report')
        data = _data_generation_filters(kwargs)
        items, first_dates = _data_generation_items(data)
        rids = data['selected_resources']
        resources_dict = data['resources_dict']
        start, end, today = data['start_date'], data['end_date'], data['today']
        gran, metric = data['gran'], data['metric_view']
        # Colours in a fixed order, so they don't change with the filters:
        # the instruments with sessions first (in the report order)
        order = data['instrument_order']
        data['colors'] = chart_colors(
            [rid for rid in order if rid in first_dates] +
            [rid for rid in order if rid not in first_dates], resources_dict)

        total = summary(items)
        total['per_day'], total['images_per_day'], total['days'] = per_day(
            total['size'], total['images'], start, end, today=today)

        # Per instrument, in the order of the selection
        instruments, no_data = [], []
        for rid in rids:
            r_items = [it for it in items if it['rid'] == rid]
            if not r_items:
                no_data.append(resources_dict[rid]['name'])
                continue
            row = summary(r_items)
            row.update({'rid': rid, 'name': resources_dict[rid]['name'],
                        'color': data['colors'].get(rid),
                        'share': row['size'] / total['size'] if total['size'] else 0})
            row['since'] = in_service_since(start, first_dates.get(rid))
            row['per_day'], _, row['days'] = per_day(
                row['size'], row['images'], start, end, row['since'], today)
            instruments.append(row)
        chart_rids = [r['rid'] for r in instruments]

        # Data, images or sessions per time step, stacked by instrument
        buckets = aggregate(items, chart_rids, time_buckets(start, end, gran), gran)
        div = TB if metric == 'size' else 1
        vmax, ticks = nice_max(max([b['total'][metric] for b in buckets] or [0]) / div)
        for b in buckets:
            b['segments'] = [{'rid': rid, 'value': b['values'][rid][metric],
                              'frac': b['values'][rid][metric] / div / vmax}
                             for rid in chart_rids if b['values'][rid][metric]]
            b['frac'] = b['total'][metric] / div / vmax

        def _metric_label(v):
            if metric == 'size':
                return decimal_size(v)
            return short_number(v)

        def _cell_text(v):
            if metric == 'size':
                return f"{v / TB:,.0f}" if v >= 10 * TB else f"{v / TB:.1f}"
            return short_number(v)

        # Matrix view: instruments (rows) x time steps (columns), the cells
        # shaded by their value (the totals are not shaded)
        cell_max = max([b['values'][rid][metric] for b in buckets
                        for rid in chart_rids] or [0])
        for b in buckets:
            b['cells'] = []
            for rid in chart_rids:
                v = b['values'][rid][metric]
                step = heat_step(v, cell_max)
                b['cells'].append({'rid': rid, 'value': v,
                                   'text': _cell_text(v) if v else '',
                                   'color': HEAT_RAMP[step],
                                   'dark': step >= HEAT_DARK})
            b['total_text'] = _cell_text(b['total'][metric]) if b['total'][metric] else ''
        # The 'All' row, on its own scale (shaded when the values don't fit)
        total_max = max([b['total'][metric] for b in buckets] or [0])
        for b in buckets:
            step = heat_step(b['total'][metric], total_max)
            b['total_color'] = HEAT_RAMP[step]
            b['total_dark'] = step >= HEAT_DARK
        matrix_totals = {rid: sum(b['values'][rid][metric] for b in buckets)
                         for rid in chart_rids}
        matrix_total = sum(matrix_totals.values())

        bins = size_bins(items)
        for b in bins:
            b.pop('items')
        # Top labs (PIs of the same center as a single one)
        labs = top_groups(items, lambda it: it['group']['key']
                          if it['group'] else None, 4)
        names = {it['group']['key']: it['group']['label']
                 for it in items if it['group']}
        for g in labs:
            g['name'] = names[g['key']]
        largest = sorted((it for it in items if it['size']),
                         key=lambda it: -it['size'])[:6]
        for it in largest:
            it['can_view'] = dc.app.dm.can_view_session(it['session'])

        data.update({
            'total': total,
            'tib': total['size'] / TIB,
            'instruments': instruments,
            'no_data': no_data,
            'buckets': buckets,
            'few_buckets': len(buckets) <= 24,
            'ticks': [{'value': t, 'label': tick_label(t)} for t in ticks],
            'vmax': vmax,
            'metric_label': _metric_label,
            'matrix_totals': {rid: _cell_text(v) if v else '' for rid, v in matrix_totals.items()},
            'matrix_total': _cell_text(matrix_total) if matrix_total else '',
            'size_bins': bins,
            'size_bins_max': max([b['count'] for b in bins] or [0]),
            'kinds': kinds(items),
            'labs': labs,
            'largest': largest,
            'dsize': decimal_size,
            'short_number': short_number,
            'TB': TB,
        })
        return data

    @dc.content
    def report_data_generation(**kwargs):
        """ Data Generation report page: filters and the report content. """
        return _data_generation(**kwargs)

    @dc.content
    def report_data_generation_content(**kwargs):
        return _data_generation(**kwargs)

    @dc.content
    def report_data_generation_sessions(**kwargs):
        """ Sessions dialog of the Data Generation report: the sessions of
        a time step ('bucket' of 'gran'), an instrument ('rid'), a kind
        (spa, tomo, other), a size bin ('bin'), a PI ('pi'), or all of them
        ('order': 'size' for the largest first). """
        from .project_activity import group_sessions_by_month
        from .report_data import (KINDS, decimal_size, bucket_key,
                                  size_bin_index, size_bins)

        dc.check_user_access('usage_report')
        filters = _data_generation_filters(kwargs)
        items, _ = _data_generation_items(filters, dialog=True)
        resources_dict = filters['resources_dict']
        gran = filters['gran']
        parts = []

        if rid := int(kwargs.get('rid') or 0):
            items = [it for it in items if it['rid'] == rid]
            parts.append(resources_dict.get(rid, {}).get('name', ''))
        if bucket := kwargs.get('bucket'):
            items = [it for it in items if bucket_key(it['date'], gran) == bucket]
            fmt = {'day': '%Y-%m-%d', 'month': '%Y-%m', 'year': '%Y'}[gran]
            label = {'day': '%b %-d, %Y', 'month': '%B %Y', 'year': '%Y'}[gran]
            parts.append(dt.datetime.strptime(bucket, fmt).strftime(label))
        if kind := kwargs.get('kind'):
            items = [it for it in items if it['kind'] == kind]
            parts.append(KINDS.get(kind, kind))
        if (b := kwargs.get('bin')) not in (None, ''):
            b = int(b)
            items = [it for it in items
                     if it['kind'] != 'other' and size_bin_index(it['size']) == b]
            parts.append(size_bins([])[b]['label'] + ' TB per session')
        # Key of the lab of a PI or its center (see _report_group)
        if group := str(kwargs.get('pi') or ''):
            items = [it for it in items
                     if it['group'] and it['group']['key'] == group]
            if items:
                g = items[0]['group']
                parts.append(g['label'] + ('' if g['center'] else ' lab'))

        by_size = kwargs.get('order') == 'size'
        if by_size:
            items = sorted(items, key=lambda it: -(it['size'] or 0))
            groups = [{'month': 'Largest first', 'count': len(items),
                       'images': sum(it['images'] for it in items),
                       'size': sum(it['size'] or 0 for it in items),
                       'items': items}] if items else []
            parts.append('largest first')
        else:
            groups = group_sessions_by_month(items)

        return {
            'title': ' · '.join(p for p in parts if p) or 'All sessions',
            'count': len(items),
            'size': sum(it['size'] or 0 for it in items),
            'images': sum(it['images'] for it in items),
            'groups': groups,
            'start_date': filters['start_date'],
            'end_date': filters['end_date'],
            'dsize': decimal_size,
        }

    def _activity_labs():
        """ Labs of the Labs Activity report: the ones of get_pi_labs (all
        active PIs for managers, the own lab for PIs), or the user's lab.
        PIs of the same center are a single lab (see _report_group).
        Each lab is a dict with 'id' (of its first PI), 'name' and 'pis'. """
        dm = dc.app.dm
        pis = [dm.get_user_by(id=lab[0]['id']) for lab in dc.get_pi_labs()]
        pis = [pi for pi in pis if pi and pi.is_pi]
        if not pis and (pi := dc.app.user.get_pi()):
            pis = [pi]
        report_group = _report_group()
        labs = {}
        for pi in sorted(pis, key=lambda u: u.name):
            g = report_group(pi)
            lab = labs.setdefault(g['key'], {'id': pi.id, 'name': g['label'],
                                             'pis': []})
            lab['pis'].append(pi)
        return sorted(labs.values(), key=lambda lab: lab['name'].lower())

    @dc.content
    def report_labs_activity(**kwargs):
        """ Labs Activity report: bookings, days, sessions, images and data
        of all members of a lab in a period, per member and instrument,
        and the bookings with their sessions. """
        from .report_labs import lab_activity

        dc.check_user_access('usage_report')
        dm = dc.app.dm
        labs = _activity_labs()
        pi_id = int(kwargs.get('pi_id') or 0)

        def _lab_of(pid):
            return next((lab for lab in labs
                         if any(p.id == pid for p in lab['pis'])), None)

        lab = _lab_of(pi_id)
        if lab is None:
            # By default: the first lab of the list for managers, the
            # user's own lab for other users
            user = dc.app.user
            own = None if user.is_manager else user.get_pi()
            lab = (own and _lab_of(own.id)) or (labs[0] if labs else None)

        # All PIs of the lab (several for a center) and their members
        pis = lab['pis'] if lab else []
        members = list(pis)
        for pi in pis:
            members.extend(pi.get_lab_members(onlyActive=False))
        member_ids = {u.id for u in members}

        def _filter(b):
            return b.is_booking and b.owner_id in member_ids

        bookings, range_dict = dc.get_booking_in_range(kwargs, asJson=False,
                                                       filter=_filter)
        dm.preload_bookings_sessions(bookings)

        # Instrument columns in the usual order; others used go last
        resources = [{'id': r['id'], 'name': r['name'], 'color': r['color']}
                     for r in dc.get_resources()['resources']]
        known = {r['id'] for r in resources}
        for b in bookings:
            if b.resource_id not in known:
                known.add(b.resource_id)
                resources.append({'id': b.resource_id, 'name': b.resource.name,
                                  'color': b.resource.color})

        data = lab_activity(bookings, members, resources,
                            to_local=dm.dt_as_local,
                            can_view=dm.can_view_session)
        # Inactive members without bookings are left out
        data['idle'] = [u for u in data['idle'] if u.is_active]
        start = range_dict['start'].replace('-', '/')
        end = range_dict['end'].replace('-', '/')
        data.update({
            'labs': labs,
            'lab': lab,
            'pi_ids': [pi.id for pi in pis],
            'members': members,
            'start': start,
            'end': end,
            'start_date': dt.datetime.strptime(start, '%Y/%m/%d'),
            'end_date': dt.datetime.strptime(end, '%Y/%m/%d'),
            'n_sessions_data': sum(1 for g in data['groups'] for it in g['items']
                                   for s in it['sessions'] if s['images'])
        })
        return data

    @dc.content
    def report_labs_activity_content(**kwargs):
        return report_labs_activity(**kwargs)

    @dc.content
    def report_pis_usage(**kwargs):

        bookings, range_dict = dc.get_booking_in_range(kwargs, asJson=False)

        pi_dict = {}
        try:
            univ_dict = dc.app.dm.get_universities_dict()
        except:
            univ_dict = {}

        def _get_univ(email, default=None):
            for k, v in univ_dict.items():
                if email.endswith(k):
                    return v
            return default

        report_group = _report_group()
        for b in bookings:
            pi = b.owner.get_pi()
            if pi:
                # PIs of the same center in a single row, with the center
                # name and the emails of its PIs
                group = report_group(pi)
                if group['center']:
                    first_name, last_name = '', group['label']
                else:
                    parts = pi.name.split()
                    first_name = ' '.join(parts[:-1])
                    last_name = parts[-1]
                if group['key'] not in pi_dict:
                    pi_dict[group['key']] = {
                        'first_name': first_name,
                        'last_name': last_name,
                        'email': pi.email,
                        # 'email_rev': pi.email[::-1],  # reverse email for sorting
                        'university': _get_univ(pi.email, 'z-Unknown'),
                        'bookings': 0,
                        'days': 0,
                        'users': set()
                    }
                pi_entry = pi_dict[group['key']]
                if pi.email not in pi_entry['email'].split(', '):
                    pi_entry['email'] += f', {pi.email}'
                pi_entry['bookings'] += 1
                pi_entry['days'] += b.days
                pi_entry['users'].add(b.owner.email)

        data = {
            'pi_list': sorted(pi_dict.values(), key=lambda pi: pi['university'].lower())
        }
        data.update(range_dict)

        return data


    @dc.content
    def invoice_periods_list(**kwargs):
        c = 0
        periods = []

        for ip in dc.app.dm.get_invoice_periods(orderBy='start'):
            p = {
                'id': ip.id,
                'status': ip.status,
                'start': ip.start,
                'end': ip.end,
                'period': pretty_quarter((ip.start, ip.end))
            }
            if ip.status != 'disabled':
                c += 1
                p['order'] = c
            else:
                p['order'] = 0
            periods.append(p)

        periods.sort(key=lambda p: p['order'], reverse=True)

        return {'invoice_periods': periods}

    @dc.content
    def invoice_period_form(**kwargs):
        dm = dc.app.dm
        invoice_period_id = kwargs['invoice_period_id']
        if invoice_period_id:
            ip = dm.get_invoice_period_by(id=invoice_period_id)
        else:
            ip = dm.InvoicePeriod(status='active',
                                  start=dt.datetime.now(),
                                  end=dt.datetime.now())

        return {
            'invoice_period': ip
        }

    @dc.content
    def transactions_list(**kwargs):
        dm = dc.app.dm  # shortcut
        period = dm.get_invoice_period_by(id=int(kwargs['period']))

        def _filter(t):
            return ((period.start < t.date < period.end) and
                    ('pi' not in kwargs or t.user.id == kwargs['pi']))

        transactions = [t for t in dm.get_transactions() if _filter(t)]
        transactions_dict = {}

        for t in transactions:
            user_id = t.user.id
            if user_id not in transactions_dict:
                transactions_dict[user_id] = 0
            transactions_dict[user_id] += int(float(t.amount))

        return {
            'transactions': transactions,
            'period': period,
            'transactions_dict': transactions_dict
        }

    @dc.content
    def invoice_period(**kwargs):
        dm = dc.app.dm  # shortcut
        period = dm.get_invoice_period_by(id=int(kwargs['period']))
        tabs = [
            {'label': 'overall',
             'template': 'time_distribution.html'
             },
            {'label': 'invoices',
             'template': 'invoices_list.html'
             },
            {'label': 'transactions',
             'template': 'transactions_list.html',
             }
        ]
        tab = kwargs.get('tab', tabs[0]['label'])
        data = {
            'period': period,
            'tabs': tabs,
            'selected_tab': tab,
            'base_url': flask.url_for('main',
                                      content_id='invoice_period',
                                      period=period.id,
                                      tab=tab)
        }

        report_args = {
            'start': pretty_date(period.start),
            'end': pretty_date(period.end),
            'details': kwargs.get('details', None),
            'group': kwargs.get('group', 1)
        }

        data.update(transactions_list(period=period.id))
        data.update(reports_invoices(**report_args))
        data.update(reports_time_distribution(**report_args))

        return data

    @dc.content
    def transaction_form(**kwargs):
        dm = dc.app.dm
        transaction_id = kwargs['transaction_id']
        if transaction_id:
            t = dm.get_transaction_by(id=transaction_id)
        else:
            t = dm.Transaction(date=dt.datetime.now(),
                               amount=0,
                               comment='')

        return {
            'transaction': t,
            'pi_list': [u for u in dm.get_users() if u.is_pi]
        }

    @dc.content
    def report_raw_data(**kwargs):
        dsJsonFile = os.path.expanduser('~/all.json')

        with open(dsJsonFile) as f:
            dsJson = json.load(f)

        cols = ['Group', 'Total-DS', 'Total-Size', 'Total-SizeHidden']
        rows = []

        total_count = 0
        total_size = 0

        years = range(2021, 2026)

        hiddenCols = []

        def _addHidden(index):
            hiddenCols.extend([
                {'targets': index, 'visible': False},
                {'targets': index - 1, 'orderData': [index]}
            ])

        _addHidden(3)

        for year in years:
            cols.append(f"{year}-DS")
            cols.append(f"{year}-Size")
            _addHidden(len(cols))
            cols.append(f"{year}-SizeHidden")

        for g, datasets in dsJson.items():
            size = sum(ds['size'] for ds in datasets)
            count = len(datasets)
            yearsSize = defaultdict(lambda: 0)
            yearsCount = defaultdict(lambda: 0)

            total_size += size
            total_count += count
            for ds in datasets:
                year = int(ds['year'])
                yearsSize[year] += ds['size']
                yearsCount[year] += 1

            newRow = {
                'Group': g,
                'Total-DS': count,
                'Total-Size': Pretty.size(size),
                'Total-SizeHidden': size
            }
            for year in years:
                newRow[f"{year}-DS"] = yearsCount[year]
                newRow[f"{year}-Size"] = Pretty.size(yearsSize[year])
                newRow[f"{year}-SizeHidden"] = yearsSize[year]

            rows.append(newRow)

        totalRow = {
            'Group': 'Total',
            'Total-DS': total_count,
            'Total-Size': Pretty.size(total_size),
            'Total-SizeHidden': total_size
        }
        # Compute totals per year
        for year in years:
            for col in [f"{year}-DS", f"{year}-SizeHidden"]:
                totalRow[col] = sum(row[col] for row in rows)
            totalRow[f"{year}-Size"] = Pretty.size(totalRow[f"{year}-SizeHidden"])

        rows.append(totalRow)

        return {
            'columns': cols,
            'rows': rows,
            'hidden': hiddenCols
        }


