# **************************************************************************
# *
# * Authors:     J.M. De la Rosa Trevin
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
# **************************************************************************
"""
List, create or remove booking slots (bookings of type 'slot') of some
resources in a date range, used by 'emh-client slot'.

Dates and hours are in the local time of the facility: EMHUB_TIMEZONE
(e.g. 'America/Chicago') or --timezone, otherwise the time zone of this
machine. EMhub stores and returns dates in UTC.

The range is FROM [TO] (both included):
  - FROM is a date (YYYY-MM-DD) or '+N', the week (Monday to Sunday)
    N weeks after the current one ('+0' is this week).
  - TO defaults to FROM for a date, or to the Sunday of the '+N' week.

Creating: one slot per day and --hours interval (--weekend-hours on Sat and
Sun, if given). Without --hours, the hours of each resource are read from
the 'slots' key of config:resources (one list of [start, end] ranges per
day, from Monday, the same used by the Create slots dialog), and without
--resources all resources with slots there are used. A slot is not created
when it overlaps any event of that resource (another slot, booking,
downtime...), so running it twice creates nothing new.

Removing: only events of type 'slot' that start in the range are deleted,
one by one (other slots of a repeating series are kept).

Examples:
    emh-client slot +2 --resources Krios01                     # list
    emh-client slot +2 --create --dry          # hours from config:resources
    emh-client slot +2 --create --resources Krios01 \\
        --hours 10:00-17:00 17:30-23:59 --weekend-hours 10:00-23:59 --dry
    emh-client slot 2026-12-24 2027-01-01 --remove --resources Krios01
"""

import os
import argparse
from datetime import datetime, date, timedelta, timezone

from emhub.utils import datetime_from_isoformat
from .data_client import open_client


def log(msg=''):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


class TimeZone:
    """ Convert between the facility local time and UTC. """
    def __init__(self, name=None):
        name = name or os.environ.get('EMHUB_TIMEZONE')
        self.tz = None  # None: the time zone of this machine
        if name:
            from zoneinfo import ZoneInfo
            self.tz = ZoneInfo(name)

    def to_utc(self, localDt):
        """ Naive local datetime -> aware UTC datetime. """
        if self.tz is None:
            return localDt.astimezone(timezone.utc)
        return localDt.replace(tzinfo=self.tz).astimezone(timezone.utc)

    def to_local(self, utcDt):
        """ Aware UTC datetime -> naive local datetime. """
        return utcDt.astimezone(self.tz).replace(tzinfo=None)


def parse_date(dateStr):
    return datetime.strptime(dateStr, '%Y-%m-%d').date()


def parse_range(fromStr, toStr=None, today=None):
    """ Return the (first, last) days of the FROM [TO] range. """
    if fromStr.startswith('+'):
        today = today or date.today()
        first = (today - timedelta(days=today.weekday())
                 + timedelta(weeks=int(fromStr[1:])))
        last = first + timedelta(days=6)
    else:
        first = last = parse_date(fromStr)
    if toStr:
        last = parse_date(toStr)
    if last < first:
        raise ValueError(f"End date {last} is before start date {first}")
    return first, last


def parse_hours(intervals):
    """ ['10:00-17:00', ...] -> [(time(10, 0), time(17, 0)), ...] """
    result = []
    for interval in intervals or []:
        try:
            s, e = interval.split('-')
            s, e = [datetime.strptime(t, '%H:%M').time() for t in (s, e)]
        except ValueError:
            raise ValueError(f"Invalid hours '{interval}', expected HH:MM-HH:MM")
        if e <= s:
            raise ValueError(f"Invalid hours '{interval}', end before start")
        result.append((s, e))
    return result


def parse_config_slots(config):
    """ Parse the 'slots' of config:resources:
    {name: [[[start, end], ...] per day from Monday]} ->
    {name: [[(time, time), ...] per day]} """
    result = {}
    for name, days in (config.get('slots') or {}).items():
        try:
            result[name] = [parse_hours([f'{s}-{e}' for s, e in ranges])
                            for ranges in days or []]
        except ValueError as e:
            raise ValueError(f"config:resources slots of {name}: {e}")
    return result


