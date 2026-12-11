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
# * You should have received a copy of the GNU General Public License
# * along with this program; if not, write to the Free Software
# * Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA
# * 02111-1307  USA
# *
# *  All comments concerning this program package may be sent to the
# *  e-mail address 'delarosatrevin@scilifelab.se'
# *
# **************************************************************************
"""
Register content functions related to Cluster monitoring.

Each entry of config:queues is a cluster, shown as groups of nodes
('layout'). The usage is read from files written on the cluster side:
 - 'data_folder': JSON files per queue (nodes, nodes with jobs, accounts),
   e.g. the LSF queues.
 - 'json': a single JSON file with the jobs (and optionally the nodes),
   e.g. the SLURM cluster, with the nodes and their specs in the layout.
"""

import os
import json
import datetime as dt
from collections import defaultdict

from emtools.utils import Pretty


def _load_cluster_queues(jsonfile):
    """Load cluster JSON (old single-dict or new list-of-queues format)."""
    with open(jsonfile) as f:
        data = json.load(f)

    if isinstance(data, list):
        return {entry['queue']: entry for entry in data}
    return {None: data}


def _iter_cluster_jobs(queues_data, jobsJson, queue_names=None):
    """Iterate jobs from selected queues, filtering by configured hosts."""
    if queue_names is None:
        queue_names = list(queues_data.keys())

    for queue_name in queue_names:
        queue_data = queues_data.get(queue_name)
        if not queue_data:
            continue

        for job in queue_data.get('jobs', []):
            host = job['compute_nodes_list']
            if host not in jobsJson:
                continue

            yield (job['jobID'], job['account_name'],
                   job['cpu_used'], job['gpu_used'], host,
                   job.get('general_state', 'running'))


# Default name of the JSON files (per queue) in the cluster data folder
DATA_FILES_PATTERN = '{queue}_lsf_{kind}_infor.json'

# Node states shown in the page (and the order of the counts)
STATES = ['busy', 'full', 'down', 'idle']


def _new_host(status='ok', used_cores=0, max_cores=0, used_gpus=0,
              max_gpus=0, jobs=0, **kwargs):
    """ Host dict as used in the cluster_queues templates. """
    host = {
        "status": status,
        "used_cores": used_cores,
        "max_cores": max_cores,
        "used_gpus": used_gpus,
        "max_gpus": max_gpus,
        "usage": 0,
        "users": defaultdict(lambda: []),
        "accounts": {},
        "jobs": jobs
    }
    host.update(kwargs)
    return host


def _is_down(status):
    """ Closed (but not because it is full), unavailable or down. """
    status = (status or '').lower()
    if 'full' in status:
        return False
    return any(s in status for s in ['closed', 'unavail', 'down', 'drain',
                                     'fail', 'unknown'])


def _update_host_usage(hostJson):
    """ Compute the host usage (max of cores and gpus usage) and its state:
    busy, full (all cores or GPUs in use), down or idle (no jobs). """
    usageCores = (hostJson['used_cores'] / hostJson['max_cores']
                  if hostJson['max_cores'] else 0)
    usageGpu = (hostJson['used_gpus'] / hostJson['max_gpus']
                if hostJson['max_gpus'] else 0)
    usage = max(usageGpu, usageCores) * 100
    hostJson['usage'] = usage
    hostJson['cores_pct'] = round(100 * usageCores)
    hostJson['gpus_pct'] = round(100 * usageGpu)

    if _is_down(hostJson['status']):
        state = 'down'
    elif usage >= 100 or 'full' in (hostJson['status'] or '').lower():
        state = 'full'
    elif hostJson['jobs'] or usage > 0:
        state = 'busy'
    else:
        state = 'idle'
    hostJson['state'] = state


def _load_json_file(fn):
    if not os.path.exists(fn):
        return []
    with open(fn) as f:
        return json.load(f)


