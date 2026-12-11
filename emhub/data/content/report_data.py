"""
Helpers for the Data Generation report: data (decimal TB) and images of
the sessions over time (days, months or years) and per instrument, the
sizes of the sessions and the SPA / tomography split.

Session items are dicts with at least 'date' (local datetime), 'rid',
'size' (bytes), 'images' and 'kind' (see session_kind).
"""

import datetime as dt
import hashlib
import math
from collections import OrderedDict

from .project_activity import MONTHS
from .report_sessions import month_keys, label_every

# Decimal units: 1 TB = 10^12 bytes (emtools Pretty.size uses 1024^4)
TB = 10 ** 12
TIB = 1024 ** 4

# Sessions with more images than this are data collections (as in the
# Sessions Overview); the others are atlases, screening or tests
MIN_IMAGES = 100

# Instrument colours of the charts (categorical palette, validated for
# colour-blind readers in this order); an instrument keeps its colour
# whatever is selected. Past these, the resource colour is used.
CHART_COLORS = ['#257de0', '#f47230', '#00b894', '#f2a600',
                '#ee7fac', '#008a17', '#6a4ce2', '#ec4647']

# Upper edges (TB) of the session size bins; a last open bin follows
SIZE_BINS_TB = [0.5, 1, 2, 4, 8, 16]

GRANULARITIES = ['day', 'month', 'year']
MAX_DAYS = 92       # the day view only up to this many days
MAX_MONTHS = 60     # the month view only up to this many months

KINDS = OrderedDict([
    ('spa', 'SPA'),
    ('tomo', 'Tomography'),
    ('other', 'No data collection'),
])


def decimal_size(n):
    """ Bytes as decimal units: '31.0 TB', '1,234 TB', '245 GB', '12 MB'. """
    n = n or 0
    if n >= TB:
        v = n / TB
        return f"{v:,.0f} TB" if v >= 100 else f"{v:.1f} TB"
    if n >= 10 ** 9:
        v = n / 10 ** 9
        return f"{v:.0f} GB" if v >= 10 else f"{v:.1f} GB"
    if n >= 10 ** 6:
        return f"{n / 10 ** 6:.0f} MB"
    return '0' if n == 0 else '<1 MB'


def short_number(n):
    """ 7098683 -> '7.10 M', 72241 -> '72.2 k', 950 -> '950'. """
    n = n or 0
    if n >= 10 ** 6:
        return f"{n / 10 ** 6:.2f} M"
    if n >= 10 ** 4:
        return f"{n / 1000:.0f} k"
    if n >= 1000:
        return f"{n / 1000:.1f} k"
    return f"{n:,}"


def session_kind(files, images):
    """ 'other' without a data collection (images <= MIN_IMAGES), 'tomo'
    when there are .mdoc files (as the OTF does), else 'spa'. """
    if (images or 0) <= MIN_IMAGES:
        return 'other'
    if any(ext.lower() == '.mdoc' for ext in (files or {})):
        return 'tomo'
    return 'spa'


def chart_colors(resource_ids, resources_dict=None):
    """ {rid: colour}: CHART_COLORS in the order of `resource_ids` (all the
    instruments of the report, so a colour does not change with the
    selection), then the resource colour. """
    colors = {}
    for i, rid in enumerate(resource_ids):
        if i < len(CHART_COLORS):
            colors[rid] = CHART_COLORS[i]
        else:
            r = (resources_dict or {}).get(rid) or {}
            colors[rid] = r.get('color', '#9a9db5')
    return colors


# Colours of the labs without a colour in config:reports 'groups_colors',
# picked from a stable hash of the lab, so a lab keeps its colour in every
# report whatever the period or the other labs. Medium tones: no near-white
# colours, and none close to the gray of 'Others'.
LAB_COLORS = ['#1f77b4', '#ff7f0e', '#2ca02c', '#d62728', '#9467bd',
              '#8c564b', '#e377c2', '#17becf', '#bcbd22', '#393b79',
              '#637939', '#8c6d31', '#843c39', '#7b4173', '#3182bd',
              '#e6550d', '#31a354', '#756bb1', '#c51b8a', '#2b8cbe']
