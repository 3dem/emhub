"""
Helpers for the Projects list: the activity span of a project (small bar
chart of its entries, bookings and sessions over time) and its sessions
grouped by month for the sessions dialog.
"""

import math

MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
          'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
FULL_MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
               'August', 'September', 'October', 'November', 'December']

# Months per bar, the smallest one that keeps the chart within max_bars
_STEPS = [(1, 'month'), (3, 'quarter'), (6, 'half'), (12, 'year')]

BAR_MAX_HEIGHT = 18  # px
BAR_MIN_HEIGHT = 4


def _month_index(d):
    return d.year * 12 + d.month - 1


def _month_label(mi):
    return f"{MONTHS[mi % 12]} {mi // 12}"


def _bin_label(mi, step):
    year, m = mi // 12, mi % 12
    if step == 1:
        return f"{MONTHS[m]} {year}"
    if step == 3:
        return f"Q{m // 3 + 1} {year}"
    if step == 6:
        return f"H{m // 6 + 1} {year}"
    return str(year)


def _span_label(first, last):
    if first == last:
        return _month_label(first)
    if first // 12 == last // 12:
        return f"{MONTHS[first % 12]}–{MONTHS[last % 12]} {last // 12}"
    return f"{_month_label(first)} – {_month_label(last)}"


def _length_label(n_months):
    if n_months < 24:
        return f"{n_months} mo"
    return f"{n_months / 12:.1f} yr".replace('.0 yr', ' yr')


def project_activity(events, max_bars=12):
    """ Activity span of a project from its events.

    Args:
        events: iterable of (datetime, is_session) pairs, one per project
            entry, booking or session (None datetimes are ignored).
        max_bars: maximum number of bars, the months are grouped in
            quarters, halves or years to keep within this limit.

    Returns:
        None if there are no events, otherwise a dict with the first and
        last dates, 'span' and 'length' labels and the 'bars', each one with
        'count', 'session' (if any session in that period), 'height' (px)
        and 'label'.
    """
    events = [(d, s) for d, s in events if d is not None]
    if not events:
        return None

    first_date = min(d for d, _ in events)
    last_date = max(d for d, _ in events)
    first, last = _month_index(first_date), _month_index(last_date)
    n_months = last - first + 1

    step = next((s for s, _ in _STEPS if math.ceil(n_months / s) <= max_bars),
                _STEPS[-1][0])
    # Align bins to calendar quarters/halves/years
    start = first - (first % step)
    n_bins = (last - start) // step + 1
    counts = [0] * n_bins
    sessions = [False] * n_bins
    for d, is_session in events:
        i = (_month_index(d) - start) // step
        counts[i] += 1
        sessions[i] = sessions[i] or bool(is_session)

    top = max(counts)
    bars = []
    for i, c in enumerate(counts):
        label = _bin_label(start + i * step, step)
        h = (BAR_MIN_HEIGHT + round((BAR_MAX_HEIGHT - BAR_MIN_HEIGHT) * c / top)
             if c else 2)
        bars.append({
            'count': c,
            'session': sessions[i],
            'height': h,
            'label': f"{label}: {c} event{'s' if c != 1 else ''}"
                     + (" (sessions)" if sessions[i] else "")
        })

    return {
        'first': first_date,
        'last': last_date,
        'months': n_months,
        'days': (last_date - first_date).days,
        'step': dict(_STEPS)[step],
        'span': _span_label(first, last),
        'length': _length_label(n_months),
        'bars': bars
    }


def group_sessions_by_month(items):
    """ Group sessions by month, newest first.

    Args:
        items: list of dicts with at least 'date' (datetime or None),
            'images' and 'size' keys (any other keys are kept).
    Returns:
        list of {'month', 'count', 'images', 'size', 'items'}; sessions
        without a date go in a last 'No date' group.
    """
    def _key(it):
        d = it['date']
        return (d is not None, d.timestamp() if d is not None else 0)

    groups = []
    current = None
    for it in sorted(items, key=_key, reverse=True):
        d = it['date']
        month = f"{FULL_MONTHS[d.month - 1]} {d.year}" if d else 'No date'
        if current is None or current['month'] != month:
            current = {'month': month, 'count': 0, 'images': 0, 'size': 0,
                       'items': []}
            groups.append(current)
        current['count'] += 1
        current['images'] += it.get('images') or 0
        current['size'] += it.get('size') or 0
        current['items'].append(it)
    return groups


def split_days(days, weights, unit=0.5):
    """ Split the days of one booking between projects, in units of
    `unit` days, so the shares always add up to the booking days.

    Args:
        days: days of the booking.
        weights: dict {project_id: weight}, e.g. number of sessions of
            each project in the booking.
    Returns:
        dict {project_id: days}. Each project gets at least one unit if
        there are enough units for all, the rest is split by weight; with
        more projects than units some get 0 (largest weights first, then
        lower ids).
    """
    total = round(days / unit)
    wsum = sum(weights.values())
    if not weights or total <= 0 or wsum <= 0:
        return {pid: 0 for pid in weights}
    base = 1 if total >= len(weights) else 0
    rest = total - base * len(weights)
    exact = {pid: base + rest * w / wsum for pid, w in weights.items()}
    units = {pid: int(x) for pid, x in exact.items()}
    left = total - sum(units.values())
    # Largest remainders get the units left
    order = sorted(weights, key=lambda pid: (-(exact[pid] - units[pid]),
                                             -weights[pid], pid))
    for pid in order[:left]:
        units[pid] += 1
    return {pid: u * unit for pid, u in units.items()}