def _load_cluster_folder(queuesConf):
    """ Load nodes and accounts usage from the JSON files (one set per
    queue) in the configured 'data_folder'. Each layout group defines
    the 'queues' whose nodes are shown in it.

    Returns: (layout, jobsJson, usersData, accountsDetail, files)
    """
    folder = queuesConf['data_folder']
    pattern = queuesConf.get('data_files', DATA_FILES_PATTERN)

    files = []
    jobsJson = {}
    usersData = defaultdict(lambda: {'jobs': 0, 'pending': 0,
                                     'cores': 0, 'gpus': 0})
    accountsDetail = defaultdict(list)
    layout = []

    for group in queuesConf['layout']:
        group = dict(group)
        nodes = []
        nodeQueues = {}
        gpuTypes = []
        pending = 0

        for queue in group.get('queues', []):
            def _fn(kind):
                return os.path.join(folder, pattern.format(queue=queue,
                                                           kind=kind))
            fn, fnj, fna = _fn('nodes'), _fn('nodes_with_jobs'), _fn('accounts')
            files.extend(f for f in [fn, fnj, fna] if os.path.exists(f))
            nodesInfo = _load_json_file(fn)
            nodesJobs = _load_json_file(fnj)
            accounts = _load_json_file(fna)

            # Nodes usage, from nodes_with_jobs, or nodes if not there
            queueNodes = {}
            for n in nodesInfo:
                queueNodes[n['name']] = _new_host(
                    status=n.get('status', 'ok'),
                    max_cores=n.get('ncpus', 0),
                    max_gpus=max(n.get('ngpus', 0), 0),
                    max_mem=n.get('mem_in_gb', 0),
                    gpu_type=n.get('gpu_type', 'none'))
            for n in nodesJobs:
                name = n['node_name']
                info = queueNodes.get(name, {})
                # Unavailable nodes report no resources in nodes_with_jobs,
                # keep the ones of the nodes file then
                queueNodes[name] = _new_host(
                    status=n.get('status', 'ok'),
                    used_cores=n.get('ncpus_in_use', 0),
                    max_cores=(n.get('total_cpus', 0)
                               or info.get('max_cores', 0)),
                    used_gpus=n.get('ngpus_in_use', 0),
                    max_gpus=max(n.get('total_gpus', 0)
                                 or info.get('max_gpus', 0), 0),
                    used_mem=n.get('memory_in_use', 0),
                    max_mem=(n.get('total_mem_in_gb', 0)
                             or info.get('max_mem', 0)),
                    gpu_type=n.get('gpu_type', info.get('gpu_type', 'none')),
                    jobs=n.get('njobs', 0))

            for name in sorted(queueNodes):
                if name in nodeQueues:
                    continue
                hostJson = queueNodes[name]
                _update_host_usage(hostJson)
                hostJson['queue'] = queue
                jobsJson[name] = hostJson
                nodes.append(name)
                nodeQueues[name] = queue
                if hostJson['gpu_type'] not in gpuTypes:
                    gpuTypes.append(hostJson['gpu_type'])

            # Accounts (users) usage, the jobs per node are not known
            # but only the nodes where the account has jobs running
            for a in accounts:
                account = a['account_name']
                accountNodes = (a.get('compute_nodes_list') or '').split()
                accountJson = {
                    'queue': queue,
                    'group': group.get('label', queue),
                    'jobs': a.get('n_running_jobs', 0),
                    'pending': a.get('n_pending_jobs', 0),
                    'cores': a.get('n_cpus_used', 0),
                    'gpus': a.get('n_gpus_used', 0),
                    'parent': a.get('parent_account', ''),
                    'nodes': accountNodes
                }
                pending += accountJson['pending']
                accountsDetail[account].append(accountJson)
                userJson = usersData[account]
                for k in ['jobs', 'pending', 'cores', 'gpus']:
                    userJson[k] += accountJson[k]
                for host in accountNodes:
                    if nodeQueues.get(host) == queue:
                        hostJson = jobsJson[host]
                        hostJson['users'].setdefault(account, [])
                        hostJson['accounts'][account] = accountJson

        group.update({
            'nodes': nodes,
            'node_queues': nodeQueues,
            'gpu_types': [t for t in gpuTypes if t and t != 'none'],
            'pending': pending
        })
        layout.append(group)

    return layout, jobsJson, usersData, accountsDetail, files


# SLURM node states (sinfo) that are not available for jobs
def _slurm_status(state):
    state = (state or '').lower()
    if any(s in state for s in ['down', 'drain', 'fail', 'maint',
                                'unknown', 'not_responding']):
        return 'unavail'
    return 'ok'


