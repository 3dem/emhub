""" Tests for the data of the Cluster page (dc_cluster). """

import os
import json
import datetime as dt
import shutil
import tempfile
import unittest

from emhub.data.content.dc_cluster import (_load_cluster_folder,
                                           _load_cluster_json, _group_stats,
                                           _aggregate_labs_usage,
                                           cluster_snapshot, usage_report,
                                           usage_report_lab)
from emhub.data.content.report_data import hash_color, OTHERS_COLOR
from emhub.data.data_cluster import DataCluster
from emhub.data.cluster_snapshot import take_snapshot


def _write(folder, name, data):
    with open(os.path.join(folder, name), 'w') as f:
        json.dump(data, f)


class TestCluster(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.folder)

    def _lsf_conf(self):
        f = self.folder
        _write(f, 'gpu_lsf_nodes_infor.json', [
            {'name': 'g1', 'ncpus': 128, 'mem_in_gb': 1000, 'ngpus': 8,
             'gpu_type': 'A100', 'status': 'ok'},
            {'name': 'g2', 'ncpus': 128, 'mem_in_gb': 1000, 'ngpus': 8,
             'gpu_type': 'A100', 'status': 'ok'},
            {'name': 'g3', 'ncpus': 128, 'mem_in_gb': 1000, 'ngpus': 8,
             'gpu_type': 'A100', 'status': 'ok'}])
        _write(f, 'gpu_lsf_nodes_with_jobs_infor.json', [
            {'node_name': 'g1', 'status': 'ok', 'total_cpus': 128,
             'total_gpus': 8, 'total_mem_in_gb': 1000, 'njobs': 2,
             'ncpus_in_use': 20, 'ngpus_in_use': 3, 'memory_in_use': 50},
            {'node_name': 'g2', 'status': 'closed_FULL', 'total_cpus': 128,
             'total_gpus': 8, 'total_mem_in_gb': 1000, 'njobs': 4,
             'ncpus_in_use': 40, 'ngpus_in_use': 8, 'memory_in_use': 90},
            # Unavailable: no resources reported, but still some jobs
            {'node_name': 'g3', 'status': 'unavail', 'total_cpus': 0,
             'total_gpus': 0, 'total_mem_in_gb': 0, 'njobs': 1,
             'ncpus_in_use': 0, 'ngpus_in_use': 0, 'memory_in_use': 0}])
        _write(f, 'gpu_lsf_accounts_infor.json', [
            {'account_name': 'ana', 'n_running_jobs': 5, 'n_pending_jobs': 2,
             'n_cpus_used': 50, 'n_gpus_used': 10,
             'compute_nodes_list': 'g1 g2'},
            {'account_name': 'bo_sparc', 'n_running_jobs': 1,
             'n_pending_jobs': 0, 'n_cpus_used': 10, 'n_gpus_used': 1,
             'compute_nodes_list': 'g2 other'}])
        # The 'cpu' queue has no files: shown as an empty group
        return {'data_folder': f, 'layout': [
            {'id': 'a100', 'label': 'A100', 'queues': ['gpu']},
            {'id': 'cpu', 'label': 'CPU', 'queues': ['cpu']}]}

    def test_folder(self):
        layout, jobs, users, detail, files = _load_cluster_folder(
            self._lsf_conf())
        self.assertEqual(len(files), 3)
        self.assertEqual(layout[0]['nodes'], ['g1', 'g2', 'g3'])
        self.assertEqual(layout[1]['nodes'], [])
        self.assertEqual(layout[0]['pending'], 2)
        self.assertEqual([jobs[n]['state'] for n in ['g1', 'g2', 'g3']],
                         ['busy', 'full', 'down'])
        # Capacity of the unavailable node from the nodes file
        self.assertEqual(jobs['g3']['max_cores'], 128)
        self.assertEqual(jobs['g3']['max_gpus'], 8)
        self.assertEqual(sorted(jobs['g2']['accounts']), ['ana', 'bo_sparc'])
        self.assertEqual(users['ana']['pending'], 2)
        self.assertEqual(detail['bo_sparc'][0]['group'], 'A100')
        self.assertEqual(detail['bo_sparc'][0]['nodes'], ['g2', 'other'])

        stats = _group_stats([jobs[n] for n in layout[0]['nodes']], 2)
        # Down nodes do not count in the available resources
        self.assertEqual(stats['cores_total'], 256)
        self.assertEqual(stats['gpus_total'], 16)
        self.assertEqual(stats['gpus_used'], 11)
        self.assertEqual(stats['jobs'], 7)
        self.assertEqual(stats['states'],
                         {'busy': 1, 'full': 1, 'down': 1, 'idle': 0})

    def test_folder_missing(self):
        conf = self._lsf_conf()
        conf['data_folder'] = os.path.join(self.folder, 'missing')
        layout, jobs, users, detail, files = _load_cluster_folder(conf)
        self.assertEqual(files, [])
        self.assertEqual(jobs, {})

    def _slurm_conf(self, data=None):
        fn = os.path.join(self.folder, 'slurm.json')
        if data is not None:
            _write(self.folder, 'slurm.json', data)
        specs = {'CPUs': 72, 'MEM': 500,
                 'GPUs': {'V100': {'count': 8, 'memory': '32768 MiB'}}}
        return {'json': fn, 'layout': [
            {'id': 'v100', 'label': 'V100', 'specs': specs,
             'nodes': ['w5', 'w6']}]}

    def test_json(self):
        job = {'account_name': 'staff', 'cpu_used': 2, 'gpu_used': 4,
               'compute_nodes_list': 'w5', 'general_state': 'running'}
        conf = self._slurm_conf({
            'nodes': [{'node_name': 'w6', 'status': 'down',
                       'memory_in_use': 0, 'total_mem_in_gb': 501}],
            'jobs': [dict(job, jobID=1), dict(job, jobID=2),
                     dict(job, jobID=3, compute_nodes_list='elsewhere')]})
        layout, jobs, users, detail, jsonfile = _load_cluster_json(conf)
        self.assertEqual(jobs['w5']['jobs'], 2)
        self.assertEqual(jobs['w5']['used_gpus'], 8)
        self.assertEqual(jobs['w5']['state'], 'full')
        self.assertEqual(jobs['w6']['state'], 'down')
        self.assertEqual(jobs['w6']['max_mem'], 501)
        self.assertEqual(users['staff']['jobs'], 2)
        self.assertEqual(detail['staff'][0]['nodes'], ['w5'])
        self.assertEqual(detail['staff'][0]['group'], 'V100')

    def test_json_missing(self):
        layout, jobs, users, detail, jsonfile = _load_cluster_json(
            self._slurm_conf())
        self.assertFalse(os.path.exists(jsonfile))
        self.assertEqual(jobs['w5']['state'], 'idle')
        self.assertEqual(len(users), 0)

    def test_labs(self):
        users = [{'name': 'ana', 'lab': 'Lab A', 'jobs': 2, 'pending': 1,
                  'cores': 10, 'gpus': 1},
                 {'name': 'a_sparc', 'lab': 'Lab A', 'jobs': 1, 'pending': 0,
                  'cores': 5, 'gpus': 2},
                 {'name': 'bo', 'lab': 'Lab B', 'jobs': 1, 'pending': 0,
                  'cores': 30, 'gpus': 0}]
        labs = _aggregate_labs_usage(users)
        self.assertEqual([l['name'] for l in labs], ['Lab B', 'Lab A'])
        self.assertEqual(labs[1]['cores'], 15)
        self.assertEqual(labs[1]['pending'], 1)
        self.assertEqual(labs[1]['accounts'], ['ana', 'a_sparc'])

    def _set_mtime(self, t):
        for fn in os.listdir(self.folder):
            os.utime(os.path.join(self.folder, fn), (t, t))

    def test_snapshot(self):
        conf = self._lsf_conf()
        labs = {'ana': 'Lab A', 'bo_sparc': 'Lab B'}
        snap = cluster_snapshot(conf, labs.get)
        usage = {u['account']: u for u in snap['usage']}
        self.assertEqual(usage['ana']['lab'], 'Lab A')
        self.assertEqual(usage['ana']['queue'], 'gpu')
        self.assertEqual(usage['ana']['group'], 'A100')
        self.assertEqual((usage['ana']['jobs'], usage['ana']['pending'],
                          usage['ana']['cores'], usage['ana']['gpus']),
                         (5, 2, 50, 10))
        cap = {c['group']: c for c in snap['capacity']}
        self.assertEqual(cap['A100']['nodes'], 3)
        self.assertEqual(cap['A100']['nodes_down'], 1)
        self.assertEqual(cap['A100']['gpus_total'], 16)
        self.assertEqual(cap['CPU']['nodes'], 0)

        # Single JSON file: per account and group, pending not known
        job = {'account_name': 'staff', 'cpu_used': 2, 'gpu_used': 4,
               'compute_nodes_list': 'w5', 'general_state': 'running'}
        jsonConf = self._slurm_conf({'jobs': [dict(job, jobID=1),
                                              dict(job, jobID=2)]})
        snap = cluster_snapshot(jsonConf)
        self.assertEqual(snap['usage'], [{
            'account': 'staff', 'lab': 'staff', 'group': 'V100',
            'queue': 'V100', 'jobs': 2, 'cores': 4, 'gpus': 8,
            'pending': None}])
        # No data file
        self.assertIsNone(cluster_snapshot({'json': '/missing.json',
                                            'layout': []}))

    def test_take_snapshot(self):
        conf = self._lsf_conf()
        dbc = DataCluster(os.path.join(self.folder, 'emhub-cluster.sqlite'))
        t0 = 1_800_000_000
        self._set_mtime(t0)
        status, snap, seconds = take_snapshot(dbc, 'lsf', conf, first_seconds=600)
        self.assertEqual((status, seconds), ('stored', 600))
        # Same data: skipped
        self.assertEqual(take_snapshot(dbc, 'lsf', conf)[0], 'unchanged')
        # 10 minutes later
        self._set_mtime(t0 + 600)
        self.assertEqual(take_snapshot(dbc, 'lsf', conf)[2], 600)
        # After a 3 hours gap only max_gap is counted
        self._set_mtime(t0 + 600 + 3 * 3600)
        self.assertEqual(take_snapshot(dbc, 'lsf', conf, max_gap=1800)[2], 1800)
        # Dry run does not store
        self._set_mtime(t0 + 600 + 3 * 3600 + 600)
        self.assertEqual(take_snapshot(dbc, 'lsf', conf, dry_run=True)[0],
                         'dry-run')
        self.assertEqual(len(dbc.get_samples('lsf')), 3)

        # 600 + 600 + 1800 seconds = 0.8 hours
        self.assertAlmostEqual(dbc.total_hours('lsf'), 0.8333, places=3)
        labs = {r['account']: r for r in dbc.usage_totals('lsf', by='account')}
        self.assertAlmostEqual(labs['ana']['gpu_hours'], 10 * 0.8333, places=1)
        self.assertAlmostEqual(labs['ana']['core_hours'], 50 * 0.8333, places=1)
        self.assertEqual(labs['ana']['jobs_avg'], 5)
        self.assertEqual(labs['ana']['pending_avg'], 2)
        byGroup = dbc.usage_totals('lsf', by=('account', 'group'))
        self.assertEqual({(r['account'], r['group']) for r in byGroup},
                         {('ana', 'A100'), ('bo_sparc', 'A100')})
        cap = {c['group']: c for c in dbc.capacity_totals('lsf')}
        # 11 of 16 GPUs used in the available nodes
        self.assertEqual(cap['A100']['gpus_pct'], 68.8)
        self.assertEqual(dbc.usage_totals('other'), [])
        dbc.close()

    def test_usage_report(self):
        import datetime as dt
        dbc = DataCluster(os.path.join(self.folder, 'emhub-cluster.sqlite'))
        utc = dt.timezone.utc
        day1 = dt.datetime(2026, 3, 2, 10, tzinfo=utc)

        def _add(t, usage, gpus_used):
            dbc.add_sample('lsf', t, 3600, usage, [
                {'group': 'A100', 'nodes': 2, 'nodes_down': 0,
                 'cores_total': 100, 'cores_used': 30, 'gpus_total': 8,
                 'gpus_used': gpus_used, 'jobs': 2, 'pending': 1},
                {'group': 'CPU', 'nodes': 1, 'nodes_down': 0,
                 'cores_total': 50, 'cores_used': 10, 'gpus_total': 0,
                 'gpus_used': 0, 'jobs': 1, 'pending': 0}])

        a = {'account': 'ana', 'lab': 'Lab A', 'group': 'A100', 'queue': 'gpu',
             'jobs': 1, 'pending': 1, 'cores': 20, 'gpus': 4}
        b = {'account': 'bo', 'lab': 'Lab B', 'group': 'CPU', 'queue': 'cpu',
             'jobs': 1, 'pending': 0, 'cores': 10, 'gpus': 0}
        _add(day1, [a, b], 4)
        _add(day1 + dt.timedelta(hours=1), [dict(a, gpus=2, cores=10)], 2)
        _add(day1 + dt.timedelta(days=1), [a], 4)

        start = dt.datetime(2026, 3, 1, tzinfo=utc)
        end = dt.datetime(2026, 3, 8, tzinfo=utc)
        r = usage_report(dbc, 'lsf', start, end, 'day', lambda h: h.date(),
                         groups_order=['A100', 'CPU'])
        labs = {x['lab']: x for x in r['labs']}
        self.assertEqual(labs['Lab A']['gpu_hours'], 10)
        self.assertEqual(labs['Lab A']['core_hours'], 50)
        self.assertEqual(labs['Lab B']['core_hours'], 10)
        self.assertEqual(r['labs'][0]['lab'], 'Lab A')  # by GPU-hours
        self.assertEqual(labs['Lab A']['jobs_avg'], 1)  # 3 of 3 hours
        self.assertEqual(r['total']['covered_hours'], 3)
        self.assertEqual(len(r['columns']), 7)
        cols = {c['key']: c for c in r['columns']}
        self.assertEqual(cols['2026-03-02']['total'], 6)
        self.assertEqual(cols['2026-03-03']['total'], 4)
        self.assertEqual(cols['2026-03-04']['covered'], 0)
        groups = {g['group']: g for g in r['group_rows']}
        self.assertEqual(groups['A100']['gpus_pct'], 100 * 10 / 24)
        self.assertEqual(groups['A100']['resource'], 'gpus')
        self.assertEqual(groups['CPU']['resource'], 'cores')  # no GPUs
        self.assertEqual(r['groups'], ['A100', 'CPU'])

        # Only one group, by core-hours
        r = usage_report(dbc, 'lsf', start, end, 'month', lambda h: h.date(),
                         metric='cores', group='CPU')
        self.assertEqual([x['lab'] for x in r['labs']], ['Lab B'])
        self.assertEqual(r['columns'][0]['total'], 10)
        self.assertEqual(r['total']['cores_pct'], 20)

        # Fixed lab colours, whatever the metric, group or labs shown
        colors = {'Lab A': '#123456', 'Lab B': '#654321'}
        r1 = usage_report(dbc, 'lsf', start, end, 'day', lambda h: h.date(),
                          lab_color=colors.get)
        r2 = usage_report(dbc, 'lsf', start, end, 'month', lambda h: h.date(),
                          metric='cores', group='CPU', lab_color=colors.get)
        self.assertEqual(r1['colors']['Lab B'], '#654321')
        self.assertEqual(r2['colors']['Lab B'], '#654321')
        self.assertEqual(r1['colors']['Lab A'], '#123456')
        self.assertEqual(r1['colors']['Others'], OTHERS_COLOR)
        self.assertEqual({s['lab']: s['color'] for s in r1['series']},
                         colors)
        # Default: the hash colour of the lab name
        self.assertEqual(r['colors']['Lab B'], hash_color('Lab B'))

        rows = usage_report_lab(dbc, 'lsf', start, end, 'Lab A')
        self.assertEqual([(x['account'], x['gpu_hours']) for x in rows],
                         [('ana', 10)])
        self.assertEqual(usage_report_lab(dbc, 'lsf', start, end, 'Lab A',
                                          group='CPU'), [])
        dbc.close()