OTHERS_COLOR = '#c2c4d2'  # labs grouped as 'Others'


def hash_color(key):
    """ LAB_COLORS colour of `key` from a stable hash (the same in every
    process, unlike hash()). """
    h = hashlib.md5(str(key).lower().encode('utf-8')).digest()
    return LAB_COLORS[int.from_bytes(h[:4], 'big') % len(LAB_COLORS)]


class LabColors:
    """ Fixed colour of each lab in the reports.

    A PI lab gets the colour of its group (config:sessions 'groups', email
    -> group) in config:reports 'groups_colors', else a colour from the hash
    of its group (or of the PI email without group). The PIs of a center
    (config:sessions 'centers', email -> center) are a single lab, with the
    colour of the first of its PIs (by email) with a group colour, else the
    hash of that first PI group, else the hash of the center. Other names
    (e.g. cluster accounts not mapped to a PI) get the hash colour.
    """
    def __init__(self, groups_colors=None, groups=None, centers=None,
                 pi_names=None):
        """
        Args:
            groups_colors: {group: colour} (config:reports 'groups_colors')
            groups: {PI email: group} (config:sessions 'groups')
            centers: {PI email: center} (config:sessions 'centers')
            pi_names: {PI name: PI email}, for by_name (lab names in the
                cluster usage database)
        """
        self._groupsColors = groups_colors or {}
        self._groups = {k.lower(): v for k, v in (groups or {}).items()}
        self._centers = {k.lower(): v for k, v in (centers or {}).items()}
        self._names = {k: (v or '').lower()
                       for k, v in (pi_names or {}).items()}
        self._centerColors = {}

    def _group_color(self, email):
        """ Configured colour of the group of `email`, or None. """
        return self._groupsColors.get(self._groups.get(email))

    def pi(self, email):
        """ Colour of the lab of the PI with this email (its center if the
        PI is in one). """
        email = (email or '').lower()
        if center := self._centers.get(email):
            return self.center(center)
        group = self._groups.get(email)
        return self._groupsColors.get(group) or hash_color(group or email)

    def center(self, name):
        """ Colour of the center `name`. """
        if name not in self._centerColors:
            emails = sorted(e for e, c in self._centers.items() if c == name)
            color = next((c for c in map(self._group_color, emails) if c),
                         None)
            if color is None:
                group = next((self._groups[e] for e in emails
                              if e in self._groups), None)
                color = hash_color(group or f'center:{name}')
            self._centerColors[name] = color
        return self._centerColors[name]

    def by_name(self, name):
        """ Colour of a lab by its name: a center, a PI name (pi_names) or
        another name (hash colour). 'Others' is gray. """
        if name == 'Others':
            return OTHERS_COLOR
        if name in self._centers.values():
            return self.center(name)
        if name in self._names:
            return self.pi(self._names[name])
        return hash_color(name)


def lab_colors(dm):
    """ LabColors from the EMhub config and the PI users. """
    sessions = dm.get_config('sessions')
    piNames = {u.name: u.email for u in dm.get_users() if u.is_pi}
    return LabColors(
        groups_colors=dm.get_config('reports').get('groups_colors'),
        groups=sessions.get('groups'), centers=sessions.get('centers'),
        pi_names=piNames)


def _n_months(start, end):
    return (end.year - start.year) * 12 + end.month - start.month + 1


def granularities(start, end):
    """ Time steps available for the period from `start` to `end` (dates):
    the default one and the allowed ones, as (default, [allowed]).
    Days up to two months, months up to two years, else years. """
    days = (end - start).days + 1
    allowed = [g for g, ok in [('day', days <= MAX_DAYS),
                               ('month', _n_months(start, end) <= MAX_MONTHS),
                               ('year', True)] if ok]
    if days <= 62:
        default = 'day'
    elif days <= 731:
        default = 'month'
    else:
        default = 'year'
    return default, allowed


