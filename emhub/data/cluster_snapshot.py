#!/usr/bin/env python
# **************************************************************************
# *
# * Authors:     J.M. De la Rosa Trevin (delarosatrevin@gmail.com)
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
Store a snapshot of the cluster usage (the same data of the Cluster pages)
in the cluster usage database of the instance (emhub-cluster.sqlite, next
to emhub.sqlite), for statistics and reports.

Run it periodically, e.g. every 10 minutes from cron on the EMhub server:

  */10 * * * * EMHUB_INSTANCE=/usr/local/emhub/instances/stjude_cryoem \\
      python -m emhub.data.cluster_snapshot >> /var/log/emhub-cluster.log 2>&1

Each sample accounts for the time since the data of the previous sample
(the modification time of the newest data file), at most --max-gap
seconds, so a stopped data writer or collector does not inflate the
usage. Data that has not changed since the last sample is skipped.

Examples::

  python -m emhub.data.cluster_snapshot                 # all clusters
  python -m emhub.data.cluster_snapshot -c cryoem_LSF   # only one
  python -m emhub.data.cluster_snapshot --dry-run       # print, no store
  python -m emhub.data.cluster_snapshot --summary 7     # last 7 days
"""

import os
import sys
import argparse
import datetime as dt

from emhub.data.data_cluster import DataCluster, cluster_db_path
from emhub.data.content.dc_cluster import cluster_snapshot, lab_resolver


# Seconds accounted for by the first sample of a cluster
FIRST_SECONDS = 600
# Maximum seconds accounted for by a sample
MAX_GAP = 1800


def take_snapshot(dbc, cluster, queuesConf, lab_for=None,
                  max_gap=MAX_GAP, first_seconds=FIRST_SECONDS,
                  dry_run=False):
    """ Take a snapshot of a cluster and store it (unless dry_run).

    Returns: (status, snapshot, seconds), status is 'stored', 'dry-run',
        'unchanged' (data not newer than the last sample) or 'no data'.
    """
    snap = cluster_snapshot(queuesConf, lab_for)
    if snap is None:
        return 'no data', None, 0

    last = dbc.last_sample(cluster) if dbc else None
    if last is None:
        seconds = first_seconds
    else:
        delta = (snap['data_time'] - last.data_time).total_seconds()
        if delta < 1:
            return 'unchanged', snap, 0
        seconds = min(delta, max_gap)

    if dry_run:
        return 'dry-run', snap, seconds

    dbc.add_sample(cluster, snap['data_time'], seconds,
                   snap['usage'], snap['capacity'])
    return 'stored', snap, seconds


def _print_snapshot(snap):
    print(f"  {'group':<14} {'nodes':>5} {'down':>4} {'cores':>11} "
          f"{'GPUs':>9} {'jobs':>5} {'pend':>5}")
    for c in snap['capacity']:
        print(f"  {c['group']:<14} {c['nodes']:>5} {c['nodes_down']:>4} "
              f"{c['cores_used']:>5}/{c['cores_total']:<5} "
              f"{c['gpus_used']:>4}/{c['gpus_total']:<4} {c['jobs']:>5} "
              f"{'' if c['pending'] is None else c['pending']:>5}")
    print(f"  {len(snap['usage'])} account/queue rows, "
          f"{len({u['account'] for u in snap['usage']})} accounts, "
          f"{len({u['lab'] for u in snap['usage']})} labs")


def _print_summary(dbc, cluster, days):
    end = dt.datetime.now().astimezone()
    start = end - dt.timedelta(days=days)
    hours = dbc.total_hours(cluster, start, end)
    n = len(dbc.get_samples(cluster, start, end))
    print(f"  last {days} days: {n} samples, {hours:.1f} hours")
    for c in dbc.capacity_totals(cluster, start, end):
        print(f"  {c['group']:<14} GPUs {c['gpus_pct']:>5}% "
              f"({c['gpus_hours_used']:.0f} of {c['gpus_hours_total']:.0f} h) "
              f"· cores {c['cores_pct']:>5}%")
    print(f"  {'lab':<28} {'GPU-h':>9} {'core-h':>10} {'jobs':>6} {'pend':>6}")
    for r in dbc.usage_totals(cluster, start, end, by='lab'):
        print(f"  {r['lab'][:28]:<28} {r['gpu_hours']:>9.1f} "
              f"{r['core_hours']:>10.1f} {r['jobs_avg']:>6.1f} "
              f"{r['pending_avg']:>6.1f}")


def main(argv=None):
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--instance', '-i', default=os.environ.get('EMHUB_INSTANCE'),
                   help="EMhub instance folder (default: $EMHUB_INSTANCE)")
    p.add_argument('--cluster', '-c', action='append',
                   help="Cluster name in config:queues (default: all)")
    p.add_argument('--max-gap', type=int, default=MAX_GAP,
                   help=f"Maximum seconds per sample (default: {MAX_GAP})")
    p.add_argument('--dry-run', '-n', action='store_true',
                   help="Print the snapshot without storing it")
    p.add_argument('--summary', type=int, metavar='DAYS',
                   help="Print the stored usage of the last DAYS days")
    args = p.parse_args(argv)

    if not args.instance or not os.path.isdir(args.instance):
        p.error(f"Instance folder not found: {args.instance}")

    from emhub.data.data_manager import DataManager
    dbPath = os.path.join(args.instance, 'emhub.sqlite')
    dm = DataManager(args.instance, create=False)
    clusterPath = cluster_db_path(dbPath)
    dbc = (DataCluster(clusterPath)
           if not args.dry_run or os.path.exists(clusterPath) else None)

    queuesConfig = dm.get_config('queues')
    names = args.cluster or list(queuesConfig)
    lab_for = lab_resolver(dm)
    now = dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    status = 0

    for name in names:
        if name not in queuesConfig:
            print(f"{now} {name}: not in config:queues", file=sys.stderr)
            status = 1
            continue
        if args.summary:
            print(f"{name}:")
            if dbc:
                _print_summary(dbc, name, args.summary)
            continue
        try:
            result, snap, seconds = take_snapshot(
                dbc, name, queuesConfig[name], lab_for,
                max_gap=args.max_gap, dry_run=args.dry_run)
        except Exception as e:
            print(f"{now} {name}: ERROR {e}", file=sys.stderr)
            status = 1
            continue
        when = snap['data_time'].strftime('%Y-%m-%d %H:%M:%S') if snap else '-'
        print(f"{now} {name}: {result} (data {when}, {seconds:.0f} s)")
        if args.dry_run and snap:
            _print_snapshot(snap)

    return status


if __name__ == '__main__':
    sys.exit(main())
