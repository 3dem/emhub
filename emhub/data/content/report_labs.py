"""
Helpers for the Labs Activity report: the bookings of a lab's members in a
period, counted per member and instrument (bookings, days, sessions, images
and data), and the bookings with their sessions, grouped by month.
"""

from collections import OrderedDict

from .project_activity import FULL_MONTHS

METRICS = ('count', 'days', 'sessions', 'images', 'data')


def booking_days(booking):
    """ Days of a booking on its instrument, in half days (as in the
    Microscopes Usage report). """
    return booking.units(hours=12) / 2


def _zero():
    return {m: 0 for m in METRICS}


def _add(values, b_values):
    for m in METRICS:
        values[m] += b_values[m]


def lab_activity(bookings, members, resources, to_local=None, can_view=None):
    """ Activity of a lab from its bookings.

    Args:
        bookings: bookings of the lab members in the period (any order),
            with their sessions loaded in booking.session.
        members: users of the lab, PI first.
        resources: dicts with 'id' (and 'name', 'color'...) giving the
            order of the instrument columns.
        to_local: function to convert a datetime to local time.
        can_view: function(session) -> True if the user can open it.

    Returns:
        dict with:
          rows: one per member with bookings: {'user', 'cells': {rid: values},
              'values'}, most days first;
          idle: members without bookings;
          columns: resources used, in the given order, each with 'values';
          totals: values of all bookings;
          groups: bookings grouped by month, newest first, each item with
              booking, date, days, sessions (session, images, size,
              can_view), images and size.
    """
    to_local = to_local or (lambda d: d)
    can_view = can_view or (lambda s: True)
    member_ids = {u.id for u in members}

    rows = OrderedDict()
    columns = {}
    totals = _zero()
    items = []

    for b in bookings:
        if b.owner_id not in member_ids:
            continue
        sessions = []
        for s in sorted(b.session, key=lambda s: s.start or b.start):
            sessions.append({'session': s, 'images': s.images or 0,
                             'size': s.total_size or 0,
                             'can_view': can_view(s)})
        values = {
            'count': 1,
            'days': booking_days(b),
            'sessions': len(sessions),
            'images': sum(s['images'] for s in sessions),
            'data': sum(s['size'] for s in sessions)
        }
        rid = b.resource_id
        row = rows.setdefault(b.owner_id, {'user': b.owner, 'cells': {},
                                           'values': _zero()})
        _add(row['cells'].setdefault(rid, _zero()), values)
        _add(row['values'], values)
        _add(columns.setdefault(rid, _zero()), values)
        _add(totals, values)
        items.append({'booking': b, 'date': to_local(b.start),
                      'days': values['days'], 'sessions': sessions,
                      'images': values['images'], 'size': values['data']})

    rows = sorted(rows.values(),
                  key=lambda r: (-r['values']['days'], r['user'].name))
    idle = [u for u in members if u.id not in {r['user'].id for r in rows}]
    columns = [dict(r, values=columns[r['id']])
               for r in resources if r['id'] in columns]

    # Bookings by month, newest first
    groups = []
    for it in sorted(items, key=lambda it: it['date'], reverse=True):
        d = it['date']
        month = f"{FULL_MONTHS[d.month - 1]} {d.year}"
        if not groups or groups[-1]['month'] != month:
            groups.append({'month': month, 'count': 0, 'days': 0,
                           'images': 0, 'size': 0, 'items': []})
        g = groups[-1]
        g['count'] += 1
        g['days'] += it['days']
        g['images'] += it['images']
        g['size'] += it['size']
        g['items'].append(it)

    return {'rows': rows, 'idle': idle, 'columns': columns,
            'totals': totals, 'groups': groups}