def _load_cluster_json(queuesConf):
    """ Load the jobs from a single JSON file for the nodes defined in
    the layout of the cluster config.

    Returns: (layout, jobsJson, usersData, accountsDetail, jsonfile)
    """
    queuesLayout = []
    jobsJson = {}
    nodeGroup = {}

    # Initialize jobs dict based on the Layout
    for group in queuesConf['layout']:
        group = dict(group)
        specs = group.get('specs', {})
        max_cores = specs.get('CPUs', 0)
        max_gpus = 0
        gpuTypes = []
        for gpuType, gpu in specs.get('GPUs', {}).items():
            max_gpus = gpu['count']
            gpuTypes.append(gpuType)

        for node in group['nodes']:
            jobsJson[node] = _new_host(max_cores=max_cores, max_gpus=max_gpus,
                                       max_mem=specs.get('MEM', 0),
                                       gpu_type=', '.join(gpuTypes) or 'none',
                                       queue=group.get('label', ''))
            nodeGroup[node] = group.get('label', '')
        group.update({'gpu_types': gpuTypes, 'node_queues': {},
                      'pending': None})
        queuesLayout.append(group)

    usersData = defaultdict(lambda: {'jobs': 0, 'cores': 0, 'gpus': 0})
    accountsDetail = defaultdict(list)
    jsonfile = queuesConf['json']
    queues_data = (_load_cluster_queues(jsonfile)
                   if os.path.exists(jsonfile) else {})

    # Node status and memory, when the file has them
    for data in queues_data.values():
        for n in data.get('nodes', []) if isinstance(data, dict) else []:
            hostJson = jobsJson.get(n.get('node_name'))
            if hostJson is None:
                continue
            hostJson['status'] = _slurm_status(n.get('status'))
            hostJson['used_mem'] = n.get('memory_in_use', 0)
            hostJson['max_mem'] = n.get('total_mem_in_gb') or hostJson['max_mem']

    queue_names = {g['queue'] for g in queuesLayout if g.get('queue')} or None
    accountNodes = defaultdict(lambda: defaultdict(lambda: {
        'jobs': 0, 'cores': 0, 'gpus': 0}))

    for jobid, user, cores, gpus, host, state in _iter_cluster_jobs(
            queues_data, jobsJson, queue_names):
        if state != 'running':
            continue
        hostJson = jobsJson[host]
        hostJson['jobs'] += 1
        hostJson['users'][user].append({
            "jobid": jobid,
            "cores": cores,
            "gpus": gpus})
        hostJson['used_cores'] += cores
        hostJson['used_gpus'] += gpus
        userJson = usersData[user]
        userJson['jobs'] += 1
        userJson['cores'] += cores
        userJson['gpus'] += gpus
        a = accountNodes[user][host]
        a['jobs'] += 1
        a['cores'] += cores
        a['gpus'] += gpus

    for hostJson in jobsJson.values():
        _update_host_usage(hostJson)

    # Accounts detail: one entry per node where the account has jobs
    for account, hosts in accountNodes.items():
        for host, a in sorted(hosts.items()):
            accountsDetail[account].append(dict(
                a, queue=host, group=nodeGroup[host], pending=None,
                nodes=[host]))

    return queuesLayout, jobsJson, usersData, accountsDetail, jsonfile


SPARC_SUFFIX = '_sparc'


def _build_cluster_lab_maps(dm):
    """Build lookups to resolve cluster account names to EMhub PI labs."""
    by_username = {u.username: u for u in dm.get_users()}
    # PIs of a center are shown as the center (see 'centers' of
    # config:sessions, keyed by the PI email)
    centers = dm.get_config('sessions').get('centers') or {}
    centers = {k.lower(): v for k, v in centers.items()}

    def lab_name(user):
        pi = user.get_pi()
        if pi is None:
            return user.name
        return centers.get((pi.email or '').lower(), pi.name)

    group_to_lab = {}
    for email, group in dm.get_config('sessions').get('groups', {}).items():
        user = dm.get_user_by(email=email)
        if user is None:
            continue
        group_to_lab[group] = lab_name(user)

    account_to_lab = {}
    for account, email in dm.get_config('computing').get('accounts', {}).items():
        user = dm.get_user_by(email=email)
        if user is None:
            continue
        account_to_lab[account] = lab_name(user)

    return by_username, group_to_lab, account_to_lab, lab_name


