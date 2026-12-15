"""
Permission checks of the EMhub API for non-managers: entries, projects,
manager-only endpoints and the files that can be read.
"""

import json
import os
import shutil
import tempfile
import unittest

from emhub.data import DataManager
from emhub.data.imports.test import TestData

HERE = os.path.dirname(os.path.abspath(__file__))
TEST_JSON = os.path.join(HERE, '..', 'data', 'imports', 'test_instance_data.json')

_instance = None
_fixture = {}


def _create_fixture(dm, instance_path):
    """ Add a logbook (staff project), a project of a plain user and some
    entries to the test dataset. """
    users = dm.get_users()
    plain = [u for u in users if u.roles == ['user'] and u.is_active
             and u.pi is not None]
    user = plain[0]
    other = next(u for u in plain if u.pi != user.pi)
    manager = next(u for u in users if u.is_manager and not u.is_admin)
    dm._user = manager

    dm.create_form(name='entry_form:staff_note',
                   definition={'title': 'Staff note', 'params': []})
    dm.create_form(name='entry_form:instrument_issue',
                   definition={'title': 'Instrument issue', 'params': [],
                               'config': {'user_create': True}})

    def _project(owner, title, **kwargs):
        extra = {'user_can_edit': True, 'is_confidential': False,
                 'collaborators_ids': []}
        extra.update(kwargs.pop('extra', {}))
        return dm.create_project(user_id=owner.id, title=title,
                                 extra=extra, validate=False, **kwargs)

    def _entry(project, etype, title, data=None):
        return dm.create_entry(project_id=project.id, type=etype, title=title,
                               extra={'data': data or {}})

    logbook = _project(manager, 'Krios01 logbook', status='special:logbook')
    user_project = _project(user, 'User project', status='active')
    readonly_project = _project(user, 'User read-only project',
                                status='active',
                                extra={'user_can_edit': False})
    other_project = _project(other, 'Other project', status='active')

    # A processing folder of the user (tomo_processing entry)
    proc_root = os.path.join(instance_path, 'processing', 'TomoProject')
    os.makedirs(os.path.join(proc_root, 'Job001'))
    with open(os.path.join(proc_root, 'Job001', 'run.out'), 'w') as f:
        f.write('Job output\n')
    proc_entry = _entry(user_project, 'tomo_processing', 'Tomo project',
                        {'processing_path': proc_root})

    # A booking of another lab, and an application represented by the user
    booking = next(b for b in dm.get_bookings()
                   if b.owner is not None and not user.same_pi(b.owner)
                   and (b.project is None or not user.can_edit_project(b.project)))
    application = dm.get_applications()[0]
    dm.update_application(id=application.id,
                          extra={'representative_id': user.id})

    _fixture.update({
        'user_id': user.id,
        'other_id': other.id,
        'manager_id': manager.id,
        'logbook_id': logbook.id,
        'user_project_id': user_project.id,
        'other_project_id': other_project.id,
        'note_id': _entry(logbook, 'staff_note', 'Staff only').id,
        'user_entry_id': _entry(user_project, 'note', 'My note').id,
        'readonly_entry_id': _entry(readonly_project, 'note', 'Read-only').id,
        'other_entry_id': _entry(other_project, 'note', 'Not mine').id,
        'proc_root': proc_root,
        'proc_entry_id': proc_entry.id,
        'other_booking_id': booking.id,
        'application_id': application.id,
        'application_title': application.title,
        'shared_entry_id': _entry(
            other_project, 'tomo_processing', 'Shared with user',
            {'share_table': [{'user_email': user.email}]}).id,
    })


def get_test_instance():
    """ Create (once) an EMhub instance folder with the test dataset. """
    global _instance
    if _instance is None:
        _instance = tempfile.mkdtemp(prefix='emhub-entry-perms-test-')
        dm = DataManager(_instance, cleanDb=True)
        TestData(dm, TEST_JSON, fix_dates=True)
        _create_fixture(dm, _instance)
        dm.close()
    return _instance


def tearDownModule():
    if _instance:
        shutil.rmtree(_instance, ignore_errors=True)


