# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
"""
Dashboards of the instruments, stored in config:resources as an ordered list:

    "dashboards": [
        {"id": "tem", "name": "TEM", "roles": [],
         "instruments": [1, 2, 20, 3, 4],   # cards, in display order
         "status": [1, 2, 20, 3, 4]},       # 'Status today', same order
        ...
    ]

Instruments may also be given by resource name (older configs); they are
saved as resource ids. Empty 'roles' means everybody can see the dashboard
(managers see all of them).

The Dashboards dialog of the Resources page edits them, and the dashboard
page shows a tab for each one (templates/dashboard_tabs.html) with its
instruments in that order; without dashboards it shows all resources.
"""

import re


def _slug(text):
    return re.sub(r'[^a-z0-9]+', '-', str(text).lower()).strip('-') or 'dashboard'


def resource_ids(keys, resources):
    """ Resource ids of a list of ids or names (unknown ones dropped,
    order kept, no repetitions). 'resources' are Resource objects or dicts. """
    def _get(r, key):
        return r[key] if isinstance(r, dict) else getattr(r, key)

    by_id = {_get(r, 'id'): r for r in resources}
    by_name = {}
    for r in resources:
        by_name.setdefault(_get(r, 'name'), _get(r, 'id'))
        by_name.setdefault(_get(r, 'name').strip(), _get(r, 'id'))
    ids = []
    for k in keys or []:
        if isinstance(k, int) or (isinstance(k, str) and k.isdigit() and int(k) in by_id):
            rid = int(k)
        else:
            rid = by_name.get(k, by_name.get(str(k).strip()))
        if rid in by_id and rid not in ids:
            ids.append(rid)
    return ids


def get_dashboards(dm, resources=None):
    """ Dashboards of config:resources with resource ids. """
    resources = resources if resources is not None else dm.get_resources()
    result = []
    for d in (dm.get_config('resources') or {}).get('dashboards') or []:
        instruments = resource_ids(d.get('instruments'), resources)
        status = resource_ids(d.get('status', instruments), resources)
        result.append(dict(d, roles=list(d.get('roles') or []),
                           instruments=instruments,
                           status=[i for i in instruments if i in status]))
    return result


def clean_dashboards(dashboards, valid_ids=None):
    """ Validated copy: non-empty unique names, unique ids (made from the
    name when missing), each instrument in one dashboard at most (the
    first), 'status' a subset of 'instruments' in the same order. Other keys
    of each dashboard are kept. """
    if not isinstance(dashboards, list):
        raise Exception("Dashboards must be a list.")
    valid = set(valid_ids) if valid_ids is not None else None
    result, ids, names, used = [], set(), set(), set()
    for d in dashboards:
        name = str(d.get('name') or '').strip()
        if not name:
            raise Exception("Every dashboard needs a name.")
        if name.lower() in names:
            raise Exception(f"Duplicated dashboard name '{name}'.")
        names.add(name.lower())
        did = base = _slug(d.get('id') or name)
        n = 1
        while did in ids:
            n += 1
            did = f'{base}-{n}'
        ids.add(did)
        instruments = []
        for rid in d.get('instruments') or []:
            rid = int(rid)
            if rid not in used and (valid is None or rid in valid):
                used.add(rid)
                instruments.append(rid)
        status = {int(rid) for rid in d.get('status') or []}
        roles = [str(r).strip() for r in d.get('roles') or [] if str(r).strip()]
        result.append(dict(d, id=did, name=name, roles=roles,
                           instruments=instruments,
                           status=[i for i in instruments if i in status]))
    return result


def save_dashboards(dm, dashboards):
    """ Validate and store the dashboards in config:resources (only that key
    changes). Keys of the stored dashboards that the dialog does not edit
    are kept. Returns the stored list. """
    form = dm.get_form_by_name('config:resources')
    config = dict(form.definition or {}) if form else {}
    old = {d.get('id'): d for d in config.get('dashboards') or []}
    dashboards = [dict(old.get(d.get('id')) or {}, **d) for d in dashboards]
    dashboards = clean_dashboards(dashboards, [r.id for r in dm.get_resources()])
    config['dashboards'] = dashboards
    if form is None:
        dm.create_form(name='config:resources', definition=config)
    else:
        dm.update_form(id=form.id, definition=config)  # also the Redis cache
    return dashboards


def visible_dashboards(dashboards, user):
    """ Dashboards the user can see: all for managers, otherwise those with
    no roles or with any of the user's roles. """
    if user.is_manager:
        return list(dashboards)
    return [d for d in dashboards if user.has_any_role(d.get('roles') or [])]