def _lab_label_for_account(account, by_username, group_to_lab, account_to_lab,
                           lab_name):
    user = by_username.get(account)
    if user is not None:
        return lab_name(user)

    group_name = account
    if account.endswith(SPARC_SUFFIX):
        group_name = account[:-len(SPARC_SUFFIX)]

    if group_name in group_to_lab:
        return group_to_lab[group_name]

    if account in account_to_lab:
        return account_to_lab[account]

    if group_name in account_to_lab:
        return account_to_lab[group_name]

    return account


def _aggregate_labs_usage(users):
    """ Sum the usage of the accounts (with their 'lab') by lab. """
    labsData = {}

    for u in users:
        lab = labsData.setdefault(u['lab'], {
            'name': u['lab'], 'jobs': 0, 'cores': 0, 'gpus': 0,
            'accounts': []})
        lab['jobs'] += u['jobs']
        lab['cores'] += u['cores']
        lab['gpus'] += u['gpus']
        lab['accounts'].append(u['name'])
        if 'pending' in u:
            lab['pending'] = lab.get('pending', 0) + u['pending']

    labs = list(labsData.values())
    labs.sort(key=lambda l: (l['cores'], l['gpus'], l['jobs']), reverse=True)
    return labs


def _group_stats(hosts, pending=None):
    """ Totals of a group of hosts. Down nodes do not count in the
    available cores and GPUs. """
    up = [h for h in hosts if h['state'] != 'down']
    states = {s: 0 for s in STATES}
    for h in hosts:
        states[h['state']] += 1
    return {
        'nodes': len(hosts),
        'cores_used': sum(h['used_cores'] for h in hosts),
        'cores_total': sum(h['max_cores'] for h in up),
        'gpus_used': sum(h['used_gpus'] for h in hosts),
        'gpus_total': sum(h['max_gpus'] for h in up),
        'jobs': sum(h['jobs'] for h in hosts),
        'pending': pending,
        'states': states
    }


def _pct(used, total):
    return round(100 * used / total) if total else 0


def load_cluster(queuesConf):
    """ Load the usage of a cluster (an entry of config:queues) from its
    data folder or JSON file.

    Returns: (layout, jobsJson, usersData, accountsDetail, newest, missing)
        newest: path of the newest data file (None if there is none)
        missing: message when there is no data
    """
    if 'data_folder' in queuesConf:
        layout, jobsJson, usersData, accountsDetail, files = \
            _load_cluster_folder(queuesConf)
        newest = max(files, key=os.path.getmtime) if files else None
        missing = (None if files else
                   f"No data files found in {queuesConf['data_folder']}")
    else:
        layout, jobsJson, usersData, accountsDetail, jsonfile = \
            _load_cluster_json(queuesConf)
        newest = jsonfile if os.path.exists(jsonfile) else None
        missing = None if newest else f"Data file not found: {jsonfile}"

    for group in layout:
        group['stats'] = _group_stats([jobsJson[n] for n in group['nodes']],
                                      group.get('pending'))

    return layout, jobsJson, usersData, accountsDetail, newest, missing


def cluster_snapshot(queuesConf, lab_for=None):
    """ Usage of a cluster to store in the cluster usage database
    (DataCluster.add_sample): one row per account and queue (per account
    and group for a single JSON file, where the queue is not known) and
    one per layout group with its capacity.

    Args:
        lab_for: function returning the lab of an account (the account
            itself if not given).
    Returns: dict with 'data_time' (local datetime of the newest data
        file), 'usage' and 'capacity', or None if there is no data.
    """
    layout, jobsJson, usersData, accountsDetail, newest, missing = \
        load_cluster(queuesConf)
    if newest is None:
        return None

    lab_for = lab_for or (lambda a: a)
    byQueue = 'data_folder' in queuesConf
    usage = {}
    for account, entries in accountsDetail.items():
        lab = lab_for(account)
        for d in entries:
            queue = d['queue'] if byQueue else d['group']
            key = (account, d['group'], queue)
            row = usage.get(key)
            if row is None:
                row = usage[key] = {
                    'account': account, 'lab': lab, 'group': d['group'],
                    'queue': queue, 'jobs': 0, 'cores': 0, 'gpus': 0,
                    'pending': 0 if byQueue else None}
            for k in ['jobs', 'cores', 'gpus']:
                row[k] += d.get(k) or 0
            if byQueue:
                row['pending'] += d.get('pending') or 0

    capacity = []
    for group in layout:
        s = group['stats']
        capacity.append({
            'group': group.get('label', group.get('id', '')),
            'nodes': s['nodes'],
            'nodes_down': s['states']['down'],
            'cores_total': s['cores_total'],
            'cores_used': s['cores_used'],
            'gpus_total': s['gpus_total'],
            'gpus_used': s['gpus_used'],
            'jobs': s['jobs'],
            'pending': s['pending']
        })

    mtime = dt.datetime.fromtimestamp(os.path.getmtime(newest))
    return {
        'data_time': mtime.astimezone(),
        'usage': list(usage.values()),
        'capacity': capacity
    }


