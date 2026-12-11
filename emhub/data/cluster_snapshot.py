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

Backfill: the history before the live collection can be rebuilt from the
LSF accounting logs (lsb.acct), with a sample every 10 minutes of the jobs
running (start <= t < end) and pending (submit <= t < start, or < end if
never started), stored with source 'lsb.acct'. Extract the "JOB_FINISH"
records of the cryo-EM queues on the cluster first, from a batch job
(not the login node), e.g.:

  LOGS=/hpcf/lsf/lsf_prod/work/hpcf_research_cluster/logdir
  for f in lsb.acct.13 ... lsb.acct.1 lsb.acct; do
    bsub -q standard -W 150 -J extract_$f "nice -n 19 ionice -c3 cat $LOGS/$f \\
      | LC_ALL=C grep -a '\\"JOB_FINISH\\"' | LC_ALL=C grep -a '\\"cryo' \\
      | awk '\\$13 ~ /^\\"cryo/' | gzip > ~/backfill/$f.cryo.gz"
  done

The usage of each job goes to the layout group of the hosts where it ran
(its cores per host from the repeated exec hosts, its GPUs from the -gpu
num=N/host request). Hosts not in the current layout get a group from
OLD_HOSTS (by host name prefix), or '?<prefix>'. The capacity of the
layout groups is the current one (all nodes, none down); for the other
groups it is estimated per day from the hosts that ran jobs that day.

