"""
New tomo projects from some jobs of another one (/api/check_export_jobs,
/api/create_project_from_jobs, /api/get_job_links, /api/release_export) and
the sharing permissions of processing projects: users an entry is shared
with as 'view-only' can only see it, 'editor' ones can change it.

    python -m unittest emhub.tests.test_project_from_jobs
"""

import json
import os
import shutil
import tempfile
import unittest
import unittest.mock

from emwrap.base.config import ProcessingConfig
from emwrap.base.project_data import ProjectData
from emwrap.base.project_manager import ProjectManager

from emhub.data import DataManager
from emhub.data.imports.test import TestData
from emhub.tests import test_api_permissions as tap

FORM = {'sections': [{'label': 'Input', 'params': [
    {'name': 'input', 'paramClass': 'PathParam'},
    {'name': 'value'},
]}]}

# Import (1) <- Align (2) <- Reconstruct (3)
JOBS = [
    ('External/job001', {'input': 'data/*.mrc', 'value': '1'}),
    ('External/job002', {'input': 'External/job001/out.star', 'value': '2'}),
    ('External/job003', {'input': 'External/job002/out.star', 'value': '3'}),
]

_patchers = []
_instance = None


def _create_instance():
    """ Own EMhub instance with the fixture of test_api_permissions (that
    module's instance is not shared: these tests change the database). """
    global _instance
    _instance = tempfile.mkdtemp(prefix='emhub-pfj-instance-')
    saved = dict(tap._fixture)
    try:
        dm = DataManager(_instance, cleanDb=True)
        TestData(dm, tap.TEST_JSON, fix_dates=True)
        tap._create_fixture(dm, _instance)
        dm.close()
        return _instance, dict(tap._fixture)
    finally:
        tap._fixture.clear()
        tap._fixture.update(saved)


def setUpModule():
    for name, value in [('get_job_form', FORM),
                        ('get_job_conf', {'output': 'External'})]:
        _patchers.append(unittest.mock.patch.object(
            ProcessingConfig, name, lambda jobType, v=value: v))
    _patchers.append(unittest.mock.patch.object(
        ProcessingConfig, 'validate_paths', lambda: False))
    for p in _patchers:
        p.start()


def tearDownModule():
    for p in _patchers:
        p.stop()
    if _instance:
        shutil.rmtree(_instance, ignore_errors=True)


def _source_project(root):
    """ A project with 3 succeeded jobs. """
    os.makedirs(root)
    raw = root + '_raw'
    os.makedirs(raw)
    os.symlink(raw, os.path.join(root, 'data'))
    pm = ProjectManager(root, create=True, verbose=0)
    for jobId, params in JOBS:
        job = pm.saveJob('test', params)
        assert job.id == jobId, job.id
        with pm._project_write('test launch'):
            pm._data.setJobStatus(jobId, ProjectData.STATUS_LAUNCHED)
            pm._persist_workflow()
        with open(pm.join(jobId, 'out.star'), 'w') as f:
            f.write('data_\n')
        open(pm.join(jobId, 'RELION_JOB_EXIT_SUCCESS'), 'w').close()
    pm.update()
    return pm