def bucket_key(date, gran):
    """ Key of the time step of a date: 'YYYY-MM-DD', 'YYYY-MM' or 'YYYY'. """
    if gran == 'day':
        return date.strftime('%Y-%m-%d')
    if gran == 'month':
        return date.strftime('%Y-%m')
    return str(date.year)


def time_buckets(start, end, gran):
    """ Time steps from `start` to `end` (dates, both included) as a list
    of {'key', 'label', 'show_label'}: every step, so empty ones show. """
    if gran == 'day':
        buckets = []
        d = start
        while d <= end:
            label = f"{MONTHS[d.month - 1]} {d.day}" if d.day == 1 or d == start else str(d.day)
            buckets.append({'key': d.strftime('%Y-%m-%d'), 'label': label})
            d += dt.timedelta(days=1)
        # Days: the first one, the 1st of a month, and every 5 days
        for i, b in enumerate(buckets):
            day = int(b['key'][-2:])
            b['show_label'] = i == 0 or day == 1 or (day % 5 == 0 and day < 30)
        return buckets
    if gran == 'month':
        buckets = [{'key': k, 'label': label} for k, label in month_keys(start, end)]
        every = label_every(len(buckets))
        for i, b in enumerate(buckets):
            b['show_label'] = i % every == 0
        return buckets
    return [{'key': str(y), 'label': str(y), 'show_label': True}
            for y in range(start.year, end.year + 1)]


def _zero():
    return {'size': 0, 'images': 0, 'sessions': 0}


def _add(values, it):
    values['size'] += it['size'] or 0
    values['images'] += it['images'] or 0
    if it['kind'] != 'other':
        values['sessions'] += 1


def aggregate(items, rids, buckets, gran):
    """ Size, images and data sessions of each time step and instrument:
    fills each bucket with 'values' {rid: {'size', 'images', 'sessions'}}
    and 'total'. Returns the buckets. """
    by_key = {}
    for b in buckets:
        b['values'] = {rid: _zero() for rid in rids}
        b['total'] = _zero()
        by_key[b['key']] = b
    for it in items:
        b = by_key.get(bucket_key(it['date'], gran))
        if b is None or it['rid'] not in b['values']:
            continue
        _add(b['values'][it['rid']], it)
        _add(b['total'], it)
    return buckets


def summary(items):
    """ Totals of the items: size, images, sessions (all), data sessions
    (more than MIN_IMAGES) with their size and images, and the averages of
    the data sessions per session and per image. """
    data = [it for it in items if it['kind'] != 'other']
    size = sum(it['size'] or 0 for it in items)
    data_size = sum(it['size'] or 0 for it in data)
    data_images = sum(it['images'] or 0 for it in data)
    n = len(data)
    return {
        'size': size,
        'images': sum(it['images'] or 0 for it in items),
        'sessions': len(items),
        'data_sessions': n,
        'no_size': sum(1 for it in items if not it['size']),
        'size_per_session': data_size / n if n else 0,
        'images_per_session': data_images / n if n else 0,
        'size_per_image': data_size / data_images if data_images else 0,
    }


# An instrument whose first session is more than these days after the
# start of the period is counted from that session (new instruments)
IN_SERVICE_DAYS = 30


def in_service_since(start, first_date):
    """ First session date of an instrument when it is more than
    IN_SERVICE_DAYS after `start` (a new instrument), else None. """
    if first_date and (first_date - start).days > IN_SERVICE_DAYS:
        return first_date
    return None


def per_day(size, images, start, end, first_date=None, today=None):
    """ Size and images per day over the days from `start` (or
    `first_date`, if later) to `end` (or today, if earlier).
    Returns (size per day, images per day, days). """
    today = today or dt.date.today()
    first = max(start, first_date) if first_date else start
    last = min(end, today)
    days = (last - first).days + 1
    if days <= 0:
        return 0, 0, 0
    return size / days, images / days, days


