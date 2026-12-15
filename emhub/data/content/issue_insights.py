# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
""" Insights of the instrument issues in the Logbook entries page (view
'insights'), adapted from the Insights page of 3dem/emhub#190 to the data
of the 'issue_report' entries.

Pure functions over plain issue rows (see compute), so they are easy to
test. History rows have a date and no time, so times are in days.

    issues        Issues of the period (entry date).
    response      Days from the report to the first staff row (issues
                  reported by users).
    solve         Days from the first row to the first 'solved' row.
    open          Issues whose status is not solved (all dates).
    booked hours  EMhub bookings of the instruments in the period.
    recurrence    Same logbook and problem area reported again within
                  RECURRENCE_DAYS (issues reported by users).
"""

import datetime as dt
import math
from collections import Counter, defaultdict

URGENCIES = ['critical', 'high', 'medium', 'low']
SOLVED = 'solved'
AGE_BUCKETS = [('< 1 d', 1), ('1–7 d', 7), ('7–30 d', 30), ('> 30 d', None)]
RECURRENCE_DAYS = 30
NO_LAB = 'No lab on record'
TOP = 8  # bars in the 'by' charts, the rest in 'Other'
MAX_WEEKS = 26  # longer periods are shown per month


def percentile(values, q):
    """ Percentile with linear interpolation, None for no values. """
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    k = (len(values) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


def parse_day(value):
    try:
        return dt.datetime.strptime(value or '', '%Y/%m/%d').date()
    except ValueError:
        return None


def _top(counter, n=TOP):
    pairs = counter.most_common()
    if len(pairs) > n:
        pairs = pairs[:n - 1] + [('Other', sum(v for _, v in pairs[n - 1:]))]
    top = max([v for _, v in pairs] or [1])
    return [{'label': k, 'value': v, 'pct': round(100 * v / top)} for k, v in pairs]


def _buckets(start, end):
    """ Weeks (from Monday) of the period, or months for long periods.
    Returns (unit, [(first_day, label)]). """
    if (end - start).days <= MAX_WEEKS * 7:
        d = start - dt.timedelta(days=start.weekday())
        out = []
        while d <= end:
            out.append((d, d.strftime('%b %-d')))
            d += dt.timedelta(days=7)
        return 'week', out
    d = start.replace(day=1)
    out = []
    while d <= end:
        out.append((d, d.strftime('%b %Y') if d.month == 1 or not out else d.strftime('%b')))
        d = (d + dt.timedelta(days=32)).replace(day=1)
    return 'month', out


def _bucket_index(buckets, day):
    idx = None
    for i, (first, _) in enumerate(buckets):
        if day >= first:
            idx = i
    return idx


def compute(issues, start, end, today, booked_hours=None, logbooks=None):
    """ Insights of the issue rows (dicts) of the selected logbooks.

    issues: every issue of the logbooks (all dates), each with
        id, title, logbook_id, date (local date), staff (bool),
        status, area (label or ''), symptoms (labels), lab, actions
        ([(date, status)] with dates as 'YYYY/MM/DD').
    start, end: the period (dates, inclusive).
    booked_hours: {logbook_id: hours booked in the period}.
    logbooks: [(logbook_id, name)] for the per-instrument table (only
        with several logbooks).
    """
    booked_hours = booked_hours or {}
    period = [i for i in issues if i['date'] and start <= i['date'] <= end]
    users = [i for i in period if not i['staff']]

    def _first_day(i):
        days = [parse_day(a[0]) for a in i['actions']]
        return next((d for d in days if d), None) or i['date']

    def _urgency(i):
        statuses = [a[1] for a in i['actions'] if a[1] in URGENCIES]
        return statuses[0] if statuses else ''

    def _response(i):
        if i['staff'] or len(i['actions']) < 2:
            return None
        d0, d1 = parse_day(i['actions'][0][0]), parse_day(i['actions'][1][0])
        return (d1 - d0).days if d0 and d1 else None

    def _solve(i):
        first = _first_day(i)
        for date, status in i['actions']:
            if status == SOLVED and (d := parse_day(date)) and first:
                return (d - first).days
        return None

    response = [r for r in map(_response, users) if r is not None]
    solve = {i['id']: s for i in period if (s := _solve(i)) is not None}
    open_issues = [i for i in issues if i['status'] in URGENCIES]

    # Issues per week (or month) by urgency
    unit, buckets = _buckets(start, end)
    series = {u: [0] * len(buckets) for u in URGENCIES + ['']}
    for i in period:
        if (k := _bucket_index(buckets, i['date'])) is not None:
            series[_urgency(i)][k] += 1
    totals = [sum(series[u][k] for u in series) for k in range(len(buckets))]
    top = max(totals + [1])
    trend = {
        'unit': unit, 'max': top,
        'ticks': sorted({0, top, (top + 1) // 2}),
        'no_status': sum(series['']),
        'bars': [{'label': label, 'total': totals[k], 'show_label': k % math.ceil(len(buckets) / 7) == 0,
                  'segments': [{'urgency': u or 'none', 'value': series[u][k],
                                'pct': round(100 * series[u][k] / top, 1)}
                               for u in URGENCIES[::-1] + [''] if series[u][k]]}
                 for k, (_, label) in enumerate(buckets)],
    }

    # Open issues by age (all open issues, now)
    ages = Counter()
    for i in open_issues:
        days = (today - i['date']).days if i['date'] else 0
        for label, limit in AGE_BUCKETS:
            if limit is None or days < limit:
                ages[label] += 1
                break
    age_top = max([ages.get(label, 0) for label, _ in AGE_BUCKETS] + [1])
    by_age = [{'label': label, 'value': ages.get(label, 0),
               'pct': round(100 * ages.get(label, 0) / age_top)} for label, _ in AGE_BUCKETS]

    # Recurring problems: same logbook and area again within the window
    groups = defaultdict(list)
    for i in sorted(users, key=lambda i: i['date']):
        if i['area']:
            groups[(i['logbook_id'], i['area'])].append(i)
    names = dict(logbooks or [])
    recurrence = []
    for (lb, area), items in groups.items():
        repeats = sum(1 for a, b in zip(items, items[1:])
                      if (b['date'] - a['date']).days <= RECURRENCE_DAYS)
        if repeats:
            recurrence.append({'logbook': names.get(lb, ''), 'area': area,
                               'issues': len(items), 'repeats': repeats})
    recurrence.sort(key=lambda r: (-r['repeats'], -r['issues']))

    booked = sum(v for v in booked_hours.values() if v)
    per_logbook = []
    if logbooks and len(logbooks) > 1:
        for lb, name in logbooks:
            items = [i for i in period if i['logbook_id'] == lb]
            hours = booked_hours.get(lb) or 0
            per_logbook.append({
                'id': lb, 'name': name, 'issues': len(items),
                'open': sum(1 for i in open_issues if i['logbook_id'] == lb),
                'booked_hours': round(hours),
                'per_100': round(100 * len(items) / hours, 2) if hours else None,
                'solve_days': percentile([solve[i['id']] for i in items if i['id'] in solve], 0.5),
            })

    return {
        'start': start, 'end': end,
        'totals': {
            'issues': len(period), 'users': len(users), 'staff': len(period) - len(users),
            'open': len(open_issues),
            'open_note': ' · '.join(f'{n} {u}' for u in URGENCIES
                                    if (n := sum(1 for i in open_issues if i['status'] == u))),
            'response': {'n': len(response), 'median': percentile(response, 0.5),
                         'p90': percentile(response, 0.9)},
            'solve': {'n': len(solve), 'median': percentile(list(solve.values()), 0.5)},
            'booked_hours': round(booked),
            'per_100': round(100 * len(period) / booked, 2) if booked else None,
            'recurring': len(recurrence),
        },
        'trend': trend,
        'by_area': _top(Counter(i['area'] for i in users if i['area'])),
        'by_lab': _top(Counter(i['lab'] or NO_LAB for i in users)),
        'by_age': by_age,
        'recurrence': recurrence[:6],
        'oldest_open': sorted(open_issues, key=lambda i: i['date'] or today)[:5],
        'per_logbook': per_logbook,
    }