class TestProjectFromJobs(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        instance, cls.f = _create_instance()
        os.environ['EMHUB_INSTANCE'] = instance
        from emhub import create_app
        cls.app = create_app({'TESTING': True, 'SECRET_KEY': 'test'})
        cls.tmp = tempfile.mkdtemp(prefix='emhub-pfj-test-',
                                   dir=os.path.join(instance, 'processing'))
        cls.root = os.path.join(cls.tmp, 'Source')
        _source_project(cls.root)
        other_email = cls.call_as('manager_id', 'get_users', {
            'condition': f"id={cls.f['other_id']}", 'attrs': ['email']})[0]['email']
        cls.other_email = other_email
        result = cls.call_as('user_id', 'create_entry', {'attrs': {
            'project_id': cls.f['user_project_id'], 'type': 'tomo_processing',
            'title': 'Source project',
            'extra': {'data': {
                'processing_path': cls.root, 'data_path': '',
                'pixel_size': '1.08',
                'share_table': [{'user_email': other_email,
                                 'user_perms': 'view-only'}]}}}})
        assert 'error' not in result, result
        cls.entry_id = result['entry']['id']

    # ------------------------- helpers ---------------------------------------
    @classmethod
    def call_as(cls, user_key, method, data):
        client = cls.app.test_client()
        with client.session_transaction() as sess:
            sess['_user_id'] = str(cls.f[user_key])
            sess['_fresh'] = True
        r = client.post(f'/api/{method}', json=data)
        assert r.status_code == 200, r.status_code
        return json.loads(r.data)

    def wf(self, user_key, method, entry_id=None, **attrs):
        attrs['entry_id'] = entry_id or self.entry_id
        return self.call_as(user_key, method, {'attrs': attrs})

    def share(self, perms):
        result = self.call_as('user_id', 'update_entry_extra', {'attrs': {
            'id': self.entry_id, 'extra': {'data': {
                'processing_path': self.root, 'data_path': '',
                'pixel_size': '1.08',
                'share_table': [{'user_email': self.other_email,
                                 'user_perms': perms}]}}}})
        self.assertNotIn('error', result)

    def protocols(self, user_key, entry_id=None):
        return self.wf(user_key, 'get_session_workflow', entry_id,
                       widget=True)['workflow']

    # ------------------------- tests ----------------------------------------
    def test_project_from_jobs(self):
        # Only the jobs they need, and only who can edit the source
        check = self.wf('user_id', 'check_export_jobs',
                        run_ids=['External/job002'])['workflow']
        self.assertEqual(check['missing'], ['External/job001'])
        self.assertEqual(check['not_succeeded'], [])
        self.assertTrue(check['suggested_path'].endswith('Source_jobs'))

        target = os.path.join(self.tmp, 'Target')
        jobs = ['External/job001', 'External/job002']
        self.share('view-only')
        result = self.wf('other_id', 'create_project_from_jobs', run_ids=jobs,
                         processing_path=target, title='Target project')
        self.assertIn('error', result)
        self.assertFalse(os.path.lexists(target))

        result = self.wf('user_id', 'create_project_from_jobs',
                         run_ids=['External/job002'], processing_path=target)
        self.assertIn('also need', result['error'])
        self.assertFalse(os.path.lexists(target))

        result = self.wf('user_id', 'create_project_from_jobs', run_ids=jobs,
                         processing_path=target, title='Target project',
                         project_id=self.f['user_project_id'])
        self.assertNotIn('error', result, result)
        entry = result['workflow']['entry']
        self.assertEqual(entry['title'], 'Target project')
        self.assertEqual(entry['extra']['data']['source']['jobs'], jobs)
        for jobId in jobs:
            link = os.path.join(target, jobId)
            self.assertTrue(os.path.islink(link))
            self.assertEqual(os.path.realpath(link),
                             os.path.realpath(os.path.join(self.root, jobId)))
        protocols = result['workflow']['protocols']
        for jobId in jobs:
            self.assertEqual(len(protocols[jobId]['exportedTo']), 1)
        self.assertEqual(protocols['External/job003']['exportedTo'], [])

        # A folder that exists, or the same jobs again in another one
        result = self.wf('user_id', 'create_project_from_jobs', run_ids=jobs,
                         processing_path=target)
        self.assertIn('error', result)

        # Read-only in the new project
        new = self.protocols('user_id', entry['id'])
        for jobId in jobs:
            self.assertTrue(new[jobId]['readOnly'])
            self.assertEqual(new[jobId]['importedFrom']['source'], self.root)
            self.assertTrue(new[jobId]['importedFrom']['locked'])

        links = self.wf('user_id', 'get_job_links')['workflow']
        exports = links['exported']['External/job001']
        self.assertEqual(exports[0]['project']['entry_id'], entry['id'])
        exportId = exports[0]['id']

        # Locked in the source
        result = self.wf('user_id', 'delete_jobs', run_ids=['External/job002'])
        self.assertIn('other projects use them', json.dumps(result))

        # Release: only who can edit the source
        result = self.wf('other_id', 'release_export', export_id=exportId)
        self.assertIn('error', result)
        result = self.wf('user_id', 'release_export', export_id=exportId)
        self.assertNotIn('error', result, result)
        protocols = result['workflow']['protocols']
        self.assertEqual(protocols['External/job001']['exportedTo'], [])
        new = self.protocols('user_id', entry['id'])
        self.assertFalse(new['External/job001']['importedFrom']['locked'])
        self.assertTrue(new['External/job001']['readOnly'])

        # The suggested path skips the ones of other entries, also when
        # their folder was deleted (creating there would be refused)
        suggested = self.wf('user_id', 'check_export_jobs',
                            run_ids=jobs)['workflow']['suggested_path']
        result = self.wf('user_id', 'create_project_from_jobs', run_ids=jobs,
                         processing_path=suggested)
        self.assertNotIn('error', result, result)
        shutil.rmtree(suggested)
        check = self.wf('user_id', 'check_export_jobs',
                        run_ids=jobs)['workflow']
        self.assertEqual(check['suggested_path'], suggested + '2')
        protocols = self.protocols('user_id')
        self.assertEqual(protocols['External/job001']['exportedTo'], [])

    def test_source_defaults(self):
        # Values of the source to start the new project from
        check = self.wf('user_id', 'check_export_jobs',
                        run_ids=['External/job001'])['workflow']
        self.assertEqual(check['source_title'], 'Source project')
        self.assertEqual(check['acquisition'], {'pixel_size': '1.08'})
        self.assertEqual(check['source_data_path'],
                         os.path.realpath(self.root + '_raw'))

    def test_list_share_users(self):
        """ Active users with only id, name, email and lab, sorted by name,
        without the logged user. """
        users = self.call_as('user_id', 'list_share_users', {'attrs': {}})['users']
        me = self.f['user_id']
        self.assertTrue(users)
        self.assertNotIn(me, [u['id'] for u in users])
        for u in users:
            self.assertEqual(set(u), {'id', 'name', 'email', 'lab'})
            self.assertTrue(u['email'])
        names = [(u['name'] or u['email']).lower() for u in users]
        self.assertEqual(names, sorted(names))
        with self.app.app_context():
            by_id = {u.id: u for u in self.app.dm.get_users()}
            inactive = {i for i, u in by_id.items() if u.status != 'active'}
            self.assertFalse(inactive & {u['id'] for u in users})
            # The lab is the name of the user's PI (a PI is its own lab)
            self.assertTrue(any(u['lab'] for u in users))
            for u in users:
                pi = by_id[u['id']].get_pi()
                self.assertEqual(u['lab'], pi.name if pi is not None else '')
        # Nobody without a login
        r = self.app.test_client().post('/api/list_share_users', json={'attrs': {}})
        self.assertNotEqual(r.status_code, 200)

    def sharing(self, user_key, method='get_entry_sharing', **attrs):
        return self.wf(user_key, method, **attrs)

    def entry_data(self):
        entry = self.call_as('manager_id', 'get_entries', {
            'condition': f"id={self.entry_id}"})[0]
        return entry['extra']['data']

    def test_entry_sharing(self):
        """ The sharing of an entry is read and set (picking users) only
        by who can modify the entry; only the share_table changes. """
        self.share('view-only')
        other = self.other_email
        data = self.entry_data
        before = {k: v for k, v in data().items() if k != 'share_table'}

        rows = self.sharing('user_id')['sharing']['share_table']
        self.assertEqual([(r['user_email'], r['user_perms'], r['user_status'])
                          for r in rows], [(other, 'view-only', 'active')])
        self.assertEqual(set(rows[0]), {'user_email', 'user_perms', 'name',
                                        'lab', 'user_status'})

        # A user it is shared with (view-only or editor) can not see or
        # change who it is shared with
        for perms in ('view-only', 'editor'):
            self.share(perms)
            self.assertIn('error', self.sharing('other_id'))
            result = self.sharing('other_id', 'set_entry_sharing', share_table=[
                {'user_email': other, 'user_perms': 'editor'}])
            self.assertIn('error', result)
            self.assertEqual(data()['share_table'],
                             [{'user_email': other, 'user_perms': perms}])
        self.share('view-only')

        # Several users picked from list_share_users, with their permissions;
        # the email is stored as the user has it, once
        users = self.call_as('user_id', 'list_share_users', {'attrs': {}})['users']
        picked = [u['email'] for u in users if u['email'] != other][:2]
        self.assertEqual(len(picked), 2)
        table = ([{'user_email': other.upper(), 'user_perms': 'editor'}]
                 + [{'user_email': e, 'user_perms': 'view-only'} for e in picked]
                 + [{'user_email': f' {picked[0]} ', 'user_perms': 'editor'},
                    {'user_email': '', 'user_perms': 'view-only'}])
        result = self.sharing('user_id', 'set_entry_sharing', share_table=table)
        self.assertNotIn('error', result, result)
        expected = [{'user_email': other, 'user_perms': 'editor'},
                    {'user_email': picked[0], 'user_perms': 'editor'},
                    {'user_email': picked[1], 'user_perms': 'view-only'}]
        self.assertEqual(data()['share_table'], expected)
        self.assertEqual([r['user_email'] for r in result['sharing']['share_table']],
                         [other] + picked)
        self.assertEqual({k: v for k, v in data().items() if k != 'share_table'},
                         before)
        # The new permission applies
        result = self.wf('other_id', 'save_job_annotation',
                         run_id='External/job003', runName='Edited')
        self.assertNotIn('error', result, result)

        # Refused: not an EMhub user, wrong permissions, no list, no entry
        for bad in ([{'user_email': 'nobody@example.org', 'user_perms': 'editor'}],
                    [{'user_email': other, 'user_perms': 'owner'}],
                    None, ['x']):
            result = self.sharing('user_id', 'set_entry_sharing', share_table=bad)
            self.assertIn('error', result, bad)
            self.assertEqual(data()['share_table'], expected)
        result = self.call_as('user_id', 'get_entry_sharing',
                              {'attrs': {'entry_id': 999999}})
        self.assertIn('error', result)

        # An email typed before that is not of a user is kept (and can be
        # removed), shown as unknown; emails are matched ignoring case
        result = self.call_as('user_id', 'update_entry_extra', {'attrs': {
            'id': self.entry_id, 'extra': {'data': dict(
                before, share_table=[
                    {'user_email': 'Old.Typed@example.org', 'user_perms': 'editor'},
                    {'user_email': other.upper(), 'user_perms': 'view-only'},
                    {'user_email': '', 'user_perms': 'view-only'}])}}})
        self.assertNotIn('error', result, result)
        rows = self.sharing('user_id')['sharing']['share_table']
        self.assertEqual([(r['user_email'], r['user_status']) for r in rows],
                         [('Old.Typed@example.org', 'unknown'),
                          (other.upper(), 'active')])
        def visible():  # entries the other user gets
            return [e['id'] for e in self.call_as('other_id', 'get_entries', {
                'condition': f"id={self.entry_id}"})]

        self.assertEqual(visible(), [self.entry_id])
        result = self.sharing('user_id', 'set_entry_sharing', share_table=[
            {'user_email': 'old.typed@example.org', 'user_perms': 'view-only'},
            {'user_email': other, 'user_perms': 'view-only'}])
        self.assertNotIn('error', result, result)
        self.assertEqual(data()['share_table'], [
            {'user_email': 'Old.Typed@example.org', 'user_perms': 'view-only'},
            {'user_email': other, 'user_perms': 'view-only'}])
        # Managers can also share it; removing everybody
        result = self.sharing('manager_id', 'set_entry_sharing', share_table=[])
        self.assertNotIn('error', result, result)
        self.assertEqual(data()['share_table'], [])
        self.assertEqual(visible(), [])
        self.share('view-only')
        self.assertEqual(visible(), [self.entry_id])

    def content(self, user_key, content_id, **params):
        client = self.app.test_client()
        with client.session_transaction() as sess:
            sess['_user_id'] = str(self.f[user_key])
            sess['_fresh'] = True
        r = client.post('/get_content', data=dict(params, content_id=content_id))
        self.assertEqual(r.status_code, 200)
        return r.data.decode()

    def test_share_action(self):
        """ The Share action of the project page and of the projects list,
        only for who can modify the entry (not who it is shared with). """
        self.share('editor')
        call = f'shareTomoProject({self.entry_id},'
        item = f'tp-share-item" href="#" data-entry-id="{self.entry_id}"'
        for user_key, shown in (('user_id', True), ('other_id', False)):
            page = self.content(user_key, 'tomo_session',
                                tomo_session_id=self.entry_id)
            self.assertIn('function shareTomoProject(', page)
            self.assertEqual(call in page, shown, user_key)
            projects = self.content(user_key, 'processing_tomo_list')
            self.assertIn('Source project', projects)
            self.assertEqual(item in projects, shown, user_key)
        self.share('view-only')

    def test_project_browser(self):
        browse_root = os.path.join(self.tmp, 'BrowseRoot')
        os.makedirs(os.path.join(browse_root, 'Folder'), exist_ok=True)
        os.makedirs(os.path.join(browse_root, '.hidden'), exist_ok=True)
        open(os.path.join(browse_root, 'notes.txt'), 'w').close()
        project = os.path.join(browse_root, 'Project')
        os.makedirs(project, exist_ok=True)
        open(os.path.join(project, 'default_pipeline.star'), 'w').close()

        def call(method, **attrs):
            return self.call_as('user_id', method, {'attrs': attrs})

        # projects_root when it is an existing folder, else the home folder
        with unittest.mock.patch.object(ProcessingConfig, 'get_projects_root',
                                        lambda: None):
            r = call('get_project_browser_root')['browser']
            self.assertEqual(r, {'root': os.path.expanduser('~'), 'label': 'Home'})

        with unittest.mock.patch.object(ProcessingConfig, 'get_projects_root',
                                        lambda: browse_root):
            r = call('get_project_browser_root')['browser']
            self.assertEqual(r['label'], 'projects_root')
            # Paths relative to the root ('' is the root), as list_project_dir
            items = call('list_project_browser_dir', path='')['items']
            self.assertEqual(
                [(e['name'], e['path'], e['isDir'], e['isProject']) for e in items],
                [('Folder', 'Folder', True, False), ('Project', 'Project', True, True),
                 ('notes.txt', 'notes.txt', False, False)])
            self.assertEqual(items[1]['absPath'], project)
            items = call('list_project_browser_dir', path='Project')['items']
            self.assertEqual([e['path'] for e in items],
                             ['Project/default_pipeline.star'])
            # Absolute paths inside the root are accepted too
            items2 = call('list_project_browser_dir', path=project)['items']
            self.assertEqual([e['path'] for e in items2],
                             ['Project/default_pipeline.star'])
            # Outside of the root (also through ..), not a folder
            for path in [self.tmp, '..', 'Folder/../..',
                         os.path.join(browse_root, '..'), 'notes.txt']:
                self.assertIn('error', call('list_project_browser_dir', path=path), path)

            # Preview of a file inside the root only
            with open(os.path.join(browse_root, 'notes.txt'), 'w') as f:
                f.write('hello')
            preview = call('get_project_browser_preview', path='notes.txt')['preview']
            self.assertEqual((preview['kind'], preview['text']), ('text', 'hello'))
            outside = os.path.join(self.tmp, 'outside.txt')
            open(outside, 'w').close()
            for path in [outside, '../outside.txt', 'Folder']:
                self.assertIn('error', call('get_project_browser_preview', path=path), path)

    def test_create_tomo_project_values(self):
        # Acquisition values and sharing of the new project dialog
        raw = os.path.join(self.tmp, 'RawNew')
        os.makedirs(raw, exist_ok=True)
        path = os.path.join(self.tmp, 'NewTomo')
        r = self.call_as('user_id', 'create_tomo_project', {'attrs': {
            'processing_path': path, 'data_path': raw, 'title': 'New tomo',
            'project_id': self.f['user_project_id'],
            'pixel_size': '1.5', 'voltage': '300', 'total_dose': '',
            'share_table': [{'user_email': self.other_email,
                             'user_perms': 'editor'}]}})
        self.assertNotIn('error', r, r)
        data = r['entry']['extra']['data']
        self.assertEqual(data['pixel_size'], '1.5')
        self.assertEqual(data['voltage'], '300')
        self.assertNotIn('total_dose', data)
        self.assertEqual(data['share_table'][0]['user_perms'], 'editor')
        self.assertTrue(os.path.islink(os.path.join(path, 'data')))

    def test_shared_editor(self):
        # 'view-only' can only see the project, 'editor' can change it
        self.share('view-only')
        self.assertIn('External/job001', self.protocols('other_id'))
        result = self.wf('other_id', 'save_job_annotation',
                         run_id='External/job003', runName='Edited')
        self.assertIn('error', result)

        self.share('editor')
        result = self.wf('other_id', 'save_job_annotation',
                         run_id='External/job003', runName='Edited')
        self.assertNotIn('error', result, result)
        self.share('view-only')

    def test_set_job_status(self):
        """ The status recorded for a job is set by hand (set_job_status),
        only by the users that can change the project. """
        jobId = 'External/job003'

        def status():
            return self.protocols('user_id')[jobId]['status']

        initial = status()
        self.share('view-only')
        result = self.wf('other_id', 'set_job_status', run_id=jobId, status='Failed')
        self.assertIn('error', result)
        self.assertEqual(status(), initial)

        # Refused: the job has no process alive, unless forced
        result = self.wf('user_id', 'set_job_status', run_id=jobId, status='Running')
        self.assertIn('no process alive', result['error'])
        result = self.wf('user_id', 'set_job_status', run_id=jobId, status='bad')
        self.assertIn('Invalid job status', result['error'])
        result = self.wf('user_id', 'set_job_status', status='Failed')
        self.assertIn('Missing run_id or status', result['error'])
        self.assertEqual(status(), initial)

        try:
            for new, force in [('Failed', False), ('Running', True)]:
                result = self.wf('user_id', 'set_job_status', run_id=jobId,
                                 status=new, force=force, widget=True)
                self.assertNotIn('error', result, result)
                self.assertEqual(result['workflow'][jobId]['status'], new.lower())
                self.assertEqual(status(), new.lower())
            with open(os.path.join(self.root, jobId, 'job.log')) as f:
                log = f.read()
            self.assertRegex(log, r'set by hand: \w+ -> Failed, by \S')
            self.assertIn('Failed -> Running', log)
            self.assertIn('(forced)', log)
        finally:
            result = self.wf('user_id', 'set_job_status', run_id=jobId,
                             status='finished')
            self.assertNotIn('error', result, result)
        self.assertEqual(status(), initial)


if __name__ == '__main__':
    unittest.main()