def center_lab_names(dm):
    """ Map the names of the PIs of a center to the center name, for the
    labs stored with the PI name in the usage database (before the PI was
    added to the 'centers' of config:sessions). """
    names = {}
    for email, center in (dm.get_config('sessions').get('centers')
                          or {}).items():
        if user := dm.get_user_by(email=email):
            names[user.name] = center
    return names


def _rename_labs(rows, lab_names):
    """ Rename the 'lab' of the usage rows with lab_names (if any). """
    if lab_names:
        for u in rows:
            u['lab'] = lab_names.get(u['lab'], u['lab'])
    return rows


def lab_resolver(dm):
    """ Function returning the lab of a cluster account, from the users,
    config:sessions groups and config:computing accounts. """
    labMaps = _build_cluster_lab_maps(dm)
    return lambda account: _lab_label_for_account(account, *labMaps)


# ------------------------- Cluster Usage report ------------------------------
# The top labs in the charts, the rest are 'Others' (each lab with its
# fixed colour, see report_data.LabColors)
OTHERS = 'Others'
TOP_LABS = 8
METRICS = {'gpus': 'GPU-hours', 'cores': 'Core-hours'}


def usage_report(dbc, cluster, start, end, gran, to_local, metric='gpus',
                 group=None, now=None, groups_order=None, lab_names=None,
                 lab_color=None):
    """ Data of the Cluster Usage report from the cluster usage database.

    Args:
        dbc: DataCluster
        start, end: local datetimes of the period [start, end)
        gran: time step of the charts: 'day', 'month' or 'year'
        to_local: function converting a UTC datetime to the local date
        metric: 'gpus' or 'cores', of the chart and the labs order
        group: only the usage of this layout group (None: all)
        now: local datetime, the period ends at most now (for coverage)
        groups_order: groups in the order of the cluster layout
        lab_names: new names of the stored labs (see center_lab_names)
        lab_color: function giving the colour of a lab name (e.g.
            LabColors.by_name), the hash colour of the name by default
    """
    from .report_data import (time_buckets, bucket_key, nice_max, tick_label,
                              hash_color, OTHERS_COLOR)
    lab_color = lab_color or hash_color

    usage = _rename_labs(
        dbc.usage_by_hour(cluster, start, end, by=('lab', 'group')), lab_names)
    capacity = dbc.capacity_by_hour(cluster, start, end)
    seconds = dbc.seconds_by_hour(cluster, start, end)

    groupsSet = {c['group'] for c in capacity} | {u['group'] for u in usage}
    groups = [g for g in (groups_order or []) if g in groupsSet]
    groups += sorted(g for g in groupsSet if g not in groups)
    if group:
        usage = [u for u in usage if u['group'] == group]
        capacity = [c for c in capacity if c['group'] == group]

    buckets = time_buckets(start.date(), (end - dt.timedelta(seconds=1)).date(),
                           gran)
    keys = {b['key']: b for b in buckets}
    bucketOf = {}

    def _bucket(hour):
        if hour not in bucketOf:
            bucketOf[hour] = bucket_key(to_local(hour), gran)
        return bucketOf[hour]

    covered = sum(seconds.values())  # seconds with samples
    coveredBucket = defaultdict(int)
    for h, sec in seconds.items():
        coveredBucket[_bucket(h)] += sec

    # Totals per lab, and per lab and time step of the metric
    labs = defaultdict(lambda: defaultdict(float))
    labBucket = defaultdict(lambda: defaultdict(float))
    for u in usage:
        t = labs[u['lab']]
        for k in ['cores', 'gpus', 'jobs', 'pending']:
            t[k] += u[k]
        t['groups'] = t.get('groups') or set()
        t['groups'].add(u['group'])
        labBucket[u['lab']][_bucket(u['hour'])] += u[metric]

    def _labRow(name, t):
        return {
            'lab': name,
            'gpu_hours': t['gpus'] / 3600,
            'core_hours': t['cores'] / 3600,
            'jobs_avg': t['jobs'] / covered if covered else 0,
            'pending_avg': t['pending'] / covered if covered else 0,
            'groups': [g for g in groups if g in t.get('groups', ())]
        }

    labRows = [_labRow(k, t) for k, t in labs.items()]
    mkey = 'gpu_hours' if metric == 'gpus' else 'core_hours'
    labRows.sort(key=lambda r: (r[mkey], r['core_hours']), reverse=True)
    allMetric = sum(r[mkey] for r in labRows)
    for r in labRows:
        r['share'] = 100 * r[mkey] / allMetric if allMetric else 0
    active = [r for r in labRows if r['gpu_hours'] or r['core_hours']]

    # Chart series: the top labs, the rest as Others
    top = [r['lab'] for r in active[:TOP_LABS]]
    if len(active) == TOP_LABS + 1:
        top.append(active[-1]['lab'])
    colors = {r['lab']: lab_color(r['lab']) for r in labRows}
    series = top + ([OTHERS] if len(active) > len(top) else [])
    colors[OTHERS] = OTHERS_COLOR

    columns = []
    for b in buckets:
        segs = []
        for lab in top:
            v = labBucket[lab].get(b['key'], 0) / 3600
            if v:
                segs.append({'lab': lab, 'value': v})
        others = sum(labBucket[r['lab']].get(b['key'], 0)
                     for r in active[len(top):]) / 3600
        if others:
            segs.append({'lab': OTHERS, 'value': others})
        columns.append(dict(b, segments=segs,
                            total=sum(s['value'] for s in segs),
                            covered=coveredBucket.get(b['key'], 0) / 3600))
    vmax, ticks = nice_max(max([c['total'] for c in columns] or [0]))
    for c in columns:
        for seg in c['segments']:
            seg['pct'] = 100 * seg['value'] / vmax
        c['pct'] = 100 * c['total'] / vmax

    # Capacity per group: used of available, per time step too
    caps = defaultdict(lambda: defaultdict(float))
    capBucket = defaultdict(lambda: defaultdict(lambda: [0.0] * 4))
    for c in capacity:
        t = caps[c['group']]
        for k, v in c.items():
            if k not in ('hour', 'group'):
                t[k] += v
        v = capBucket[c['group']][_bucket(c['hour'])]
        for i, k in enumerate(['gpus_used', 'gpus_total',
                               'cores_used', 'cores_total']):
            v[i] += c[k]

    def _pct(used, total):
        return 100 * used / total if total else None

    groupRows = []
    for g in groups:
        if g not in caps:
            continue
        t = caps[g]
        sec = t['seconds'] or 1
        # GPUs for the GPU-hours metric, if the group has GPUs
        res = 'gpus' if metric == 'gpus' and t['gpus_total'] else 'cores'
        i = 0 if res == 'gpus' else 2
        steps = []
        for b in buckets:
            v = capBucket[g].get(b['key'], [0] * 4)
            steps.append({'key': b['key'], 'label': b['label'],
                          'pct': _pct(v[i], v[i + 1])})
        groupRows.append({
            'group': g,
            'gpus_pct': _pct(t['gpus_used'], t['gpus_total']),
            'cores_pct': _pct(t['cores_used'], t['cores_total']),
            'gpu_hours_used': t['gpus_used'] / 3600,
            'gpu_hours_total': t['gpus_total'] / 3600,
            'core_hours_used': t['cores_used'] / 3600,
            'core_hours_total': t['cores_total'] / 3600,
            'nodes': t['nodes'] / sec,
            'nodes_down': t['nodes_down'] / sec,
            'pending_avg': t['pending'] / sec,
            'resource': res,
            'pct': _pct(t[f'{res}_used'], t[f'{res}_total']),
            'steps': steps
        })

    def _sum(k):
        return sum(r[k] for r in groupRows)

    periodEnd = min(end, now) if now else end
    periodHours = max((periodEnd - start).total_seconds() / 3600, 0)
    first, last, nSamples = dbc.sample_range(cluster)

    return {
        'labs': labRows,
        'active_labs': len(active),
        'series': [{'lab': lab, 'color': colors[lab]} for lab in series],
        'colors': colors,
        'columns': columns,
        'vmax': vmax,
        'ticks': [{'value': v, 'label': tick_label(round(v)), 'pct': 100 * v / vmax}
                  for v in ticks],
        'groups': groups,
        'group_rows': groupRows,
        'total': {
            'gpu_hours': sum(r['gpu_hours'] for r in labRows),
            'core_hours': sum(r['core_hours'] for r in labRows),
            'gpus_pct': _pct(_sum('gpu_hours_used'), _sum('gpu_hours_total')),
            'cores_pct': _pct(_sum('core_hours_used'), _sum('core_hours_total')),
            'jobs_avg': sum(r['jobs_avg'] for r in labRows),
            'pending_avg': sum(r['pending_avg'] for r in labRows),
            'covered_hours': covered / 3600,
            'period_hours': periodHours,
            'coverage': _pct(covered / 3600, periodHours),
        },
        'first_sample': first,
        'last_sample': last,
        'samples': nSamples,
    }