def size_bins(items):
    """ Data sessions per size (decimal TB) bin: a list of {'label', 'lo',
    'hi', 'count', 'size', 'items'}, the last bin open ('≥16'). """
    edges = [0] + SIZE_BINS_TB
    bins = []
    for i in range(len(SIZE_BINS_TB)):
        lo, hi = edges[i], edges[i + 1]
        label = f"<{hi:g}" if i == 0 else f"{lo:g}–{hi:g}"
        bins.append({'label': label, 'lo': lo, 'hi': hi, 'count': 0, 'size': 0, 'items': []})
    bins.append({'label': f"≥{SIZE_BINS_TB[-1]:g}", 'lo': SIZE_BINS_TB[-1], 'hi': None,
                 'count': 0, 'size': 0, 'items': []})
    for it in items:
        if it['kind'] == 'other':
            continue
        k = size_bin_index(it['size'])
        bins[k]['count'] += 1
        bins[k]['size'] += it['size'] or 0
        bins[k]['items'].append(it)
    return bins


def size_bin_index(size):
    """ Index of the size bin of a session size (bytes). """
    tb = (size or 0) / TB
    return next((i for i, e in enumerate(SIZE_BINS_TB) if tb < e), len(SIZE_BINS_TB))


def kinds(items):
    """ Sessions, images and size of each kind (spa, tomo, other). """
    result = OrderedDict((k, {'key': k, 'label': label, **_zero(), 'count': 0})
                         for k, label in KINDS.items())
    for it in items:
        e = result[it['kind']]
        e['count'] += 1
        e['size'] += it['size'] or 0
        e['images'] += it['images'] or 0
    return list(result.values())


def top_groups(items, key, n=None):
    """ Items grouped by `key(it)` (e.g. the PI), the largest size first:
    list of {'key', 'size', 'images', 'count'}; items with a None key are
    left out. """
    groups = {}
    for it in items:
        k = key(it)
        if k is None:
            continue
        g = groups.setdefault(k, {'key': k, 'size': 0, 'images': 0, 'count': 0})
        g['size'] += it['size'] or 0
        g['images'] += it['images'] or 0
        g['count'] += 1
    result = sorted(groups.values(), key=lambda g: -g['size'])
    return result[:n] if n else result


def nice_max(value, steps=3):
    """ A round axis maximum above `value`, and its ticks:
    (max, [0, ..., max]) with `steps` equal steps of 1, 1.5, 2, 2.5, 3, 4 or 5 x 10^k. """
    if value <= 0:
        return 1, [0, 1]
    raw = value / steps
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 1.5, 2, 2.5, 3, 4, 5, 10):
        step = m * mag
        if step * steps >= value:
            break
    if step == int(step):
        step = int(step)
    ticks = [round(step * i, 10) for i in range(steps + 1)]
    return ticks[-1], ticks


def tick_label(v):
    """ Axis label: 7500000 -> '7.5 M', 25000 -> '25 k', 300 -> '300'. """
    if v >= 10 ** 6:
        return f"{v / 10 ** 6:g} M"
    if v >= 10 ** 4:
        return f"{v / 1000:g} k"
    return f"{v:,}" if v == int(v) else f"{v:g}"


# Sequential blue ramp of the matrix cells (0: no value), light to dark;
# from HEAT_DARK on the text is white
HEAT_RAMP = ['#f4f5fa', '#cce3fd', '#9dc8f7', '#6aabf1', '#338ced',
             '#2370cd', '#1757ac', '#0e3d7e']
HEAT_DARK = 4


def heat_step(value, vmax):
    """ Step of HEAT_RAMP for a value: 0 for no value, else 1 to 7 by
    its fraction of `vmax`. """
    if not value or not vmax:
        return 0
    n = len(HEAT_RAMP) - 1
    return min(n, 1 + int(value / vmax * n))
