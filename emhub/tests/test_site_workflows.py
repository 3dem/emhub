"""
Built-in and site workflows in EMhub, with a site emwrap config folder
(EMWRAP_CONFIG is the path of its emwrap_config.json): built-in workflows
are never changed (saving one makes a site copy that overrides it), site
copies can be deleted (revert to the built-in one), and the Workflows and
Configuration pages show where each item comes from.

    python -m unittest emhub.tests.test_site_workflows
"""

import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from emwrap.base import ProcessingConfig

from emhub.data import DataManager
from emhub.data.imports.test import TestData
from emhub.tests.test_api_permissions import TEST_JSON

WID = 'apof-warp-tutorial-part1'
_instance = None


def setUpModule():
    """ An EMhub instance with the test dataset (its own one: other test
    modules remove theirs when they finish). """
    global _instance
    _instance = tempfile.mkdtemp(prefix='emhub-site-workflows-test-')
    dm = DataManager(_instance, cleanDb=True)
    TestData(dm, TEST_JSON, fix_dates=True)
    dm.close()


def tearDownModule():
    shutil.rmtree(_instance, ignore_errors=True)


def _reset_config():
    ProcessingConfig._config = None
    ProcessingConfig._config_loaded = None
    ProcessingConfig._config_sig = None
    ProcessingConfig._merged = None
    ProcessingConfig._merged_key = None