def _acct_line(job_id, user, queue, cores, submit, start, end, hosts,
               gpu=None):
    """ A JOB_FINISH record of lsb.acct with the fields read by the backfill
    (the rest as in the real records, shortened). """
    q = lambda s: '"%s"' % s.replace('"', '""')
    fields = ['"JOB_FINISH"', '"10.14"', str(end), str(job_id), '1111',
              '33816627', str(cores), str(submit), '0', '0', str(start),
              q(user), q(queue), q('rusage[mem=16000] span[hosts=1]'),
              '""', '""', '"login1"', q('/research/x y'), '""',
              '"out.%J"', '"err.%J"', q(f'{submit}.{job_id}'),
              '0', str(len(hosts))] + [q(h) for h in hosts]
    fields += ['64', '60.0', '"name"',
               q('#!/bin/bash;#BSUB -gpu "num=9/host";cmd num=7')]
    fields += ['1060', '"hpcf"']
    if gpu:
        fields += ['1042', q(gpu)]
    fields += ['0', '-1', '""']
    return ' '.join(fields) + '\n'


class TestClusterBackfill(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.folder)

    def test_parse(self):
        from emhub.data.cluster_snapshot import parse_line, job_alloc
        line = _acct_line(42, 'ana_sparc', 'cryoem', 8, 1000, 1100, 5000,
                          ['n1'] * 6 + ['n2'] * 2,
                          gpu='num=2/host:mode=shared:gvendor=nvidia')
        job = parse_line(line)
        self.assertEqual(
            {k: job[k] for k in ['account', 'queue', 'cores', 'submit',
                                 'start', 'end', 'alloc']},
            {'account': 'ana_sparc', 'queue': 'cryoem', 'cores': 8,
             'submit': 1000, 'start': 1100, 'end': 5000,
             'alloc': [('n1', 6, 2), ('n2', 2, 2)]})
        self.assertTrue(job['gpu_request'].startswith('num=2/host'))
        # No -gpu request: no GPUs (num= in the script does not count)
        job = parse_line(_acct_line(43, 'bo', 'cryoem_cpu', 4, 1000, 1100,
                                    2000, ['c1'] * 4))
        self.assertEqual((job['alloc'], job['gpu_request']),
                         ([('c1', 4, 0)], ''))
        # Never started: no exec hosts
        job = parse_line(_acct_line(44, 'bo', 'cryoem', 4, 1000, 0, 2000, [],
                                    gpu='num=1/host'))
        self.assertEqual((job['start'], job['alloc']), (0, []))
        self.assertIsNone(parse_line('"JOB_NEW" "10.14" 1 2 3\n'))
        self.assertEqual(job_alloc('num=1', ['a', 'a', 'b']),
                         [('a', 2, 1), ('b', 1, 1)])
        self.assertEqual(job_alloc('num=1/task', ['a', 'a', 'b']),
                         [('a', 2, 2), ('b', 1, 1)])

    def _jobs_file(self):
        import gzip
        lines = [
            # Runs 2 samples (t=600, 1200), pending at t=0
            _acct_line(1, 'ana_sparc', 'cryoem', 8, 0, 300, 1500, ['g1'] * 8,
                       gpu='num=2/host'),
            # Runs 1 sample (t=1200) on the RTX queue
            _acct_line(2, 'bo', 'cryoem_rtx', 4, 100, 1200, 1800, ['r1'] * 4,
                       gpu='num=1/host'),
            # Never started, pending at t=600 and 1200
            _acct_line(3, 'bo', 'cryoem_cpu', 2, 500, 0, 1300, []),
            # cryoem queue on an old V100 node and an unknown one (t=600)
            _acct_line(4, 'ana_sparc', 'cryoem', 3, 1, 1, 700,
                       ['nodecem5', 'nodecem5', 'xyz7'], gpu='num=1/host'),
            # Not a cryo-EM queue
            _acct_line(5, 'ana', 'standard', 1, 0, 1, 1800, ['s1']),
        ]
        fn = os.path.join(self.folder, 'lsb.acct.cryo.gz')
        with gzip.open(fn, 'wt') as f:
            f.writelines(lines + lines[:1])  # a repeated record
        return fn

    def _host_groups(self):
        from emhub.data.cluster_snapshot import HostGroups
        return HostGroups(layout=[
            ('A100', ['cryo_core', 'cryoem'], {'g1': (128, 1)}),
            ('RTX', ['cryoem_rtx'], {'r1': (64, 8)}),
            ('CPU', ['cryoem_cpu'], {'c1': (64, 0)})])

    def _backfill(self, path, dbc=None):
        from emhub.data.cluster_snapshot import read_jobs, backfill
        stats = {}
        jobs = read_jobs([self._jobs_file()], stats=stats)
        dbc = dbc or DataCluster(path)
        labs = {'ana_sparc': 'Lab A', 'bo': 'Lab B'}
        result = backfill(dbc, 'lsf', jobs, self._host_groups(), start=0,
                          end=1800, lab_for=labs.get, step=600)
        return dbc, jobs, result, stats

    def test_groups(self):
        hg = self._host_groups()
        self.assertEqual([hg.of_host(h) for h in
                          ['g1', 'nodecem12', 'noderome101', 'nodex1']],
                         ['A100', 'V100', 'CPU (rome)', '?nodex'])
        self.assertEqual((hg.of_queue('cryoem'), hg.of_queue('cryo_old')),
                         ('A100', '?cryo_old'))
        self.assertEqual((hg.spec('nodecem3', 'gpus'),
                          hg.spec('nodecem3', 'cores')), (4, None))

    def test_sampling(self):
        dbc, jobs, result, stats = self._backfill(
            os.path.join(self.folder, 'bf.sqlite'))
        self.assertEqual(len(jobs), 4)  # 'standard' out, repeated once
        self.assertEqual(stats['requests'], {'num=2/host': 1, '-': 1,
                                             'num=1/host': 2})
        self.assertEqual(result['samples'], 4)  # t = 0, 600, 1200, 1800
        samples = dbc.get_samples('lsf')
        self.assertEqual([s.source for s in samples], ['lsb.acct'] * 4)
        self.assertEqual([s.seconds for s in samples], [600] * 4)

        def _rows(s):
            return {(u.account, u.queue, u.group): (u.lab, u.jobs, u.pending,
                                                    u.cores, u.gpus)
                    for u in s.usage}
        self.assertEqual(_rows(samples[0]), {
            ('ana_sparc', 'cryoem', 'A100'): ('Lab A', 0, 1, 0, 0)})
        # The cryoem job on old nodes has rows in their groups
        self.assertEqual(_rows(samples[1]), {
            ('ana_sparc', 'cryoem', 'A100'): ('Lab A', 1, 0, 8, 2),
            ('ana_sparc', 'cryoem', 'V100'): ('Lab A', 1, 0, 2, 1),
            ('ana_sparc', 'cryoem', '?xyz'): ('Lab A', 1, 0, 1, 1),
            ('bo', 'cryoem_rtx', 'RTX'): ('Lab B', 0, 1, 0, 0),
            ('bo', 'cryoem_cpu', 'CPU'): ('Lab B', 0, 1, 0, 0)})
        self.assertEqual(_rows(samples[2]), {
            ('ana_sparc', 'cryoem', 'A100'): ('Lab A', 1, 0, 8, 2),
            ('bo', 'cryoem_rtx', 'RTX'): ('Lab B', 1, 0, 4, 1),
            ('bo', 'cryoem_cpu', 'CPU'): ('Lab B', 0, 1, 0, 0)})
        self.assertEqual(_rows(samples[3]), {})

        cap = {c.group: c for c in samples[1].capacity}
        # 2 GPUs in use, capped at the 1 of the group
        self.assertEqual((cap['A100'].gpus_used, cap['A100'].cores_used,
                          cap['A100'].jobs, cap['A100'].nodes_down),
                         (1, 8, 1, 0))
        # Old groups: the hosts with jobs that day, V100 with 4 GPUs, the
        # unknown host with the most seen in use
        self.assertEqual((cap['V100'].nodes, cap['V100'].gpus_total,
                          cap['V100'].cores_total, cap['V100'].gpus_used),
                         (1, 4, 2, 1))
        self.assertEqual((cap['?xyz'].cores_total, cap['?xyz'].gpus_total),
                         (1, 1))
        self.assertEqual(set(result['hosts']), {'nodecem5', 'xyz7'})

        labs = {r['lab']: r for r in dbc.usage_totals('lsf')}
        # 2 x 2 GPUs (A100) + 2 x 1 GPU (V100, ?xyz) in 600 s samples
        self.assertAlmostEqual(labs['Lab A']['gpu_hours'], 6 * 600 / 3600,
                               places=2)
        self.assertAlmostEqual(labs['Lab B']['core_hours'], 4 * 600 / 3600,
                               places=2)
        # Running it again replaces the backfilled samples
        result = self._backfill(None, dbc)[2]
        self.assertEqual((result['samples'], result['replaced']), (4, 4))
        self.assertEqual(len(dbc.get_samples('lsf')), 4)
        dbc.close()

    def test_backfill_skips_snapshots(self):
        path = os.path.join(self.folder, 'emhub-cluster.sqlite')
        dbc = DataCluster(path)
        # A live snapshot covering (700, 1100]: skip the sample at 1200
        dbc.add_sample('lsf', dt.datetime.fromtimestamp(1100, dbc.timezone),
                       400, [], [])
        result = self._backfill(None, dbc)[2]
        self.assertEqual((result['samples'], result['skipped']), (3, 1))
        dbc.close()

    def test_merge(self):
        from emhub.data.cluster_snapshot import merge
        src = os.path.join(self.folder, 'bf.sqlite')
        self._backfill(src)[0].close()
        dstPath = os.path.join(self.folder, 'emhub-cluster.sqlite')
        dst = DataCluster(dstPath)
        tz = dst.timezone
        # A live snapshot covering (700, 1100]: the sample at 1200, that
        # covers (600, 1200], is skipped
        dst.add_sample('lsf', dt.datetime.fromtimestamp(1100, tz), 400, [], [])
        dst.close()
        self.assertEqual(merge(src, dstPath), {'lsf': (3, 1)})
        # Merging again copies nothing
        self.assertEqual(merge(src, dstPath), {'lsf': (0, 4)})
        dst = DataCluster(dstPath)
        samples = dst.get_samples('lsf')
        self.assertEqual([(s.data_time.timestamp(), s.source) for s in samples],
                         [(0, 'lsb.acct'), (600, 'lsb.acct'),
                          (1100, 'snapshot'), (1800, 'lsb.acct')])
        self.assertEqual(len(dst.get_samples('lsf', source='lsb.acct')), 3)
        self.assertEqual(len(samples[1].usage), 5)
        dst.close()

    def test_migrate_source(self):
        """ Files created before the 'source' column get it. """
        import sqlite3
        path = os.path.join(self.folder, 'old.sqlite')
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE cluster_samples (id INTEGER PRIMARY KEY, "
                    "cluster VARCHAR(64) NOT NULL, timestamp DATETIME NOT "
                    "NULL, data_time DATETIME NOT NULL, seconds INTEGER NOT "
                    "NULL)")
        con.execute("INSERT INTO cluster_samples VALUES (1, 'lsf', "
                    "'2026-01-01 00:00:00.000000', "
                    "'2026-01-01 00:00:00.000000', 600)")
        con.commit()
        con.close()
        dbc = DataCluster(path)
        self.assertEqual([s.source for s in dbc.get_samples('lsf')],
                         ['snapshot'])
        dbc.close()


if __name__ == '__main__':
    unittest.main()
