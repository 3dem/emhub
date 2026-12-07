#!/usr/bin/env python
# **************************************************************************
# *
# * Authors:     J.M. De la Rosa Trevin
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 2 of the License, or
# * (at your option) any later version.
# *
# * This program is distributed in the hope that it will be useful,
# * but WITHOUT ANY WARRANTY; without even the implied warranty of
# * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# * GNU General Public License for more details.
# *
# *  All comments concerning this program package may be sent to the
# *  e-mail address 'delarosatrevin@gmail.com'
# *
# **************************************************************************

"""
Remove booking slots (type='slot') of some resources in a given week.

By default it only lists the slots that would be removed; pass --delete
to actually delete them. Each slot is deleted individually (modify_all=no),
so other bookings of the same repeating series are kept.

Example:
    python 20261204_remove_slots.py                 # dry run
    python 20261204_remove_slots.py --delete
    python 20261204_remove_slots.py --start 2026-12-20 --days 7 \
        --resources Krios01 Arctica01 --delete
"""

import argparse
from datetime import datetime, timedelta

from emhub.client import open_client
from emhub.utils import datetime_from_isoformat


def local(dtStr):
    """ Convert UTC iso string from EMhub to a naive local datetime. """
    return datetime_from_isoformat(dtStr).astimezone().replace(tzinfo=None)


def main():
    p = argparse.ArgumentParser(prog='remove-slots')
    p.add_argument('--start', default='2026-12-20',
                   help="First day of the week (YYYY-MM-DD, local time)")
    p.add_argument('--days', type=int, default=7)
    p.add_argument('--resources', nargs='+',
                   default=['Krios01', 'Arctica01'])
    p.add_argument('--delete', action='store_true',
                   help="Actually delete the slots (default: dry run)")
    args = p.parse_args()

    start = datetime.strptime(args.start, '%Y-%m-%d')
    end = start + timedelta(days=args.days)  # exclusive
    names = {n.lower() for n in args.resources}

    with open_client() as dc:
        resources = dc.request('get_resources',
                               jsonData={'attrs': ['id', 'name']}).json()
        rmap = {r['id']: r['name'] for r in resources
                if r['name'].lower() in names}
        missing = names - {n.lower() for n in rmap.values()}
        if missing:
            raise Exception(f"Unknown resources: {', '.join(missing)}")

        bookings = dc.request('get_bookings_range', jsonData={
            'start': start.strftime('%Y-%m-%d'),
            'end': (end - timedelta(days=1)).strftime('%Y-%m-%d'),
            'func': 'to_json'}).json()

        slots = []
        for b in bookings:
            bStart = local(b['start'])
            if (b['type'] == 'slot' and b['resource_id'] in rmap
                    and start <= bStart < end):
                slots.append((bStart, b))

        print(f"Slots from {start:%Y-%m-%d} to "
              f"{end - timedelta(days=1):%Y-%m-%d} on "
              f"{', '.join(rmap.values())}: {len(slots)}")

        for bStart, b in sorted(slots, key=lambda x: (x[1]['resource_id'], x[0])):
            print(f"  {b['id']:>6}  {rmap[b['resource_id']]:<10} "
                  f"{bStart:%a %Y-%m-%d %H:%M} -> "
                  f"{local(b['end']):%a %Y-%m-%d %H:%M}  "
                  f"{b.get('title', '')}")

        if not args.delete:
            print("\nDry run, use --delete to remove these slots.")
            return

        for _, b in slots:
            r = dc.request('delete_booking', jsonData={
                'attrs': {'id': b['id'], 'modify_all': 'no'}}).json()
            if 'error' in r:
                print(f"  ERROR deleting {b['id']}: {r['error']}")
            else:
                print(f"  Deleted {b['id']}")


if __name__ == '__main__':
    main()