class TestApiPermissions(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        os.environ['EMHUB_INSTANCE'] = get_test_instance()
        from emhub import create_app
        cls.app = create_app({'TESTING': True, 'SECRET_KEY': 'test'})
        cls.f = dict(_fixture)

    # ------------------------- helpers ---------------------------------------
    def call(self, user_key, method, data):
        client = self.app.test_client()
        with client.session_transaction() as sess:
            sess['_user_id'] = str(self.f[user_key])
            sess['_fresh'] = True
        r = client.post(f'/api/{method}', json=data)
        self.assertEqual(r.status_code, 200)
        # send_json_data does not set the JSON mimetype
        return json.loads(r.data)

    def assertDenied(self, result):
        self.assertIn('error', result)
        self.assertIn('permissions', result['error'])

    def get_entry(self, entry_id):
        result = self.call('manager_id', 'get_entries',
                           {'condition': f'id={entry_id}'})
        return result[0] if result else None

    def list_ids(self, user_key, **data):
        return {e['id'] for e in self.call(user_key, 'get_entries', data)
                if 'id' in e}

    def update(self, user_key, entry_id, title, **attrs):
        attrs.update({'id': entry_id, 'title': title,
                      'extra': {'data': {}}})
        return self.call(user_key, 'update_entry', {'attrs': attrs})

    def create(self, user_key, project_key, etype, title='New', **attrs):
        attrs.update({'project_id': self.f[project_key], 'type': etype,
                      'title': title, 'extra': {'data': {}}})
        return self.call(user_key, 'create_entry', {'attrs': attrs})

    # ------------------------- logbook (staff) -------------------------------
    def test_user_cannot_update_logbook_entry(self):
        nid = self.f['note_id']
        self.assertDenied(self.update('user_id', nid, 'Hacked'))
        self.assertDenied(self.call('user_id', 'update_entry_extra', {
            'attrs': {'id': nid, 'extra': {'data': {}}}}))
        # content_id in attrs (bypass of the PR #190 guard) changes nothing
        self.assertDenied(self.update('user_id', nid, 'Hacked',
                                      content_id='mi_x'))
        self.assertEqual(self.get_entry(nid)['title'], 'Staff only')

    def test_user_cannot_delete_logbook_entry(self):
        nid = self.f['note_id']
        self.assertDenied(self.call('user_id', 'delete_entry',
                                    {'attrs': {'id': nid}}))
        self.assertIsNotNone(self.get_entry(nid))

    def test_user_cannot_list_logbook_entries(self):
        nid = self.f['note_id']
        for data in [{}, {'attrs': ['id', 'title', 'extra']},
                     {'condition': f'id={nid}'},
                     {'condition': f"project_id={self.f['logbook_id']}"}]:
            with self.subTest(data=data):
                self.assertNotIn(nid, self.list_ids('user_id', **data))
        # Not even without the id in attrs
        result = self.call('user_id', 'get_entries',
                           {'attrs': ['title'], 'condition': f'id={nid}'})
        self.assertEqual(result, [])

    def test_user_cannot_create_note_in_logbook(self):
        self.assertDenied(self.create('user_id', 'logbook_id', 'staff_note'))

    def test_user_create_form_allows_creating_in_logbook(self):
        result = self.create('user_id', 'logbook_id', 'instrument_issue',
                             'Stage drift',
                             creation_user_id=self.f['other_id'])
        self.assertNotIn('error', result)
        entry = result['entry']
        # Always created as the current user
        self.assertEqual(entry['creation_user_id'], self.f['user_id'])
        # ...but the user still can not modify, delete or list it
        self.assertDenied(self.update('user_id', entry['id'], 'Changed'))
        self.assertDenied(self.call('user_id', 'delete_entry',
                                    {'attrs': {'id': entry['id']}}))
        self.assertNotIn(entry['id'], self.list_ids('user_id'))

    def test_manager_can_manage_logbook_entries(self):
        result = self.create('manager_id', 'logbook_id', 'staff_note',
                             'Manager note')
        self.assertNotIn('error', result)
        eid = result['entry']['id']
        self.assertIn(eid, self.list_ids('manager_id'))
        self.assertNotIn('error', self.update('manager_id', eid, 'Edited'))
        self.assertEqual(self.get_entry(eid)['title'], 'Edited')
        self.assertNotIn('error', self.call('manager_id', 'delete_entry',
                                            {'attrs': {'id': eid}}))
        self.assertIsNone(self.get_entry(eid))

    # ------------------------- user's own projects ---------------------------
    def test_user_can_edit_entries_of_own_project(self):
        uid = self.f['user_entry_id']
        self.assertNotIn('error', self.update('user_id', uid, 'Edited'))
        self.assertEqual(self.get_entry(uid)['title'], 'Edited')
        self.assertNotIn('error', self.call('user_id', 'update_entry_extra', {
            'attrs': {'id': uid, 'extra': {'data': {'x': 1}}}}))

        result = self.create('user_id', 'user_project_id', 'note', 'Second')
        self.assertNotIn('error', result)
        eid = result['entry']['id']
        self.assertIn(eid, self.list_ids('user_id'))
        self.assertNotIn('error', self.call('user_id', 'delete_entry',
                                            {'attrs': {'id': eid}}))
        self.assertIsNone(self.get_entry(eid))

    def test_user_cannot_move_entry_to_logbook(self):
        uid = self.f['user_entry_id']
        self.assertDenied(self.update('user_id', uid, 'Moved',
                                      project_id=self.f['logbook_id']))
        self.assertDenied(self.call('user_id', 'update_entry_extra', {
            'attrs': {'id': uid, 'project_id': self.f['logbook_id'],
                      'extra': {'data': {}}}}))
        self.assertEqual(self.get_entry(uid)['project_id'],
                         self.f['user_project_id'])

    def test_user_entries_of_other_projects(self):
        ids = self.list_ids('user_id')
        # Own projects, also read-only ones, and entries shared with the user
        self.assertIn(self.f['user_entry_id'], ids)
        self.assertIn(self.f['readonly_entry_id'], ids)
        self.assertIn(self.f['shared_entry_id'], ids)
        self.assertNotIn(self.f['other_entry_id'], ids)
        # Read-only project: can see, but not modify
        self.assertDenied(self.update('user_id', self.f['readonly_entry_id'],
                                      'Changed'))
        self.assertDenied(self.update('user_id', self.f['other_entry_id'],
                                      'Changed'))
        self.assertDenied(self.create('user_id', 'other_project_id', 'note'))


    # ------------------------- projects --------------------------------------
    def get_project(self, project_id):
        result = self.call('manager_id', 'get_projects',
                           {'condition': f'id={project_id}'})
        return result[0] if result else None

    def update_project(self, user_key, project_key, **attrs):
        attrs['id'] = self.f[project_key]
        return self.call(user_key, 'update_project', {'attrs': attrs})

    def test_user_cannot_update_logbook_project(self):
        uid = str(self.f['user_id'])
        for attrs in [{'collaborators_ids': [uid]},
                      {'extra': {'collaborators_ids': [uid]}},
                      {'title': 'Hacked'}]:
            with self.subTest(attrs=attrs):
                self.assertDenied(self.update_project('user_id', 'logbook_id',
                                                      **attrs))
        logbook = self.get_project(self.f['logbook_id'])
        self.assertEqual(logbook['title'], 'Krios01 logbook')
        self.assertEqual(logbook['extra']['collaborators_ids'], [])

    def test_user_cannot_delete_logbook_project(self):
        self.assertDenied(self.call('user_id', 'delete_project',
                                    {'attrs': {'id': self.f['logbook_id']}}))
        self.assertIsNotNone(self.get_project(self.f['logbook_id']))
        self.assertIsNotNone(self.get_entry(self.f['note_id']))

    def test_user_updates_own_project(self):
        project = self.get_project(self.f['user_project_id'])
        # The project form sends status and owner unchanged
        result = self.update_project(
            'user_id', 'user_project_id', title='Renamed',
            status=project['status'], user_id=str(self.f['user_id']),
            collaborators_ids=[str(self.f['other_id'])])
        self.assertNotIn('error', result)
        project = self.get_project(self.f['user_project_id'])
        self.assertEqual(project['title'], 'Renamed')
        for attrs in [{'status': 'special:logbook'},
                      {'user_id': self.f['other_id']},
                      {'creation_user_id': self.f['user_id']}]:
            with self.subTest(attrs=attrs):
                result = self.update_project('user_id', 'user_project_id',
                                             **attrs)
                self.assertIn('Only managers', result.get('error', ''))
        self.assertEqual(self.get_project(self.f['user_project_id'])['status'],
                         'active')
        # Collaborators get the same edit rights, but can not delete
        self.assertNotIn('error', self.update_project(
            'other_id', 'user_project_id', title='By collaborator'))
        self.assertDenied(self.call('other_id', 'delete_project', {
            'attrs': {'id': self.f['user_project_id']}}))
        self.assertDenied(self.update_project('other_id', 'logbook_id',
                                              title='x'))

    def test_user_deletes_own_project(self):
        result = self.call('user_id', 'create_project', {'attrs': {
            'title': 'To delete', 'status': 'active',
            'user_id': self.f['user_id']}})
        self.assertNotIn('error', result)
        pid = result['project']['id']
        self.assertNotIn('error', self.call('user_id', 'delete_project',
                                            {'attrs': {'id': pid}}))
        self.assertIsNone(self.get_project(pid))

    def test_manager_updates_logbook_project(self):
        result = self.update_project('manager_id', 'logbook_id',
                                     description='Updated by staff')
        self.assertNotIn('error', result)
        self.assertEqual(self.get_project(self.f['logbook_id'])['description'],
                         'Updated by staff')


    # ------------------------- users and files (A) ---------------------------
    def test_users_without_password_hash(self):
        for key in ('user_id', 'manager_id'):
            users = self.call(key, 'get_users', {})
            self.assertTrue(users)
            self.assertFalse(any('password_hash' in u for u in users))

    def test_read_only_inside_processing_folders(self):
        root = self.f['proc_root']
        # The processing folder of an entry can be browsed and read
        r = self.call('user_id', 'list_project_dir',
                      {'attrs': {'root': root, 'path': ''}})
        self.assertEqual([i['name'] for i in r['items']], ['Job001'])
        r = self.call('user_id', 'get_file_chunks', {'attrs': {'chunks': [
            {'path': os.path.join(root, 'Job001', 'run.out'), 'offset': 0}]}})
        self.assertEqual(r['chunks'][0]['content'], 'Job output\n')
        # ...but not any other folder or file of the server
        instance = os.path.dirname(os.path.dirname(root))
        for method, attrs in [
                ('list_project_dir', {'root': '/etc', 'path': ''}),
                ('list_project_dir', {'root': instance, 'path': ''}),
                ('get_file_preview', {'root': instance, 'path': 'emhub.sqlite'}),
                ('get_file_chunks', {'chunks': [{'path': '/etc/hosts',
                                                 'offset': 0}]}),
                ('get_file_chunks', {'chunks': [
                    {'path': os.path.join(root, '..', '..', 'emhub.sqlite'),
                     'offset': 0}]}),
                ('get_session_workflow', {'path': instance})]:
            with self.subTest(method=method, attrs=attrs):
                r = self.call('user_id', method, {'attrs': attrs})
                self.assertIn('error', r)
        # Managers are not restricted
        r = self.call('manager_id', 'list_project_dir',
                      {'attrs': {'root': instance, 'path': ''}})
        self.assertNotIn('error', r)

    def test_new_processing_folder_is_readable(self):
        """ A project created after the folders were cached is found. """
        self.call('user_id', 'list_project_dir',
                  {'attrs': {'root': self.f['proc_root'], 'path': ''}})
        new_root = os.path.join(os.path.dirname(self.f['proc_root']), 'New')
        os.makedirs(new_root, exist_ok=True)
        r = self.call('user_id', 'create_entry', {'attrs': {
            'project_id': self.f['user_project_id'], 'type': 'benchmark_run',
            'title': 'New', 'extra': {'data': {'processing_path': new_root}}}})
        self.assertNotIn('error', r)
        self.app._project_roots_cache['time'] -= 10  # older than the retry
        r = self.call('user_id', 'list_project_dir',
                      {'attrs': {'root': new_root, 'path': ''}})
        self.assertNotIn('error', r)

    def test_login_required(self):
        client = self.app.test_client()
        for url in ['/api/get_frames', '/api/get_classes2d',
                    '/api/get_file_info', '/images/get_image',
                    '/images/get_mic_data', '/images/get_volume_data',
                    '/images/get_micrograph_gridsquare', '/images/entry']:
            with self.subTest(url=url):
                r = client.post(url, data={'file_path': '/etc/hosts'})
                self.assertIn(r.status_code, (302, 401))

    # ------------------------- manager only (A, B) ---------------------------
    def test_manager_only_endpoints(self):
        uid = self.f['user_id']
        for method, attrs in [
                ('create_task', {'worker': 'w', 'task': {'name': 'command'}}),
                ('delete_task', {'worker': 'w', 'task_id': 'all_done'}),
                ('connect_worker', {'worker': 'w', 'specs': {}}),
                ('create_form', {'name': 'config:x', 'definition': {}}),
                ('update_form', {'id': 1, 'definition': {}}),
                ('delete_form', {'id': 1}),
                ('delete_user', {'id': self.f['other_id']}),
                ('create_resource', {'name': 'X'}),
                ('update_resource', {'id': 1, 'name': 'X'}),
                ('delete_resource', {'id': 1}),
                ('create_template', {'title': 'X'}),
                ('update_template', {'id': 1, 'title': 'X'}),
                ('delete_template', {'id': 1}),
                ('create_application', {'code': 'X'}),
                ('delete_application', {'id': 1}),
                ('update_session', {'id': 1, 'name': 'X'}),
                ('delete_session', {'id': 1}),
                ('load_session', {'id': 1}),
                ('clear_session_data', {'id': 1}),
                ('create_invoice_period', {'start': '2026-01-01'}),
                ('update_invoice_period', {'id': 1}),
                ('delete_invoice_period', {'id': 1}),
                ('create_transaction', {'amount': 1}),
                ('update_transaction', {'id': 1}),
                ('delete_transaction', {'id': 1})]:
            with self.subTest(method=method):
                r = self.call('user_id', method, {'attrs': attrs})
                self.assertIn('Only managers', r.get('error', ''))
        self.assertIsNotNone(self.call('manager_id', 'get_users', {
            'condition': f"id={self.f['other_id']}"}))
        self.assertTrue(uid)

    def test_create_project_rules(self):
        for attrs in [{'status': 'special:logbook'},
                      {'status': 'special:inventory'},
                      {'user_id': self.f['other_id']}]:
            with self.subTest(attrs=attrs):
                attrs.update(title='Not allowed')
                r = self.call('user_id', 'create_project', {'attrs': attrs})
                self.assertIn('error', r)
        r = self.call('user_id', 'create_project', {'attrs': {
            'title': 'Benchmark', 'status': 'special:benchmark',
            'user_id': self.f['user_id']}})
        self.assertNotIn('error', r)
        r = self.call('manager_id', 'create_project', {'attrs': {
            'title': 'Logbook', 'status': 'special:logbook',
            'user_id': self.f['manager_id']}})
        self.assertNotIn('error', r)

    def test_create_session_other_lab_booking(self):
        r = self.call('user_id', 'create_session', {'attrs': {
            'booking_id': self.f['other_booking_id'], 'name': 'S_hack'}})
        self.assertIn('only members of the same lab', r.get('error', '').lower())

    def test_update_application_representative(self):
        aid = self.f['application_id']
        r = self.call('user_id', 'update_application', {'attrs': {
            'id': aid, 'title': 'Changed by rep', 'pi_to_add': [],
            'pi_to_remove': [], 'extra': {'access': [], 'confidential': True}}})
        self.assertNotIn('error', r)
        a = self.call('manager_id', 'get_applications',
                      {'condition': f'id={aid}'})[0]
        # Only the PI list and access can be changed by the representative
        self.assertEqual(a['title'], self.f['application_title'])
        self.assertEqual(a['extra']['representative_id'], self.f['user_id'])
        self.assertNotEqual(a['extra'].get('confidential'), True)
        r = self.call('other_id', 'update_application',
                      {'attrs': {'id': aid, 'title': 'x'}})
        self.assertIn('representative', r.get('error', ''))


if __name__ == '__main__':
    unittest.main()