def fetch_config_slots(dc):
    """ Slots per day of each resource from config:resources. """
    r = dc.request('get_config', jsonData={'attrs': {'config': 'resources'}})
    r.raise_for_status()
    return parse_config_slots(r.json().get('config') or {})


def error_msg(r):
    """ Server errors carry the traceback, keep the message only. """
    return str(r['error']).split('Traceback:')[0].strip()


class SlotManager:
    def __init__(self, dc, resources=None, tz=None, dry=False):
        """
        Args:
            dc: logged in DataClient
            resources: list of resource names or ids, None for all
            tz: TimeZone of the input/output dates
            dry: if True, only show what would be created/removed
        """
        self.dc = dc
        self.tz = tz or TimeZone()
        self.dry = dry
        allResources = self._request('get_resources',
                                     {'attrs': ['id', 'name']})
        self.rnames = {}  # {id: name} of the selected resources
        lookup = {}
        for r in allResources:
            lookup[str(r['id'])] = r
            lookup[r['name'].lower()] = r
        if resources:
            missing = []
            for key in resources:
                r = lookup.get(str(key).lower())
                if r is None:
                    missing.append(str(key))
                else:
                    self.rnames[r['id']] = r['name']
            if missing:
                raise ValueError(f"Unknown resources: {', '.join(missing)}")
        else:
            self.rnames = {r['id']: r['name'] for r in allResources}

    def _request(self, method, jsonData):
        r = self.dc.request(method, jsonData=jsonData)
        r.raise_for_status()
        return r.json()

    def schedule_from_hours(self, hours, weekendHours=None):
        """ {resource_id: [ranges per day from Monday]} with the same
        hours for all resources. """
        week = [hours] * 5 + [weekendHours or hours] * 2
        return {rid: week for rid in self.rnames}

    def schedule_from_config(self, configSlots):
        """ {resource_id: [ranges per day from Monday]} from the
        config:resources slots, resources without slots are not included. """
        byName = {n.lower(): days for n, days in configSlots.items()}
        schedule = {}
        for rid, name in self.rnames.items():
            days = byName.get(name.lower())
            if any(days or []):
                schedule[rid] = days
            else:
                log(f"WARNING: no slots in config:resources for {name}")
        return schedule

    def _events(self, first, last):
        """ Events of the selected resources, with a margin of one day. """
        events = self._request('get_bookings_range', {
            'start': (first - timedelta(days=1)).strftime('%Y-%m-%d'),
            'end': (last + timedelta(days=1)).strftime('%Y-%m-%d'),
            'func': 'to_json'})
        return [b for b in events if b['resource_id'] in self.rnames]

    def _local(self, isoStr):
        return self.tz.to_local(datetime_from_isoformat(isoStr))

    def _slot_str(self, rid, lStart, lEnd):
        end = f"{lEnd:%H:%M}" if lEnd.date() == lStart.date() else \
            f"{lEnd:%a %Y-%m-%d %H:%M}"
        return f"{self.rnames[rid]:<12} {lStart:%a %Y-%m-%d %H:%M}-{end}"

    def get_slots(self, first, last):
        """ Return a sorted list of (resource_id, local_start, local_end, slot)
        of the slots that start between the first and last days. """
        slots = []
        for b in self._events(first, last):
            lStart = self._local(b['start'])
            if b['type'] == 'slot' and first <= lStart.date() <= last:
                slots.append((b['resource_id'], lStart,
                              self._local(b['end']), b))
        return sorted(slots, key=lambda s: (self.rnames[s[0]], s[1]))

    def list(self, first, last):
        slots = self.get_slots(first, last)
        for rid, lStart, lEnd, b in slots:
            apps = ', '.join((b.get('slot_auth') or {}).get('applications', []))
            log(f"  {b['id']:>7}  {self._slot_str(rid, lStart, lEnd)}  "
                f"{apps}".rstrip())
        log(f"Done: {len(slots)} slots.")
        return 0

    def remove(self, first, last):
        removed = errors = 0
        for rid, lStart, lEnd, b in self.get_slots(first, last):
            slotStr = f"{self._slot_str(rid, lStart, lEnd)}  slot {b['id']}"
            if self.dry:
                log(f"  REMOVE {slotStr}  (dry run)")
                removed += 1
                continue
            try:
                r = self.dc.request('delete_booking', jsonData={
                    'attrs': {'id': b['id'], 'modify_all': 'no'}}).json()
            except Exception as e:
                r = {'error': str(e)}
            if 'error' in r:
                log(f"  ERROR  {slotStr}  {error_msg(r)}")
                errors += 1
            else:
                log(f"  REMOVE {slotStr}")
                removed += 1

        verb = 'to remove' if self.dry else 'removed'
        log(f"Done: {removed} {verb}, {errors} errors.")
        return 1 if errors else 0

    def planned(self, first, last, schedule, skip=()):
        """ Yield (resource_id, local_start, local_end) of each slot.
        schedule: {resource_id: [ranges per day from Monday]}, days after
        the end of a resource list have no slots. """
        day = first
        while day <= last:
            if day not in skip:
                wd = day.weekday()
                for rid in sorted(schedule, key=self.rnames.get):
                    days = schedule[rid]
                    for s, e in (days[wd] if wd < len(days) else []):
                        yield (rid, datetime.combine(day, s),
                               datetime.combine(day, e))
            day += timedelta(days=1)

    def create(self, first, last, schedule, skip=(),
               applications=('any',), users=()):
        """ Create the slots, schedule as in planned(). """
        existing = {}
        for b in self._events(first, last):
            existing.setdefault(b['resource_id'], []).append(
                (datetime_from_isoformat(b['start']),
                 datetime_from_isoformat(b['end']), b))

        slotAuth = {'applications': list(applications), 'users': list(users)}
        created = skipped = errors = 0

        for rid, lStart, lEnd in self.planned(first, last, schedule, skip):
            start, end = self.tz.to_utc(lStart), self.tz.to_utc(lEnd)
            slotStr = self._slot_str(rid, lStart, lEnd)

            overlap = [b for s, e, b in existing.get(rid, [])
                       if s < end and start < e]
            if overlap:
                b = overlap[0]
                bStart, bEnd = self._local(b['start']), self._local(b['end'])
                log(f"  SKIP   {slotStr}  overlaps {b['type']} {b['id']} "
                    f"({bStart:%a %m-%d %H:%M} -> {bEnd:%a %m-%d %H:%M}) "
                    f"{b.get('title') or ''}".rstrip())
                skipped += 1
                continue

            if self.dry:
                log(f"  CREATE {slotStr}  (dry run)")
                created += 1
                continue

            attrs = {
                'resource_id': rid,
                'type': 'slot',
                'title': '',
                'start': start.isoformat().replace('+00:00', 'Z'),
                'end': end.isoformat().replace('+00:00', 'Z'),
                'slot_auth': slotAuth,
                'repeat_value': 'no',
            }
            try:
                r = self.dc.request('create_booking',
                                    jsonData={'attrs': attrs}).json()
            except Exception as e:
                r = {'error': str(e)}
            if 'error' in r:
                log(f"  ERROR  {slotStr}  {error_msg(r)}")
                errors += 1
            else:
                bid = r['bookings_created'][0]['id']
                log(f"  CREATE {slotStr}  -> booking {bid}")
                created += 1
                existing.setdefault(rid, []).append(
                    (start, end, {'id': bid, 'type': 'slot',
                                  'start': attrs['start'],
                                  'end': attrs['end']}))

        verb = 'to create' if self.dry else 'created'
        log(f"Done: {created} {verb}, {skipped} skipped, {errors} errors.")
        return 1 if errors else 0


