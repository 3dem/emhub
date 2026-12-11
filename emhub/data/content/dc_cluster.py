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

    group_to_lab = {}
    for email, group in dm.get_config('sessions').get('groups', {}).items():
        user = dm.get_user_by(email=email)
        if user is None:
            continue
        pi = user.get_pi()
        group_to_lab[group] = pi.name if pi else user.name

    account_to_lab = {}
    for account, email in dm.get_config('computing').get('accounts', {}).items():
        user = dm.get_user_by(email=email)
        if user is None:
            continue
        pi = user.get_pi()
        account_to_lab[account] = pi.name if pi else user.name

    return by_username, group_to_lab, account_to_lab


def _lab_label_for_account(account, by_username, group_to_lab, account_to_lab):
    user = by_username.get(account)
    if user is not None:
        pi = user.get_pi()
        return pi.name if pi else user.name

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


def register_content(dc):

    @dc.content
    def cluster_queues(**kwargs):
        dm = dc.app.dm
        queuesConfig = dm.get_config('queues')
        clusterName = kwargs.get('cluster_name') or next(iter(queuesConfig))
        queuesConf = queuesConfig[clusterName]
        missing = None

        if 'data_folder' in queuesConf:
            queuesLayout, jobsJson, usersData, accountsDetail, files = \
                _load_cluster_folder(queuesConf)
            if not files:
                missing = f"No data files found in {queuesConf['data_folder']}"
            newest = max(files, key=os.path.getmtime) if files else None
        else:
            queuesLayout, jobsJson, usersData, accountsDetail, jsonfile = \
                _load_cluster_json(queuesConf)
            newest = jsonfile if os.path.exists(jsonfile) else None
            if newest is None:
                missing = f"Data file not found: {jsonfile}"

        updated = Pretty.modified(newest, format=None) if newest else None

        labMaps = _build_cluster_lab_maps(dm)
        users = []
        for k, u in usersData.items():
            u['name'] = k
            u['lab'] = _lab_label_for_account(k, *labMaps)
            users.append(u)
        users.sort(key=lambda u: (u['cores'], u['gpus'], u['jobs']),
                   reverse=True)
        labs = _aggregate_labs_usage(users)

        # Per group and overall totals
        allHosts = []
        for group in queuesLayout:
            hosts = [jobsJson[n] for n in group['nodes']]
            allHosts.extend(hosts)
            group['stats'] = _group_stats(hosts, group.get('pending'))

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
