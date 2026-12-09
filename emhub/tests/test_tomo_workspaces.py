
import os
import json
import tempfile
import unittest

from emhub.data.content.dc_tomo import (update_tomo_workspaces,
                                        _get_tomo_project_job_counts)


class TestTomoWorkspaces(unittest.TestCase):
    """ Workspaces of tomo projects, shown as tags in the projects list. """

    def test_color(self):
        wss = update_tomo_workspaces([], 'create', name='A', entries=[3, 3, 4],
                                     color='#3B82F6')
        self.assertEqual(wss, [{'id': 1, 'name': 'A', 'entries': [3, 4],
                                'color': '#3b82f6'}])
        # Without a color the workspace keeps the one it had
        wss = update_tomo_workspaces(wss, 'rename', id=1, name='B')
        self.assertEqual(wss[0]['color'], '#3b82f6')
        wss = update_tomo_workspaces(wss, 'rename', id=1, name='B', color='#ef4444')
        self.assertEqual((wss[0]['name'], wss[0]['color']), ('B', '#ef4444'))
        with self.assertRaisesRegex(Exception, 'Invalid color'):
            update_tomo_workspaces(wss, 'rename', id=1, name='B', color='red')

    def test_job_counts(self):
        with tempfile.TemporaryDirectory() as path:
            rows = [('External/job001', 'Succeeded'), ('External/job002', 'Running'),
                    ('External/job003', 'Scheduled'), ('External/job004', 'Failed'),
                    ('External/job005', 'Launched')]
            with open(os.path.join(path, 'default_pipeline.star'), 'w') as f:
                f.write("\ndata_pipeline_general\n\n_rlnPipeLineJobCounter 6\n\n"
                        "data_pipeline_processes\n\nloop_\n"
                        "_rlnPipeLineProcessName #1\n_rlnPipeLineProcessAlias #2\n"
                        "_rlnPipeLineProcessTypeLabel #3\n_rlnPipeLineProcessStatusLabel #4\n")
                for job, status in rows:
                    f.write(f"{job}/ None python {status}\n")
            # A saved job (Scheduled in the pipeline) and a launched job
            # that has finished (RELION exit marker)
            os.makedirs(os.path.join(path, '.emhub'))
            with open(os.path.join(path, '.emhub', 'project.json'), 'w') as f:
                json.dump({'jobs': {'External/job003': {'status': 'Saved'}}}, f)
            os.makedirs(os.path.join(path, 'External', 'job005'))
            open(os.path.join(path, 'External', 'job005',
                              'RELION_JOB_EXIT_SUCCESS'), 'w').close()

            counts = _get_tomo_project_job_counts(path)
            self.assertEqual(counts, {'total': 5, 'finished': 2, 'running': 1,
                                      'failed': 1, 'aborted': 0, 'saved': 1})

        self.assertEqual(_get_tomo_project_job_counts('')['total'], 0)


if __name__ == '__main__':
    unittest.main()