def add_slot_parser(subparsers):
    """ Add the 'slot' subcommand to the emh-client parser. """
    p = subparsers.add_parser(
        'slot',
        help="List, create or remove booking slots of some resources "
             "in a date range.",
        description=__doc__.split('Examples:')[0].strip(),
        epilog='Examples:' + __doc__.split('Examples:')[1].rstrip(),
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('start', metavar='FROM',
                   help="First day (YYYY-MM-DD) or '+N', the week N weeks "
                        "after the current one.")
    p.add_argument('end', metavar='TO', nargs='?',
                   help="Last day, included (default: FROM, or the Sunday "
                        "of the '+N' week).")
    g = p.add_mutually_exclusive_group()
    g.add_argument('--create', '-c', action='store_true',
                   help="Create the slots (hours from --hours or from "
                        "config:resources).")
    g.add_argument('--remove', '-r', action='store_true',
                   help="Remove the slots (requires --resources).")
    p.add_argument('--resources', nargs='+', metavar='RESOURCE',
                   help="Resource names or ids. Default: all when listing, "
                        "the ones with slots in config:resources when "
                        "creating without --hours. Required to remove.")
    p.add_argument('--hours', nargs='+', metavar='HH:MM-HH:MM',
                   help="Daily slot intervals, e.g. 10:00-17:00 17:30-23:59 "
                        "(default: the slots of config:resources).")
    p.add_argument('--weekend-hours', nargs='+', metavar='HH:MM-HH:MM',
                   help="Intervals for Saturday and Sunday (default: --hours).")
    p.add_argument('--skip', nargs='+', default=[], metavar='YYYY-MM-DD',
                   help="Days without slots when creating (e.g. holidays).")
    p.add_argument('--applications', nargs='+', default=['any'],
                   metavar='CODE',
                   help="Applications allowed to book the created slots "
                        "(default: any).")
    p.add_argument('--users', nargs='+', default=[], type=int,
                   metavar='USER_ID',
                   help="Users allowed to book the created slots.")
    p.add_argument('--dry', action='store_true',
                   help="Only show what would be created/removed.")
    p.add_argument('--timezone', metavar='TZ',
                   help="Time zone of the dates (default: EMHUB_TIMEZONE or "
                        "the time zone of this machine).")
    return p


def process_slots(args, parser=None):
    """ Run 'emh-client slot', return the exit code. """
    def error(msg):
        if parser is not None:
            parser.error(msg)
        raise ValueError(msg)

    try:
        first, last = parse_range(args.start, args.end)
        hours = parse_hours(args.hours)
        weekendHours = parse_hours(args.weekend_hours)
        skip = {parse_date(d) for d in args.skip}
    except ValueError as e:
        return error(str(e))

    if args.remove and not args.resources:
        return error("--resources is required to remove slots")
    if weekendHours and not hours:
        return error("--weekend-hours requires --hours")
    if not args.create and (hours or weekendHours or args.skip):
        return error("--hours/--weekend-hours/--skip only apply with --create")

    tz = TimeZone(args.timezone)
    action = 'Creating' if args.create else 'Removing' if args.remove \
        else 'Listing'
    with open_client() as dc:
        resources = args.resources
        configSlots = None
        if args.create and not hours:
            try:
                configSlots = fetch_config_slots(dc)
            except ValueError as e:
                log(f"ERROR: {e}")
                return 1
            if not resources:
                resources = [n for n, days in configSlots.items() if any(days)]
                if not resources:
                    log("ERROR: no slots in config:resources, use --hours")
                    return 1
        try:
            sm = SlotManager(dc, resources, tz=tz, dry=args.dry)
        except ValueError as e:
            log(f"ERROR: {e}")
            return 1
        log(f"{'DRY RUN: ' if args.dry else ''}{action} slots of "
            f"{', '.join(sm.rnames.values()) if resources else 'all resources'} "
            f"from {first:%a %Y-%m-%d} to {last:%a %Y-%m-%d}")
        if args.create:
            if configSlots is not None:
                log("Hours from config:resources slots")
                schedule = sm.schedule_from_config(configSlots)
            else:
                schedule = sm.schedule_from_hours(hours, weekendHours)
            if skip:
                log(f"Skipping days: {', '.join(sorted(map(str, skip)))}")
            return sm.create(first, last, schedule, skip,
                             args.applications, args.users)
        if args.remove:
            return sm.remove(first, last)
        return sm.list(first, last)