def resolve_dashboard(dm, user, dashboard_id=None, resources=None,
                      default_id=None):
    """ The dashboard to display and the ones the user can see, as
    (dashboard, visible). (None, []) when no dashboards are configured.
    Without dashboard_id: 'default_id', or the first visible one. """
    dashboards = get_dashboards(dm, resources)
    if not dashboards:
        return None, []
    visible = visible_dashboards(dashboards, user)
    if not visible:
        raise Exception("You do not have access to any dashboard.")
    for did in ([dashboard_id] if dashboard_id else [default_id]):
        for d in visible:
            if d['id'] == did:
                return d, visible
    if dashboard_id:
        raise Exception("You do not have access to this dashboard.")
    return visible[0], visible


def dashboard_resources(dashboard, resources, key='instruments'):
    """ Resources (dicts or objects) of the dashboard, in its order. """
    def _id(r):
        return r['id'] if isinstance(r, dict) else r.id

    by_id = {_id(r): r for r in resources}
    return [by_id[i] for i in dashboard.get(key) or [] if i in by_id]


def dashboard_tabs(dashboards, resources, images=3):
    """ Tabs of the dashboards: id, name, number of instruments and the
    images of the first ones ('resources' as dicts with 'image'). """
    tabs = []
    for d in dashboards:
        res = dashboard_resources(d, resources)
        tabs.append({'id': d['id'], 'name': d.get('name') or d['id'],
                     'count': len(res),
                     'images': [r['image'] for r in res if r.get('image')][:images]})
    return tabs


def week_info(week, this_week, sunday_first=False):
    """ Week selector data of the (Monday) date 'week': ISO number, offset
    in weeks from 'this_week', the dates ('Dec 7 – 13, 2026') and the dates
    of the previous / next weeks (YYYY-MM-DD). 'sunday_first' shows the
    dates from the Sunday before. """
    import datetime as dt
    first = week - dt.timedelta(days=1 if sunday_first else 0)
    last = first + dt.timedelta(days=6)
    end = (last.strftime('%-d, %Y') if last.month == first.month
           else last.strftime('%b %-d, %Y'))
    d7 = dt.timedelta(days=7)
    return {'number': week.isocalendar()[1],
            'offset': (week - this_week).days // 7,
            'dates': f"{first.strftime('%b %-d')} – {end}",
            'date_str': week.strftime('%Y-%m-%d'),
            'prev_str': (week - d7).strftime('%Y-%m-%d'),
            'next_str': (week + d7).strftime('%Y-%m-%d')}


# Status today: the booking that best describes the day of an instrument,
# problems first; slots only count when there is nothing else
STATUS_ORDER = ['downtime', 'repair', 'maintenance', 'cryo-cycle',
                'training', 'special', 'booking', 'slot']


def day_status(dm, bookings, now=None):
    """ Status of an instrument from its bookings of today, as
    {'tier': 'ok'|'down'|'repair', 'label': 'In use · J. Smith', 'booking_id'}.
    Requests (from project entries) do not count. """
    from emhub.utils import shortname
    now = now or dm.now()
    bookings = [b for b in bookings if b.type != 'request']
    if not bookings:
        return {'tier': 'ok', 'label': 'Free today', 'booking_id': None}

    def _rank(b):
        return (STATUS_ORDER.index(b.type) if b.type in STATUS_ORDER
                else len(STATUS_ORDER), b.start)

    active = [b for b in bookings if b.start <= now <= b.end] or bookings
    pool = [b for b in active if b.type != 'slot'] or active
    b = min(pool, key=_rank)

    if b.type == 'slot':
        label = 'Open slot'
    elif b.type == 'booking':
        state = 'In use' if b.start <= now <= b.end else 'Booked'
        label = f"{state} · {shortname(b.owner)}"
    elif b.type in ('downtime', 'repair', 'maintenance', 'cryo-cycle'):
        end = dm.dt_as_local(b.end)
        if end.date() == dm.dt_as_local(now).date():
            fmt = '%I %p' if end.minute == 0 else '%I:%M %p'
            until = end.strftime(fmt).lstrip('0')
        else:
            until = end.strftime('%b %d').replace(' 0', ' ')
        label = f"{b.type.capitalize()} · until {until}"
    else:
        label = b.type.capitalize()
        if b.owner:
            label += f" · {shortname(b.owner)}"

    tier = ('down' if b.type == 'downtime' else
            'repair' if b.type in ('repair', 'maintenance') else 'ok')
    return {'tier': tier, 'label': label, 'booking_id': b.id}


def status_today(dm, resource_ids, now=None):
    """ Status today (see day_status) of each resource id: {id: status}. """
    import datetime as dt
    now = now or dm.now()
    local = dm.dt_as_local(now)
    today = local.date()
    by_resource = {rid: [] for rid in resource_ids}
    # A wider range: get_bookings_range may miss bookings of a single day
    day = dt.timedelta(days=1)
    for b in dm.get_bookings_range(local - day, local + day):
        if (b.resource_id in by_resource and
                dm.dt_as_local(b.start).date() <= today <= dm.dt_as_local(b.end).date()):
            by_resource[b.resource_id].append(b)
    return {rid: day_status(dm, bl, now) for rid, bl in by_resource.items()}
