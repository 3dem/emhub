""" Tests for the data of the Cluster page (dc_cluster). """

import os
import json
import shutil
import tempfile
import unittest

from emhub.data.content.dc_cluster import (_load_cluster_folder,
                                           _load_cluster_json, _group_stats,
                                           _aggregate_labs_usage)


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


if __name__ == '__main__':
    unittest.main()