Examples::

  python -m emhub.data.cluster_snapshot                 # all clusters
  python -m emhub.data.cluster_snapshot -c cryoem_LSF   # only one
  python -m emhub.data.cluster_snapshot --dry-run       # print, no store
  python -m emhub.data.cluster_snapshot --summary 7     # last 7 days

  # Rebuild 2026 into its own file (print what would be stored with -n)
  python -m emhub.data.cluster_snapshot --backfill extracts/*.cryo.gz \\
      --start 2026-01-01 -o emhub-cluster-backfill-2026.sqlite
  python -m emhub.data.cluster_snapshot --summary 365 \\
      -o emhub-cluster-backfill-2026.sqlite
  # Copy it into the instance database, skipping the live snapshots
  python -m emhub.data.cluster_snapshot --merge emhub-cluster-backfill-2026.sqlite
"""

import os
import re
import sys
import csv
import gzip
import bisect
import argparse
import datetime as dt
from collections import defaultdict, Counter

from emhub.data.data_cluster import DataCluster, cluster_db_path
from emhub.data.content.dc_cluster import (cluster_snapshot, lab_resolver,
                                           load_cluster)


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


# =============================================================================
#                     Backfill from the LSF accounting logs
# =============================================================================
BACKFILL_SOURCE = 'lsb.acct'
BACKFILL_STEP = 600
# Hosts no longer in the layout: group by host name prefix, and their
# cores and GPUs per host (the most seen in use at a time if not given)
OLD_HOSTS = {
    'nodecem': {'group': 'V100', 'gpus': 4},  # 4 x Tesla V100 SXM2
    'noderome': {'group': 'CPU (rome)', 'cores': 64, 'gpus': 0},
}
# Prefix of the queues kept from the accounting logs
QUEUE_PREFIX = 'cryo'

# Fields of the JOB_FINISH records (from 0)
F_EVENT, F_END, F_JOBID, F_CORES, F_SUBMIT, F_START = 0, 2, 3, 6, 7, 10
F_USER, F_QUEUE, F_NASKED = 11, 12, 22
# Key of the GPU request (-gpu) in the extra key-value fields
GPU_KEY = '1042'
GPU_RE = re.compile(r'^num=(\d+)(?:/(host|task))?')
# Some records have job scripts longer than the default limit (128 KB)
csv.field_size_limit(16 * 1024 * 1024)


def gpu_request(fields):
    """ The -gpu request string of a record ('num=1/host:mode=...'),
    or '' if the job did not ask for GPUs. """
    for i, f in enumerate(fields[:-1]):
        if f == GPU_KEY and fields[i + 1].startswith('num='):
            return fields[i + 1]
    for f in fields[F_NASKED:]:
        if f.startswith('num='):
            return f
    return ''


def job_alloc(request, hosts):
    """ Cores and GPUs of a job per exec host: [(host, cores, gpus)].
    'hosts' has one entry per slot; the GPUs are N per host (num=N or
    num=N/host) or per slot (num=N/task). """
    m = GPU_RE.match(request or '')
    n = int(m.group(1)) if m else 0
    perTask = bool(m) and m.group(2) == 'task'
    return [(h, c, n * c if perTask else n)
            for h, c in sorted(Counter(hosts).items())]


def parse_line(line):
    """ Job dict from a line of lsb.acct, or None if it is not a
    JOB_FINISH record. Times are epoch seconds, 'start' is 0 if the job
    never ran (then 'alloc' is empty). """
    fields = next(csv.reader([line], delimiter=' ', quotechar='"'))
    if len(fields) <= F_NASKED or fields[F_EVENT] != 'JOB_FINISH':
        return None
    i = F_NASKED + 1 + int(fields[F_NASKED])
    hosts = fields[i + 1:i + 1 + int(fields[i])]
    start = int(fields[F_START])
    request = gpu_request(fields)
    return {
        'account': fields[F_USER],
        'queue': fields[F_QUEUE],
        'cores': int(fields[F_CORES]),
        'submit': int(fields[F_SUBMIT]),
        'start': start,
        'end': int(fields[F_END]),
        'gpu_request': request,
        'alloc': job_alloc(request, hosts) if start else []
    }


def _open(path):
    if path.endswith('.gz'):
        return gzip.open(path, 'rt', encoding='latin-1', newline='')
    return open(path, encoding='latin-1', newline='')


def read_jobs(paths, queue_prefix=QUEUE_PREFIX, stats=None):
    """ Jobs of the queues starting with 'queue_prefix' in lsb.acct
    extracts (plain or gzipped). Records in several files are read once.

    Args:
        stats: dict where 'errors' (lines not parsed) and 'requests'
            (Counter of the GPU requests 'num=N/host') are counted.
    """
    stats = {} if stats is None else stats
    stats.setdefault('errors', 0)
    requests = stats.setdefault('requests', Counter())
    jobs, seen = [], set()
    for path in paths:
        with _open(path) as f:
            for line in f:
                key = hash(line)
                if key in seen:
                    continue
                seen.add(key)
                try:
                    job = parse_line(line)
                except (ValueError, IndexError, csv.Error, StopIteration):
                    stats['errors'] += 1
                    continue
                if job and job['queue'].startswith(queue_prefix):
                    m = GPU_RE.match(job.pop('gpu_request'))
                    requests[m.group(0) if m else '-'] += 1
                    jobs.append(job)
    return jobs


def _prefix(host):
    return host.rstrip('0123456789')


class HostGroups:
    """ Layout group of the hosts and queues of a cluster: the hosts in
    its data files now, then OLD_HOSTS by prefix, else '?<prefix>'. """

    def __init__(self, queuesConf=None, old_hosts=None, layout=None):
        """ layout: [(group, queues, {host: (cores, gpus)})], read from
        the cluster data files if not given. """
        if layout is None:
            groups, jobsJson = load_cluster(queuesConf)[:2]
            layout = [(g.get('label', g.get('id', '')), g.get('queues', []),
                       {n: (jobsJson[n]['max_cores'], jobsJson[n]['max_gpus'])
                        for n in g['nodes']}) for g in groups]
        self.old = OLD_HOSTS if old_hosts is None else old_hosts
        self.layout = [g for g, _, _ in layout]
        self.queues = {q: g for g, queues, _ in layout for q in queues}
        self.hosts = {h: g for g, _, hosts in layout for h in hosts}
        self.capacity = {g: {'nodes': len(hosts),
                             'cores_total': sum(c for c, _ in hosts.values()),
                             'gpus_total': sum(n for _, n in hosts.values())}
                         for g, _, hosts in layout}

    def of_host(self, host):
        if host in self.hosts:
            return self.hosts[host]
        prefix = _prefix(host)
        return self.old.get(prefix, {}).get('group', f'?{prefix}')

    def of_queue(self, queue):
        """ Group of the pending jobs of a queue (they have no host). """
        return self.queues.get(queue, f'?{queue}')

    def spec(self, host, key):
        """ Cores or GPUs of an old host from OLD_HOSTS (None if not set). """
        return self.old.get(_prefix(host), {}).get(key)


def _ceil_index(t, t0, step):
    return -((t0 - t) // step)


def sample_usage(jobs, hg, t0, n, step=BACKFILL_STEP):
    """ Usage at the times t0 + k * step (k < n), per account, queue and
    group, and the cores and GPUs in use on each host not in the layout.

    Returns: (counts, hostUse)
        counts: n dicts {(account, queue, group): [jobs, pending, cores, gpus]}
        hostUse: {host: [days with jobs (index from t0), max cores, max gpus]}
    """
    counts = [defaultdict(lambda: [0, 0, 0, 0]) for _ in range(n)]
    oldUse = [defaultdict(lambda: [0, 0]) for _ in range(n)]
    hostUse = {}

    def _range(a, b):
        return (max(_ceil_index(a, t0, step), 0),
                min(_ceil_index(b, t0, step), n))

    perDay = 86400 // step
    for j in jobs:
        start, end = j['start'], j['end']
        k0, k1 = _range(j['submit'], start or end)
        if k1 > k0:
            pkey = (j['account'], j['queue'], hg.of_queue(j['queue']))
            for k in range(k0, k1):
                counts[k][pkey][1] += 1
        if not start or end <= start:
            continue
        k0, k1 = _range(start, end)
        if k1 <= k0:
            continue
        byGroup = defaultdict(lambda: [0, 0])
        for host, cores, gpus in j['alloc']:
            group = hg.of_host(host)
            byGroup[group][0] += cores
            byGroup[group][1] += gpus
            if host not in hg.hosts:
                use = hostUse.setdefault(host, [set(), 0, 0])
                use[0].update(range(k0 // perDay, (k1 - 1) // perDay + 1))
                for k in range(k0, k1):
                    oldUse[k][host][0] += cores
                    oldUse[k][host][1] += gpus
        for group, (cores, gpus) in byGroup.items():
            key = (j['account'], j['queue'], group)
            for k in range(k0, k1):
                row = counts[k][key]
                row[0] += 1
                row[2] += cores
                row[3] += gpus

    for sample in oldUse:
        for host, (cores, gpus) in sample.items():
            use = hostUse[host]
            use[1] = max(use[1], cores)
            use[2] = max(use[2], gpus)
    return counts, hostUse


def old_capacity(hg, hostUse, step=BACKFILL_STEP):
    """ Capacity of the groups not in the layout per day (index from the
    first sample): {day: {group: {'nodes', 'cores_total', 'gpus_total'}}}
    from the hosts with jobs that day, with their cores and GPUs from
    OLD_HOSTS or the most seen in use at a time. """
    days = defaultdict(lambda: defaultdict(
        lambda: {'nodes': 0, 'cores_total': 0, 'gpus_total': 0}))
    for host, (hostDays, maxCores, maxGpus) in hostUse.items():
        cores = hg.spec(host, 'cores')
        gpus = hg.spec(host, 'gpus')
        cores = maxCores if cores is None else cores
        gpus = maxGpus if gpus is None else gpus
        group = hg.of_host(host)
        for d in hostDays:
            c = days[d][group]
            c['nodes'] += 1
            c['cores_total'] += cores
            c['gpus_total'] += gpus
    return days


def build_sample(counts, hg, capacity, lab_for):
    """ Usage and capacity rows (as for DataCluster.add_sample) of one
    sample from its counts {(account, queue, group): [jobs, pending,
    cores, gpus]} and capacity {group: {'nodes', 'cores_total', ...}}. """
    usage = []
    used = defaultdict(lambda: [0, 0, 0, 0])
    for (account, queue, group), values in sorted(counts.items()):
        jobs, pending, cores, gpus = values
        usage.append({'account': account, 'lab': lab_for(account),
                      'group': group, 'queue': queue, 'jobs': jobs,
                      'pending': pending, 'cores': cores, 'gpus': gpus})
        u = used[group]
        for i, v in enumerate(values):
            u[i] += v

    caps = []
    for group, c in capacity.items():
        jobs, pending, cores, gpus = used[group]
        caps.append({'group': group, 'nodes': c['nodes'], 'nodes_down': 0,
                     'cores_total': c['cores_total'],
                     'cores_used': min(cores, c['cores_total']),
                     'gpus_total': c['gpus_total'],
                     'gpus_used': min(gpus, c['gpus_total']),
                     'jobs': jobs, 'pending': pending})
    return usage, caps


def _delete_samples(dbc, cluster, source, start, end):
    """ Delete the samples of a source with data time in [start, end]. """
    S, U, C = dbc.ClusterSample, dbc.ClusterUsage, dbc.ClusterCapacity
    session = dbc._db_session
    ids = [r[0] for r in session.query(S.id).filter(
        S.cluster == cluster, S.source == source, S.data_time >= start,
        S.data_time <= end)]
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for M in [U, C]:
            session.query(M).filter(M.sample_id.in_(chunk)).delete(
                synchronize_session=False)
        session.query(S).filter(S.id.in_(chunk)).delete(
            synchronize_session=False)
    dbc.commit()
    return len(ids)


def backfill(dbc, cluster, jobs, hg, start, end=None, lab_for=None,
             step=BACKFILL_STEP, dry_run=False, verbose=False):
    """ Store a sample every 'step' seconds from 'start' until 'end'
    (default: the end of the newest job), replacing the backfilled samples
    of that period and skipping the times of the live snapshots.

    Args:
        start, end: aware datetimes or epoch seconds.
    Returns: dict with 'samples' (stored), 'skipped', 'replaced',
        'hosts' (hostUse of the hosts not in the layout) and 'capacity'
        (per day of the groups not in the layout).
    """
    def _epoch(t):
        return int(t.timestamp()) if isinstance(t, dt.datetime) else int(t)

    tz = dbc.timezone if dbc else None
    t0 = _epoch(start)
    t1 = _epoch(end) if end else max((j['end'] for j in jobs), default=0)
    n = max((t1 - t0) // step + 1, 0)
    counts, hostUse = sample_usage(jobs, hg, t0, n, step)
    oldCap = old_capacity(hg, hostUse, step)
    result = {'samples': 0, 'skipped': 0, 'replaced': 0, 'hosts': hostUse,
              'capacity': oldCap}
    if dry_run or not n:
        return result

    def _dt(t):
        return dt.datetime.fromtimestamp(t, tz)

    result['replaced'] = _delete_samples(dbc, cluster, BACKFILL_SOURCE,
                                         _dt(t0), _dt(t1))
    intervals = _covered(dbc, cluster)
    starts = [a for a, _ in intervals]
    labs = {}

    def _lab(account):
        if account not in labs:
            labs[account] = lab_for(account) if lab_for else account
        return labs[account]

    perDay = 86400 // step
    for k, sampleCounts in enumerate(counts):
        t = t0 + k * step
        if _overlaps(intervals, starts, t - step, t):
            result['skipped'] += 1
            continue
        capacity = dict(hg.capacity)
        capacity.update(oldCap.get(k // perDay, {}))
        usage, caps = build_sample(sampleCounts, hg, capacity, _lab)
        dbc.add_sample(cluster, _dt(t), step, usage, caps, timestamp=_dt(t),
                       source=BACKFILL_SOURCE, commit=False)
        result['samples'] += 1
        if result['samples'] % 1000 == 0:
            dbc.commit()
            if verbose:
                print(f"  {result['samples']}/{n} samples, "
                      f"{_dt(t):%Y-%m-%d %H:%M}")
    dbc.commit()
    return result


def _covered(dbc, cluster, source='snapshot'):
    """ Sorted, coalesced [start, end] epoch intervals covered by the
    samples of a source (each one covers (data_time - seconds, data_time]).
    """
    S = dbc.ClusterSample
    rows = (dbc._db_session.query(S.data_time, S.seconds)
            .filter(S.cluster == cluster, S.source == source)
            .order_by(S.data_time).all())
    intervals = []
    for t, seconds in rows:
        b = t.timestamp()
        a = b - seconds
        if intervals and a <= intervals[-1][1]:
            intervals[-1][1] = max(intervals[-1][1], b)
        else:
            intervals.append([a, b])
    return intervals


def _overlaps(intervals, starts, a, b):
    """ If (a, b] overlaps any of the sorted disjoint intervals. """
    i = bisect.bisect_left(starts, b)  # intervals starting before b
    return i > 0 and intervals[i - 1][1] > a


def merge(srcPath, dstPath, cluster=None, verbose=False):
    """ Copy the samples of one cluster database into another, skipping
    the ones whose time overlaps the 'snapshot' samples of the
    destination, or that are already there (same time and source).

    Returns: {cluster: (copied, skipped)}
    """
    src = DataCluster(srcPath)
    dst = DataCluster(dstPath)
    S, U, C = src.ClusterSample, src.ClusterUsage, src.ClusterCapacity
    usageCols = ['group', 'queue', 'account', 'lab', 'jobs', 'pending',
                 'cores', 'gpus']
    capCols = ['group', 'nodes', 'nodes_down', 'cores_total', 'cores_used',
               'gpus_total', 'gpus_used', 'jobs', 'pending']
    result = {}

    for name in ([cluster] if cluster else src.clusters()):
        intervals = _covered(dst, name)
        starts = [a for a, _ in intervals]
        DS = dst.ClusterSample
        existing = {(t.timestamp(), s) for t, s in dst._db_session.query(
            DS.data_time, DS.source).filter(DS.cluster == name)}

        usage, caps = defaultdict(list), defaultdict(list)
        for r in src._db_session.query(U).join(S).filter(S.cluster == name):
            usage[r.sample_id].append({k: getattr(r, k) for k in usageCols})
        for r in src._db_session.query(C).join(S).filter(S.cluster == name):
            caps[r.sample_id].append({k: getattr(r, k) for k in capCols})

        copied = skipped = 0
        for s in src.get_samples(name):
            b = s.data_time.timestamp()
            source = s.source or 'snapshot'
            if ((b, source) in existing
                    or _overlaps(intervals, starts, b - s.seconds, b)):
                skipped += 1
                continue
            dst.add_sample(name, s.data_time, s.seconds, usage[s.id],
                           caps[s.id], timestamp=s.timestamp, source=source,
                           commit=False)
            copied += 1
            if copied % 1000 == 0:
                dst.commit()
        dst.commit()
        result[name] = (copied, skipped)
        if verbose:
            print(f"{name}: {copied} samples copied, {skipped} skipped")

    src.close()
    dst.close()
    return result


# =============================================================================
#                                 Printing
# =============================================================================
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


def _print_backfill(jobs, stats, hg, result, tz):
    print(f"  {len(jobs)} jobs, {stats['errors']} lines not parsed")
    print("  GPU requests: " + ", ".join(
        f"{k} {v}" for k, v in stats['requests'].most_common()))
    queues = {}
    for j in jobs:
        t = j['start'] or j['end']
        q = queues.setdefault(j['queue'], [0, t, t])
        q[0] += 1
        q[1], q[2] = min(q[1], t), max(q[2], t)
    print(f"  {'queue':<16} {'group (pending)':<16} {'jobs':>8} "
          f"{'first':>10} {'last':>10}")
    for name, (n, a, b) in sorted(queues.items(), key=lambda x: -x[1][0]):
        print(f"  {name:<16} {hg.of_queue(name):<16} {n:>8} "
              f"{dt.datetime.fromtimestamp(a, tz):%Y-%m-%d} "
              f"{dt.datetime.fromtimestamp(b, tz):%Y-%m-%d}")
    for g, c in hg.capacity.items():
        print(f"  {g:<16} {c['nodes']} nodes, {c['cores_total']} cores, "
              f"{c['gpus_total']} GPUs (now)")
    byGroup = defaultdict(list)
    for host, (days, cores, gpus) in sorted(result['hosts'].items()):
        byGroup[hg.of_host(host)].append(
            f"{host}({len(days)}d {hg.spec(host, 'cores') or cores}c "
            f"{gpus if hg.spec(host, 'gpus') is None else hg.spec(host, 'gpus')}g)")
    for g, hosts in byGroup.items():
        note = '  UNKNOWN' if g.startswith('?') else ''
        print(f"  {g:<16} {len(hosts)} old hosts{note}: {' '.join(hosts)}")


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
    if days > 31:  # GPU-hours per month and group
        tz = dbc.timezone
        months = defaultdict(lambda: defaultdict(float))
        for r in dbc.usage_by_hour(cluster, start, end, by='group'):
            m = r['hour'].astimezone(tz).strftime('%Y-%m')
            months[m][r['group']] += r['gpus'] / 3600
        groups = sorted({g for m in months.values() for g in m})
        print(f"  {'GPU-h':<8}" + ''.join(f"{g[:12]:>13}" for g in groups))
        for m in sorted(months):
            print(f"  {m:<8}" + ''.join(f"{months[m].get(g, 0):>13,.0f}"
                                        for g in groups))
    print(f"  {'lab':<28} {'GPU-h':>9} {'core-h':>10} {'jobs':>6} {'pend':>6}")
    for r in dbc.usage_totals(cluster, start, end, by='lab'):
        print(f"  {r['lab'][:28]:<28} {r['gpu_hours']:>9.1f} "
              f"{r['core_hours']:>10.1f} {r['jobs_avg']:>6.1f} "
              f"{r['pending_avg']:>6.1f}")


# =============================================================================
#                                   Main
# =============================================================================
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
                   help="Print the snapshot (or backfill) without storing it")
    p.add_argument('--summary', type=int, metavar='DAYS',
                   help="Print the stored usage of the last DAYS days")
    p.add_argument('--backfill', nargs='+', metavar='EXTRACT',
                   help="Build the samples from lsb.acct extracts")
    p.add_argument('--start', metavar='YYYY-MM-DD',
                   help="First backfill sample, local date "
                        "(default: January 1st of this year)")
    p.add_argument('--output', '-o', metavar='FILE',
                   help="Cluster database to use for --backfill and "
                        "--summary instead of the instance one")
    p.add_argument('--merge', metavar='FILE',
                   help="Copy the samples of FILE into the instance "
                        "database, skipping the times of live snapshots")
    args = p.parse_args(argv)

    if not args.instance or not os.path.isdir(args.instance):
        p.error(f"Instance folder not found: {args.instance}")

    from emhub.data.data_manager import DataManager
    dbPath = os.path.join(args.instance, 'emhub.sqlite')
    clusterPath = args.output or cluster_db_path(dbPath)

    if args.merge:
        merge(args.merge, cluster_db_path(dbPath),
              args.cluster[0] if args.cluster else None, verbose=True)
        return 0

    dm = DataManager(args.instance, create=False)
    dbc = (DataCluster(clusterPath)
           if not args.dry_run or os.path.exists(clusterPath) else None)
    queuesConfig = dm.get_config('queues')
    lab_for = lab_resolver(dm)

    if args.backfill:
        names = args.cluster or [n for n, c in queuesConfig.items()
                                 if 'data_folder' in c][:1]
        if len(names) != 1 or names[0] not in queuesConfig:
            p.error("Give one LSF cluster of config:queues with -c")
        name = names[0]
        tz = dbc.timezone if dbc else dt.datetime.now().astimezone().tzinfo
        now = dt.datetime.now(tz)
        start = (dt.datetime.strptime(args.start, '%Y-%m-%d').replace(tzinfo=tz)
                 if args.start else dt.datetime(now.year, 1, 1, tzinfo=tz))
        stats = {}
        jobs = read_jobs(args.backfill, stats=stats)
        hg = HostGroups(queuesConfig[name])
        result = backfill(dbc, name, jobs, hg, start, lab_for=lab_for,
                          dry_run=args.dry_run, verbose=True)
        print(f"{name}: backfill from {start:%Y-%m-%d}")
        _print_backfill(jobs, stats, hg, result, tz)
        if not args.dry_run:
            print(f"  {result['samples']} samples stored in {clusterPath}, "
                  f"{result['skipped']} skipped (live snapshots), "
                  f"{result['replaced']} replaced")
        return 0

    names = args.cluster or list(queuesConfig)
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
