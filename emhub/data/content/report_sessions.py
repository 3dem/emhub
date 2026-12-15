"""
Helpers for the Sessions Overview report: round histogram bins for the
images per session, the months of the report period, and who ran each
session (a staff member or the user who booked it).
"""

import math

from .project_activity import MONTHS

# Bin widths tried for the images-per-session histogram, smallest first
BIN_STEPS = [500, 1000, 2000, 2500, 5000, 10000, 20000, 25000, 50000, 100000]


def _short(n):
    """ 2500 -> '2.5k', 10000 -> '10k', 800 -> '800'. """
    if n >= 1000:
        v = n / 1000
        return f"{v:g}k"
    return str(n)


def image_bins(values, max_bins=8, tail_quantile=0.95):
    """ Round bins for the images per session.

    The bin width is the smallest of BIN_STEPS that covers the values up to
    `tail_quantile` with at most `max_bins` bins; the values above go in a
    last '≥ X' bin, so a few huge sessions don't flatten the chart.

    Returns:
        list of {'lo', 'hi' (None for the last open bin), 'label', 'count',
        'indexes'} where 'indexes' are the positions of the values in it.
    """
    if not values:
        return []
    ordered = sorted(values)
    q = ordered[min(len(ordered) - 1, int(tail_quantile * len(ordered)))]
    q = max(q, 1)
    step = BIN_STEPS[-1]
    for s in BIN_STEPS:
        if math.ceil(q / s) <= max_bins:
            step = s
            break
    n = max(1, math.ceil(q / step))
    # Without values above the last regular bin, no open bin is needed
    has_tail = ordered[-1] >= n * step
    bins = []
    for i in range(n):
        lo, hi = i * step, (i + 1) * step
        # Short labels so they fit under narrow bars: '2.5–5k', not '2.5k–5k'
        lo_s = _short(lo)
        if hi >= 1000 and lo_s.endswith('k'):
            lo_s = lo_s[:-1]
        label = f"<{_short(hi)}" if i == 0 else f"{lo_s}–{_short(hi)}"
        bins.append({'lo': lo, 'hi': hi, 'label': label, 'count': 0, 'indexes': []})
    if has_tail:
        lo = n * step
        bins.append({'lo': lo, 'hi': None, 'label': f"≥{_short(lo)}", 'count': 0, 'indexes': []})

    for i, v in enumerate(values):
        k = min(int(v // step), len(bins) - 1)
        bins[k]['count'] += 1
        bins[k]['indexes'].append(i)
    return bins


def month_keys(start, end):
    """ Months from `start` to `end` (dates or datetimes), both included,
    as (key 'YYYY-MM', label) pairs; the label is 'Oct' or "Jan ’26" for
    January and the first month. """
    keys = []
    y, m = start.year, start.month
    first = True
    while (y, m) <= (end.year, end.month):
        label = MONTHS[m - 1]
        if first or m == 1:
            label += f" ’{y % 100:02d}"
        keys.append((f"{y}-{m:02d}", label))
        first = False
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return keys


def label_every(n, max_labels=12, max_long=7):
    """ Show one x label every this many bars, so labels don't overlap:
    all of up to `max_labels` short labels ('Oct'), else at most `max_long`
    (longer, with the year). """
    return 1 if n <= max_labels else math.ceil(n / max_long)


def is_staff_user(user):
    """ Facility staff: any 'staff-<unit>' role, or a manager. """
    return bool(user) and (user.is_manager or user.staff_unit is not None)


def session_runner(booking):
    """ Who ran a session: ('staff', user) when the booking has a staff
    operator or its owner is staff, else ('users', owner). """
    op = booking.operator
    if is_staff_user(op):
        return 'staff', op
    owner = booking.owner
    if is_staff_user(owner):
        return 'staff', owner
    return 'users', owner


def session_people(booking):
    """ People of a session for the sessions dialogs: (owner, staff), the
    user who booked it and its staff operator (None when no staff member
    was assigned). """
    if booking is None:
        return None, None
    op = booking.operator
    return booking.owner, (op if is_staff_user(op) else None)


def usage_drilldown(entries):
    """ Drilldown series of the 'Bookings per PI' chart (Microscopes Usage):
    for each PI entry (with 'label' and 'bookings'), its bookings counted
    per user (booking owner), most bookings first. """
    series = []
    for e in entries:
        counts = {}
        for b in e['bookings']:
            name = b.owner.name
            counts[name] = counts.get(name, 0) + 1
        series.append({
            'id': e['label'],
            'name': e['label'],
            'data': sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        })
    return series
