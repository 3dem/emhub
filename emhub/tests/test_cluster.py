""" Tests for the data of the Cluster page (dc_cluster). """

import os
import json
import shutil
import tempfile
import unittest

from emhub.data.content.dc_cluster import (_load_cluster_folder,
                                           _load_cluster_json, _group_stats,
                                           _aggregate_labs_usage,
                                           cluster_snapshot, usage_report,
                                           usage_report_lab)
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

        rows = usage_report_lab(dbc, 'lsf', start, end, 'Lab A')
        self.assertEqual([(x['account'], x['gpu_hours']) for x in rows],
                         [('ana', 10)])
        self.assertEqual(usage_report_lab(dbc, 'lsf', start, end, 'Lab A',
                                          group='CPU'), [])
        dbc.close()


if __name__ == '__main__':
    unittest.main()