class TestSiteWorkflows(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        os.environ['EMHUB_INSTANCE'] = _instance
        from emhub import create_app
        cls.app = create_app({'TESTING': True, 'SECRET_KEY': 'test'})
        users = cls.app.dm.get_users()
        cls.f = {
            'manager_id': next(u for u in users
                               if u.is_manager and not u.is_admin).id,
            'user_id': next(u for u in users
                            if u.roles == ['user'] and u.is_active).id,
            'admin_id': next(u for u in users if u.is_admin).id,
        }

    def setUp(self):
        self.site = tempfile.mkdtemp(prefix='emhub-site-config-')
        self.addCleanup(shutil.rmtree, self.site, ignore_errors=True)
        self.site_file = os.path.join(self.site, 'emwrap_config.json')
        self.write(self.site_file, {'jobs': {'emw-maskseg': {'visible': False}},
                                    'programs': {'X': {'launcher': '/bin/ls'}}})
        patcher = mock.patch.dict(os.environ, {'EMWRAP_CONFIG': self.site_file})
        patcher.start()
        self.addCleanup(patcher.stop)
        _reset_config()
        self.addCleanup(_reset_config)
        self.builtin_file = os.path.join(ProcessingConfig.get_workflows_dir(),
                                         f'{WID}.json')
        self.site_wf = os.path.join(self.site, 'workflows', f'{WID}.json')

    def write(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(data if isinstance(data, str) else json.dumps(data))
        st = os.stat(path)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1000))

    def client(self, user_key):
        client = self.app.test_client()
        with client.session_transaction() as sess:
            sess['_user_id'] = str(self.f[user_key])
            sess['_fresh'] = True
        return client

    def call(self, user_key, method, attrs):
        r = self.client(user_key).post(f'/api/{method}', json={'attrs': attrs})
        self.assertEqual(r.status_code, 200)
        return json.loads(r.data)

    def content(self, content_id, **kwargs):
        r = self.client('manager_id').get('/get_content',
                                          query_string=dict(content_id=content_id,
                                                            **kwargs))
        self.assertEqual(r.status_code, 200)
        return r.data.decode()

    def save(self, category, name='Changed'):
        return self.call('manager_id', 'update_emwrap_workflow', {
            'workflow_id': WID, 'category': category, 'name': name,
            'jobs': []})

    def test_save_builtin_makes_site_copy(self):
        with open(self.builtin_file) as f:
            builtin = f.read()
        result = self.save('builtin')
        self.assertNotIn('error', result)
        self.assertTrue(result['workflow']['site_copy'])
        self.assertEqual(result['workflow']['category'], 'site')
        self.assertEqual(result['workflow']['workflow_file'], self.site_wf)
        with open(self.builtin_file) as f:
            self.assertEqual(f.read(), builtin)
        self.assertEqual(ProcessingConfig.get_workflow(WID)['name'], 'Changed')

        # A second copy is not made: the site one is edited instead
        self.assertIn('already a site copy', self.save('builtin')['error'])
        result = self.save('site', 'Changed again')
        self.assertNotIn('error', result)
        self.assertNotIn('site_copy', result['workflow'])
        self.assertEqual(ProcessingConfig.get_workflow(WID)['name'], 'Changed again')

    def test_builtin_editor_reads_builtin(self):
        from emhub.data.workflow_widget import WorkflowEditor
        self.save('builtin', 'Site copy')
        editor = WorkflowEditor(WID)  # built-in (no folder)
        self.assertEqual(editor.workflow_path, self.builtin_file)
        self.assertNotEqual(editor.load().get('name'), 'Site copy')
        # Without a category, a site copy overrides the built-in one
        self.assertEqual(ProcessingConfig.get_workflow(WID)['name'], 'Site copy')

    def test_delete_site_workflow(self):
        self.save('builtin')
        self.assertIn('error', self.call('user_id', 'delete_workflow',
                                         {'workflow_id': WID, 'category': 'site'}))
        self.assertIn('Only site', self.call('manager_id', 'delete_workflow',
                                             {'workflow_id': WID, 'category': 'project'})['error'])
        result = self.call('manager_id', 'delete_workflow',
                           {'workflow_id': WID, 'category': 'site'})
        self.assertEqual(result['workflow']['deleted'], self.site_wf)
        self.assertFalse(os.path.exists(self.site_wf))
        self.assertEqual(ProcessingConfig.get_workflow_file(WID), self.builtin_file)
        self.assertIn('not found', self.call('manager_id', 'delete_workflow',
                                             {'workflow_id': WID, 'category': 'site'})['error'])

    def test_workflows_page(self):
        self.save('builtin')
        html = self.content('processing_tomo_workflows')
        self.assertIn(os.path.join(self.site, 'workflows'), html)
        self.assertIn('Overridden by site', html)
        self.assertIn('Overrides built-in', html)
        self.assertIn('Revert to the built-in workflow', html)
        html = self.content('processing_tomo_workflows', workflow_id=WID,
                            category='builtin')
        self.assertIn('Built-in (overridden by site)', html)

    def config_view(self, html):
        """ The layers passed to the page script (var cfgView = ...;). """
        start = html.index('var cfgView = ') + len('var cfgView = ')
        return json.JSONDecoder().raw_decode(html[start:])[0]

    def test_config_page(self):
        self.write(os.path.join(self.site, 'forms', 'no-such-job.json'), '{}')
        self.write(self.site_wf, {'title': 'Site copy', 'jobs': []})
        self.write(os.path.join(self.site, 'scripts', 'run.sh'), 'echo site-script')
        html = self.content('emwrap_config')
        self.assertIn('id="cf-cfg"', html)
        for gone in ('cf-env', 'cf-files', 'cf-search'):  # own page, a pill, removed
            self.assertNotIn(f'id="{gone}"', html)
        self.assertIn(self.site_file, html)  # the Site card
        effective, builtin, site = self.config_view(html)['layers']

        # The files of each layer: the site ones, the built-in ones and the
        # ones used (the site workflow overrides the built-in one)
        files = {l['id']: {r['name']: r for r in l['sections']['files']}
                 for l in (effective, builtin, site)}
        form = files['site']['no-such-job.json']
        self.assertEqual((form['status'], form['kind'], form['category']),
                         ('error', 'form', 'site'))
        self.assertIn('no job with id no-such-job', form['details'])
        self.assertEqual(files['site'][f'{WID}.json']['origin'], 'builtin+site')
        used = files['effective'][f'{WID}.json']
        self.assertEqual((used['category'], used['value']), ('site', self.site_wf))
        self.assertEqual(files['builtin'][f'{WID}.json']['value'], self.builtin_file)
        self.assertEqual(files['builtin']['emw-import-ts.json']['status'], 'ok')
        self.assertNotIn('no-such-job.json', files['builtin'])
        self.assertEqual(files['builtin']['aretomo2.sh.template']['kind'], 'script')
        self.assertNotIn('aretomo2.sh.template', files['effective'])  # templates are not used
        self.assertEqual(files['site']['run.sh']['kind'], 'script')

        # The text of a file, managers only, from the config folders only
        read = {'kind': 'workflow', 'category': 'site', 'name': f'{WID}.json'}
        self.assertIn('Site copy', self.call('manager_id', 'get_emwrap_config_file',
                                             read)['file']['text'])
        self.assertIn('error', self.call('user_id', 'get_emwrap_config_file', read))
        script = {'kind': 'script', 'category': 'site', 'name': 'run.sh'}
        self.assertEqual(self.call('manager_id', 'get_emwrap_config_file',
                                   script)['file']['text'], 'echo site-script')
        for name in ('../emwrap_config.json', 'emwrap_config.json', '.hidden.json'):
            self.assertIn('error', self.call('manager_id', 'get_emwrap_config_file',
                                             dict(read, name=name)))
        jobs = {r['name']: r for r in effective['sections']['jobs']}
        self.assertEqual(jobs['emw-maskseg']['origin'], 'builtin+site')
        self.assertEqual(jobs['emw-import-ts']['package'], 'emwrap')
        self.assertEqual(site['file'], self.site_file)
        self.assertIn('"emw-maskseg"', site['text'])

        # A syntax error in the site file: the page shows it in the site
        # layer, the built-in one is still there
        self.write(self.site_file, '{"jobs": ')
        html = self.content('emwrap_config')
        effective, builtin, site = self.config_view(html)['layers']
        self.assertIn('Invalid JSON', site['error'])
        self.assertIsNotNone(effective['error'])
        self.assertTrue(builtin['sections']['jobs'])

    def test_config_edit(self):
        """ Editing the site layer from the EMwrap page: admins only, every
        save checked, a stale signature refused. """
        from emwrap.base.config_edit import file_sig
        html = self.content('emwrap_config')  # manager: read-only page
        self.assertIn('var cfgCanEdit = false', html)
        self.assertNotIn('id="cf-add"', html)

        sig = file_sig(self.site_file)
        text = json.dumps({'programs': {'X': {'launcher': '/bin/ls'}}})
        save = {'text': text, 'signature': sig}
        for user in ('manager_id', 'user_id'):
            r = self.call(user, 'save_emwrap_site_config', save)
            self.assertIn('Only admins', r['error'])
            r = self.call(user, 'save_emwrap_config_file',
                          {'kind': 'script', 'name': 'x.sh', 'text': 'x'})
            self.assertIn('Only admins', r['error'])
        self.assertEqual(file_sig(self.site_file), sig)

        r = self.call('admin_id', 'validate_emwrap_site_config', {'text': '{"programs": '})
        self.assertFalse(r['result']['ok'])
        r = self.call('admin_id', 'save_emwrap_site_config', {'text': '{"programs": ', 'signature': sig})
        self.assertIn('Not saved', r['error'])
        r = self.call('admin_id', 'save_emwrap_site_config', save)['result']
        self.assertTrue(r['ok'])
        self.assertIn('error', self.call('admin_id', 'save_emwrap_site_config', save))  # stale
        r = self.call('admin_id', 'update_emwrap_site_entry', {
            'section': 'programs', 'name': 'Y', 'value': {'launcher': '/bin/ls'},
            'signature': r['sig']})['result']
        with open(self.site_file) as f:
            self.assertIn('Y', json.load(f)['programs'])

        # Files: create a script, then the page links it to its program
        r = self.call('admin_id', 'save_emwrap_config_file',
                      {'kind': 'script', 'name': 'x.sh', 'text': 'echo x'})['result']
        self.assertIsNone(r['warning'])
        script = r['path']
        r = self.call('admin_id', 'update_emwrap_site_entry', {
            'section': 'programs', 'name': 'X', 'value': {'launcher': script},
            'signature': file_sig(self.site_file)})
        self.assertIn('result', r)
        html = self.client('admin_id').get('/get_content', query_string={
            'content_id': 'emwrap_config'}).data.decode()
        self.assertIn('var cfgCanEdit = true', html)
        effective = self.config_view(html)['layers'][0]
        programs = {p['name']: p for p in effective['sections']['programs']}
        self.assertEqual(programs['X']['scripts'], ['x.sh'])
        r = self.call('admin_id', 'undo_emwrap_config_save', {'kind': 'config'})
        self.assertIn('result', r)

    def test_queue_editor(self):
        """ The queues of the EMwrap page: each row with its check, the
        presets for a new queue, and a queue that can not submit refused. """
        from emwrap.base.config_edit import file_sig
        template = os.path.join(self.site, 'scripts', 'q.txt')
        self.write(template, '#Q {queue_name} {mem}\n{command}\n')
        queue = {'name': 'q1', 'template': template, 'submit': '/bin/echo {job_script}',
                 'cancel': '/bin/echo {job_id}'}
        self.write(self.site_file, {'queues': [{'name': 'None'}, queue]})
        html = self.client('admin_id').get('/get_content', query_string={
            'content_id': 'emwrap_config'}).data.decode()
        self.assertIn('var cfgPresets = ', html)
        self.assertIn('id="cf-qform"', html)
        # emhub.js replaces window.confirm with an async dialog (heading, question, labels, callback)
        self.assertNotRegex(html, r"!\s*confirm\(|return confirm\(")
        queues = {q['name']: q for q in self.config_view(html)['layers'][0]['sections']['queues']}
        check = queues['q1']['queue']
        self.assertEqual(queues['q1']['status'], 'warning')
        self.assertEqual({p['name']: p['source'] for p in check['placeholders']},
                         {'queue_name': 'builtin', 'mem': 'unknown',
                          'command': 'builtin'})
        self.assertEqual(check['scripts'], {'template': 'q.txt'})

        site = {'queues': [{'name': 'None'}, dict(queue, submit='/bin/echo')]}
        r = self.call('admin_id', 'validate_emwrap_site_config', {'text': json.dumps(site)})
        self.assertFalse(r['result']['ok'])
        self.assertTrue(any(i['field'] == 'submit' for i in r['result']['queues']['q1']['issues']))
        r = self.call('admin_id', 'save_emwrap_site_config', {
            'text': json.dumps(site), 'signature': file_sig(self.site_file)})
        self.assertIn("must use {job_script}", r['error'])
        site['queues'][1] = dict(queue, params=[{'name': 'mem', 'default': 100}])
        r = self.call('admin_id', 'save_emwrap_site_config', {
            'text': json.dumps(site), 'signature': file_sig(self.site_file)})
        self.assertTrue(r['result']['ok'])
        self.assertEqual(r['result']['queues']['q1']['issues'], [])

    def test_queue_dry_run(self):
        template = os.path.join(self.site, 'scripts', 'q.txt')
        self.write(template, '#Q {queue_name} -n {cpus} mem={mem}\n{command}\n')
        queue = {'name': 'q1', 'template': template, 'submit': '/bin/echo {job_script}',
                 'cancel': '/bin/echo {job_id}', 'params': [{'name': 'mem', 'default': 100}]}
        self.write(self.site_file, {'queues': [queue]})
        attrs = {'name': 'q1', 'cpus': 4, 'gpus': 0, 'params': {'mem': 200}}
        # Managers can run it (nothing is written), users can not
        self.assertIn('error', self.call('user_id', 'dry_run_emwrap_queue', attrs))
        r = self.call('manager_id', 'dry_run_emwrap_queue', attrs)['result']
        self.assertTrue(r['ok'])
        self.assertIn('#Q q1 -n 4 mem=200', r['script'])
        self.assertTrue(r['submit_cmd'].startswith('/bin/echo '))
        self.assertFalse(os.path.exists(os.path.join(self.site, '.queue-tests')))
        # The queue of a site config not saved yet: errors stop the run
        text = json.dumps({'queues': [dict(queue, submit='/bin/echo')]})
        r = self.call('admin_id', 'dry_run_emwrap_queue', dict(attrs, text=text))['result']
        self.assertFalse(r['ok'])
        self.assertEqual([s['status'] for s in r['steps']], ['error', 'skipped', 'skipped'])
        self.assertIn('error', self.call('admin_id', 'dry_run_emwrap_queue',
                                         dict(attrs, name='missing')))

    def test_queue_test_job(self):
        """ The test job of a queue, with a fake scheduler that runs it. """
        import sys
        scripts = os.path.join(self.site, 'scripts')
        submit = os.path.join(scripts, 'submit.sh')
        self.write(submit, '#!/bin/bash\nbash "$1" > /dev/null 2>&1\necho 4242\n')
        os.chmod(submit, 0o755)
        self.write(os.path.join(scripts, 'q.txt'),
                   '#!/bin/bash\ncd {working_dir}\n{command} > {job_out} 2> {job_err}\n')
        queue = {'name': 'q1', 'template': '${SCRIPTS}/q.txt',
                 'submit': '${SCRIPTS}/submit.sh {job_script}', 'cancel': '/bin/echo {job_id}'}
        self.write(self.site_file, {
            'queues': [queue],
            'programs': {'EMWRAP': {'launcher': f'{sys.executable} -m emwrap.tomo --launch'}}})
        attrs = {'name': 'q1', 'cpus': 1, 'gpus': 0}
        for user in ('user_id', 'manager_id'):
            self.assertIn('error', self.call(user, 'submit_emwrap_queue_test', attrs))
        r = self.call('admin_id', 'submit_emwrap_queue_test', attrs)['result']
        self.assertEqual(r['job_id'], '4242')
        self.assertEqual(r['state'], 'done', r['steps'])
        # Managers see the test runs and their status, users do not
        self.assertIn('error', self.call('user_id', 'get_emwrap_queue_tests', {'name': 'q1'}))
        r2 = self.call('manager_id', 'get_emwrap_queue_tests',
                       {'name': 'q1', 'test_id': r['id']})['result']
        self.assertEqual([t['id'] for t in r2['tests']], [r['id']])
        self.assertIn('Computing environment', r2['status']['run_out'])
        self.assertIn('error', self.call('manager_id', 'delete_emwrap_queue_tests', {'name': 'q1'}))
        self.assertEqual(self.call('admin_id', 'delete_emwrap_queue_tests',
                                   {'name': 'q1'})['result']['deleted'], 1)
        self.assertEqual(os.listdir(os.path.join(self.site, '.queue-tests')), [])

    def test_environment_page(self):
        html = self.content('emhub_environment')
        self.assertIn('id="env-table"', html)
        for label in ('EMWRAP_CONFIG', 'EMH_HOME', 'SCRIPTS', 'emwrap'):
            self.assertIn(f'>{label}</td>', html)
        self.assertIn(self.site_file, html)
        self.assertIn('Site file', html)


if __name__ == '__main__':
    unittest.main()