def usage_report_lab(dbc, cluster, start, end, lab, group=None,
                     lab_names=None):
    """ Usage of the accounts of a lab in the period, per account and group.
    lab_names: new names of the stored labs (see center_lab_names). """
    rows = _rename_labs(
        dbc.usage_by_hour(cluster, start, end, by=('lab', 'account', 'group')),
        lab_names)
    covered = sum(dbc.seconds_by_hour(cluster, start, end).values())
    totals = defaultdict(lambda: defaultdict(float))
    for u in rows:
        if u['lab'] != lab or (group and u['group'] != group):
            continue
        t = totals[(u['account'], u['group'])]
        for k in ['cores', 'gpus', 'jobs', 'pending']:
            t[k] += u[k]
    result = []
    for (account, g), t in totals.items():
        result.append({
            'account': account, 'group': g,
            'gpu_hours': t['gpus'] / 3600, 'core_hours': t['cores'] / 3600,
            'jobs_avg': t['jobs'] / covered if covered else 0,
            'pending_avg': t['pending'] / covered if covered else 0})
    result.sort(key=lambda r: (r['gpu_hours'], r['core_hours']), reverse=True)
    return result


def register_content(dc):

    @dc.content
    def cluster_queues(**kwargs):
        dm = dc.app.dm
        queuesConfig = dm.get_config('queues')
        clusterName = kwargs.get('cluster_name') or next(iter(queuesConfig))
        queuesConf = queuesConfig[clusterName]
        queuesLayout, jobsJson, usersData, accountsDetail, newest, missing = \
            load_cluster(queuesConf)

        updated = Pretty.modified(newest, format=None) if newest else None

        lab_for = lab_resolver(dm)
        users = []
        for k, u in usersData.items():
            u['name'] = k
            u['lab'] = lab_for(k)
            users.append(u)
        users.sort(key=lambda u: (u['cores'], u['gpus'], u['jobs']),
                   reverse=True)
        labs = _aggregate_labs_usage(users)

        # Per group and overall totals
        allHosts = [jobsJson[n] for g in queuesLayout for n in g['nodes']]

        hasPending = any('pending' in u for u in users)
        overall = _group_stats(
            allHosts, sum(u.get('pending', 0) for u in users)
            if hasPending else None)
        overall.update({
            'accounts': len(users),
            'labs': len(labs),
            'gpus_pct': _pct(overall['gpus_used'], overall['gpus_total']),
            'cores_pct': _pct(overall['cores_used'], overall['cores_total'])
        })
        for group in queuesLayout:
            s = group['stats']
            s['gpus_pct'] = _pct(s['gpus_used'], s['gpus_total'])
            s['cores_pct'] = _pct(s['cores_used'], s['cores_total'])

        return {
            'queues': queuesLayout,
            'jobs': jobsJson,
            'updated': (updated.strftime('%Y-%m-%d %H:%M:%S')
                        if updated else 'never'),
            'updated_ago': Pretty.elapsed(updated) if updated else '',
            'stale': (updated is not None and
                      dt.datetime.now() - updated > dt.timedelta(minutes=30)),
            'missing': missing,
            'users': users,
            'labs': labs,
            'overall': overall,
            'account_labs': {u['name']: u['lab'] for u in users},
            'accounts_detail': accountsDetail,
            'view': kwargs.get('view', 'nodes'),
            'cluster_name': clusterName
        }

    @dc.content
    def cluster_queues_content(**kwargs):
        return cluster_queues(**kwargs)

    # ----------------------- Cluster Usage report ----------------------------
    def _usage_filters(kwargs):
        """ Filters of the Cluster Usage report: cluster, period (local
        dates, the last 30 days by default), time step, metric and group. """
        from .report_data import granularities
        from emhub.utils import datetime_from_isoformat

        dm = dc.app.dm
        dbc = dm.get_cluster_db()
        configured = list(dm.get_config('queues') or {})
        withData = dbc.clusters() if dbc else []
        clusters = withData + [c for c in configured if c not in withData]
        cluster = kwargs.get('cluster')
        if cluster not in clusters:
            cluster = clusters[0] if clusters else None

        today = dm.dt_as_local(dm.now()).date()

        def _date(key, default):
            v = kwargs.get(key)
            return (datetime_from_isoformat(v.replace('/', '-')).date()
                    if v else default)

        start = _date('start', today - dt.timedelta(days=29))
        end = _date('end', today)
        if end < start:
            start, end = end, start
        default_gran, grans = granularities(start, end)
        gran = kwargs.get('gran')
        if gran not in grans:
            gran = default_gran

        conf = dm.get_config('queues').get(cluster, {}) if cluster else {}
        layout = conf.get('layout', [])
        groups_order = [g.get('label', g.get('id', '')) for g in layout]
        group = kwargs.get('group') or ''
        metric = kwargs.get('metric')
        if metric not in METRICS:
            metric = 'gpus'

        return {
            'dm': dm, 'dbc': dbc,
            'clusters': clusters, 'clusters_with_data': withData,
            'cluster': cluster, 'start_date': start, 'end_date': end,
            'start': start.strftime('%Y/%m/%d'), 'end': end.strftime('%Y/%m/%d'),
            'gran': gran, 'grans': grans, 'group': group,
            'groups_order': groups_order, 'metric': metric,
            'metrics': METRICS,
            # Local datetimes of the period [start, end + 1 day)
            'start_dt': dm.date(start),
            'end_dt': dm.date(end + dt.timedelta(days=1)),
        }

    def _cluster_usage(**kwargs):
        dc.check_user_access('usage_report')
        f = _usage_filters(kwargs)
        dm, dbc = f.pop('dm'), f.pop('dbc')
        f['has_data'] = dbc is not None and f['cluster'] in f['clusters_with_data']
        if f['has_data']:
            from .report_data import lab_colors
            f.update(usage_report(
                dbc, f['cluster'], f['start_dt'], f['end_dt'], f['gran'],
                lambda h: dm.dt_as_local(h).date(),
                metric=f['metric'], group=f['group'] or None,
                now=dm.now(), groups_order=f['groups_order'],
                lab_names=center_lab_names(dm),
                lab_color=lab_colors(dm).by_name))
            f['local'] = dm.dt_as_local
        else:
            f['groups'] = f['groups_order']
        return f

    @dc.content
    def report_cluster_usage(**kwargs):
        """ Cluster Usage report page: filters and the report content. """
        return _cluster_usage(**kwargs)

    @dc.content
    def report_cluster_usage_content(**kwargs):
        return _cluster_usage(**kwargs)

    @dc.content
    def report_cluster_usage_lab(**kwargs):
        """ Dialog with the usage of the accounts of a lab. """
        dc.check_user_access('usage_report')
        f = _usage_filters(kwargs)
        dbc = f['dbc']
        lab = kwargs.get('lab', '')
        rows = (usage_report_lab(dbc, f['cluster'], f['start_dt'], f['end_dt'],
                                 lab, f['group'] or None,
                                 lab_names=center_lab_names(f['dm']))
                if dbc else [])
        return {
            'lab': lab, 'rows': rows, 'cluster': f['cluster'],
            'group': f['group'], 'start_date': f['start_date'],
            'end_date': f['end_date'],
            'gpu_hours': sum(r['gpu_hours'] for r in rows),
            'core_hours': sum(r['core_hours'] for r in rows),
        }
