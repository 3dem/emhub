"""
User registration: requests from the public page (no login) are stored as
entries of the project with status 'special:registration'; managers
approve (the user is created) or deny them.
"""

import json
import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

from flask_login import AnonymousUserMixin

from emhub.data import DataManager, RegistrationError
from emhub.data.imports.test import TestData
from emhub.notifications import MemoryBackend

HERE = os.path.dirname(os.path.abspath(__file__))
TEST_JSON = os.path.join(HERE, '..', 'data', 'imports', 'test_instance_data.json')

CONFIG = {
    'title': 'Request an account',
    'params': [
        {'id': 'institution', 'label': 'Institution', 'required': True},
        {'id': 'is_pi', 'label': 'I am a PI', 'type': 'bool'},
        {'id': 'pi', 'label': 'Your PI', 'required_unless': 'is_pi'},
        {'id': 'reference', 'label': 'Invoice reference', 'required_if': 'is_pi',
         'show_if': 'is_pi'},
        {'id': 'university', 'label': 'University',
         'enum': {'display': 'combo', 'choices': [
             'KTH', {'value': 'SU', 'label': 'SU (Stockholms universitet)'}]}},
        # Only a text, nothing is stored
        {'id': 'section', 'label': 'Invoice address', 'type': 'label'},
        # Reserved keys of the request data are ignored
        {'id': 'status', 'label': 'Status'},
        {'id': 'share_table', 'label': 'Shared with'},
    ]
}


def _setup_registration(dm, owner):
    """ Enable registration: config form and the requests project. """
    dm._user = owner
    dm.create_form(name='config:registration', definition=CONFIG)
    return dm.create_project(user_id=owner.id, title='Registration Requests',
                             status=dm.REGISTRATION_STATUS,
                             extra={'user_can_edit': False,
                                    'is_confidential': True,
                                    'collaborators_ids': []},
                             validate=False)


def _request_attrs(**attrs):
    values = {'name': 'New Person', 'email': 'new.person@example.org',
              'institution': 'KTH', 'pi': 'Some PI'}
    values.update(attrs)
    return values


class TestRegistrationData(unittest.TestCase):
    """ DataManager: requests without login, approve and deny. """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dm = DataManager(self._tmp.name, cleanDb=True)

        def _create(name, roles, pi_id=None):
            return self.dm.create_user(
                username=name, email=f'{name}@example.org', name=name,
                password=name, roles=roles, pi_id=pi_id)

        self.admin = _create('admin', ['user', 'admin'])
        self.manager = _create('manager', ['user', 'manager'])
        self.pi = _create('pi', ['user', 'pi'])
        self.user = _create('user', ['user'], pi_id=self.pi.id)
        self.project = _setup_registration(self.dm, self.manager)

    def tearDown(self):
        self.dm.close()
        self._tmp.cleanup()

    def _login(self, user):
        self.dm._user = user

    def _request(self, **attrs):
        self._login(AnonymousUserMixin())
        return self.dm.create_registration_request(**_request_attrs(**attrs))

    def _data(self, entry_id):
        return self.dm.get_entry_by(id=entry_id).extra['data']

    def test_request_without_login_is_stored(self):
        n_users = len(self.dm.get_users())
        entry = self._request(password='x', status='approved', section='x',
                              roles=['admin'], pi_id=self.pi.id, user_id=1,
                              share_table=[{'user_email': 'user@example.org'}])
        self.assertEqual(entry.project_id, self.project.id)
        self.assertEqual(entry.type, 'registration')
        self.assertEqual(entry.creation_user_id, self.manager.id)
        # Only name, email and the config params, never the reserved keys,
        # roles, PI or status
        self.assertEqual(self._data(entry.id), {
            'name': 'New Person', 'email': 'new.person@example.org',
            'institution': 'KTH', 'is_pi': False, 'pi': 'Some PI',
            'university': '', 'status': 'pending'})
        # A request never creates or activates an account
        self.assertEqual(len(self.dm.get_users()), n_users)
        self.assertIsNone(self.dm.get_user_by(email='new.person@example.org'))

    def test_same_answer_for_known_emails(self):
        # An account or a pending request: no error, no new entry
        first = self._request(email='pending@example.org')
        self.assertIsNotNone(first)
        for email in ['USER@example.org', 'Pending@Example.org']:
            with self.subTest(email=email):
                self.assertIsNone(self._request(email=email))
        pending = [e for e in self.dm.get_entries()
                   if e.type == 'registration'
                   and e.extra['data']['email'].lower() == 'pending@example.org']
        self.assertEqual([e.id for e in pending], [first.id])

    def test_parallel_requests_one_pending(self):
        # Two independent DB connections (two DataManagers on the same file,
        # each in its own thread) send the same email at the same time
        other = DataManager(self._tmp.name)
        try:
            for i in range(5):
                emails = [f'Race{i}@example.org', f'race{i}@example.org']
                barrier = threading.Barrier(2)
                results, errors = [], []

                def send(dm, email):
                    dm._user = AnonymousUserMixin()
                    barrier.wait()
                    try:
                        e = dm.create_registration_request(
                            **_request_attrs(email=email))
                        results.append(None if e is None else e.id)
                    except Exception as ex:
                        errors.append(ex)
                    finally:
                        dm.close()

                threads = [threading.Thread(target=send, args=(dm, email))
                           for dm, email in zip([self.dm, other], emails)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()

                with self.subTest(i=i):
                    self.assertEqual(errors, [])
                    # One request stored, the other got the same answer
                    self.assertEqual(len(results), 2)
                    self.assertEqual(results.count(None), 1)
                    pending = [e.id for e in self.dm.get_entries()
                               if e.type == 'registration'
                               and e.extra['data']['email'].lower() == f'race{i}@example.org']
                    self.assertEqual(len(pending), 1)
        finally:
            other.close()

    def test_enum_values(self):
        for value in ['KTH', 'SU']:
            with self.subTest(value=value):
                entry = self._request(email=f'{value}@example.org',
                                      university=value)
                self.assertEqual(self._data(entry.id)['university'], value)
        with self.assertRaisesRegex(RegistrationError, "valid 'University'"):
            self._request(university='Hacker University')

    def test_required_if(self):
        # A PI needs the reference, but not the PI field
        entry = self._request(is_pi=True, reference='ZZ123', pi='')
        self.assertEqual(self._data(entry.id)['reference'], 'ZZ123')

    def test_honeypot(self):
        # A filled honeypot is dropped without an error, an empty one is fine
        self.assertIsNone(self._request(company_url='http://spam.example'))
        self.assertIsNotNone(self._request(company_url=' '))
        self.assertNotIn('company_url', self._data(
            self._request(email='other@example.org').id))

    def test_show_if(self):
        # A hidden field (not a PI) is not stored, even when it is sent
        entry = self._request(reference='ZZ123')
        self.assertNotIn('reference', self._data(entry.id))

    def test_request_values_are_cut(self):
        entry = self._request(name='x' * 5000, institution='y' * 5000)
        data = self._data(entry.id)
        self.assertEqual(len(data['name']), self.dm.REGISTRATION_NAME_LEN)
        self.assertEqual(len(data['institution']), self.dm.REGISTRATION_MAX_LEN)

    def test_name_on_one_line(self):
        # The name becomes the name of the user: one line, single spaces
        entry = self._request(name='  New\n  Person\t ')
        self.assertEqual(self._data(entry.id)['name'], 'New Person')

    def test_list_only_for_multiple_choices(self):
        # A list is refused for a text param and for a single-choice enum
        for attrs in [{'institution': ['KTH', 'SU']},
                      {'university': ['KTH', 'SU']}]:
            with self.subTest(attrs=attrs):
                with self.assertRaisesRegex(RegistrationError, "valid"):
                    self._request(**attrs)

    def test_invalid_requests(self):
        for attrs, error in [({'name': ' '}, 'name'),
                             ({'email': 'no-email'}, 'valid email'),
                             ({'institution': ''}, 'Institution'),
                             ({'is_pi': True}, 'Invoice reference'),
                             ({'pi': ''}, 'Your PI')]:
            with self.subTest(attrs=attrs):
                with self.assertRaisesRegex(RegistrationError, error):
                    self._request(**attrs)

    def test_request_needs_config(self):
        self._login(self.manager)
        form = self.dm.get_form_by(name='config:registration')
        self.dm.delete_form(id=form.id)
        self.assertFalse(self.dm.registration_enabled())
        with self.assertRaisesRegex(RegistrationError, 'not enabled'):
            self._request()

    def test_non_managers_cannot_handle_requests(self):
        entry = self._request()
        for user in [AnonymousUserMixin(), self.user, self.pi]:
            self._login(user)
            with self.subTest(user=user):
                for func in [self.dm.get_registration_requests,
                             lambda: self.dm.get_registration_approval(entry.id),
                             lambda: self.dm.approve_registration_request(
                                 id=entry.id, user_id=self.user.id),
                             lambda: self.dm.deny_registration_request(id=entry.id)]:
                    with self.assertRaisesRegex(Exception, "Only 'managers'"):
                        func()
        self.assertEqual(self._data(entry.id)['status'], 'pending')

    def test_manager_approves_request(self):
        entry = self._request()
        self._login(self.manager)
        self.assertEqual([e.id for e in self.dm.get_registration_requests()],
                         [entry.id])
        data, extra = self.dm.get_registration_approval(str(entry.id))
        self.assertEqual((data['name'], data['email']),
                         ('New Person', 'new.person@example.org'))
        self.assertEqual(extra, {})

        # The user is created by the api (as register_user), then marked
        self.dm.approve_registration_request(id=str(entry.id),
                                             user_id=self.user.id)
        data = self._data(entry.id)
        self.assertEqual(data['status'], 'approved')
        self.assertEqual(data['user_id'], self.user.id)
        self.assertEqual(self.dm.get_entry_by(id=entry.id).last_update_user_id,
                         self.manager.id)

        with self.assertRaisesRegex(Exception, 'already approved'):
            self.dm.get_registration_approval(entry.id)

    def test_manager_corrects_request(self):
        entry = self._request(email='typo@exmaple.org', university='KTH')
        self._login(self.manager)
        changes = _request_attrs(name=' New  Persson ', email='typo@example.org',
                                 university='SU', status='approved',
                                 user_id=1, requested={'x': 1})
        data, _ = self.dm.get_registration_approval(entry.id, changes)
        # Checked as on the public page: name on one line, reserved keys
        # ignored, and the values the person sent are kept in 'requested'
        self.assertEqual((data['name'], data['email'], data['university']),
                         ('New Persson', 'typo@example.org', 'SU'))
        self.assertEqual(data['status'], 'pending')
        self.assertEqual(data['requested'], {'name': 'New Person',
                                             'email': 'typo@exmaple.org',
                                             'university': 'KTH'})
        self.dm.approve_registration_request(id=entry.id, user_id=self.user.id,
                                             data=data)
        stored = self._data(entry.id)
        self.assertEqual((stored['status'], stored['email']),
                         ('approved', 'typo@example.org'))
        self.assertEqual(stored['requested']['email'], 'typo@exmaple.org')

        # Invalid corrections are refused, the request stays pending
        entry = self._request(email='second@example.org')
        self._login(self.manager)
        for bad in [{'email': 'not-an-email'}, {'institution': ''},
                    {'university': 'MIT'}]:
            with self.subTest(bad=bad):
                with self.assertRaises(RegistrationError):
                    self.dm.get_registration_approval(
                        entry.id, _request_attrs(**dict(
                            {'email': 'second@example.org'}, **bad)))
        self.assertEqual(self._data(entry.id)['status'], 'pending')

        # Without changes nothing is kept in 'requested'
        data, _ = self.dm.get_registration_approval(
            entry.id, _request_attrs(email='second@example.org'))
        self.assertNotIn('requested', data)

    def test_count_pending_requests(self):
        """ Number next to 'Registrations' in the sidebar. """
        first = self._request(email='first@example.org')
        second = self._request(email='second@example.org')
        self._login(self.manager)
        self.assertEqual(self.dm.count_pending_registrations(), 2)
        self.dm.deny_registration_request(id=first.id)
        self.assertEqual(self.dm.count_pending_registrations(), 1)
        self.dm.approve_registration_request(id=second.id,
                                             user_id=self.user.id)
        self.assertEqual(self.dm.count_pending_registrations(), 0)
        self._login(self.user)
        with self.assertRaisesRegex(Exception, "Only 'managers'"):
            self.dm.count_pending_registrations()

    def test_manager_denies_request(self):
        entry = self._request()
        self._login(self.manager)
        self.dm.deny_registration_request(id=entry.id)
        self.assertEqual(self._data(entry.id)['status'], 'denied')
        with self.assertRaisesRegex(Exception, 'already denied'):
            self.dm.get_registration_approval(entry.id)
        # A new request with the same email is possible after a denial
        self._request()

    def test_approve_copies_user_extra(self):
        self._login(self.manager)
        config = dict(CONFIG, params=CONFIG['params'] + [
            {'id': 'invoice_reference', 'label': 'Invoice reference'},
            {'id': 'invoice_city', 'label': 'City'},
            {'id': 'token', 'label': 'Token'}])
        config['user_extra'] = {
            'invoice': {'reference': 'invoice_reference',
                        'university': ['university', 'institution'],
                        'city': 'invoice_city'},
            'reset_token': 'token', 'restricted_resources': 'token',
            'independent_resources': 'token', 'auth_local': 'token'}
        self.dm.update_config('registration', config)

        entry = self._request(invoice_reference='REF-1', token='secret')
        self._login(self.manager)
        _, extra = self.dm.get_registration_approval(entry.id)
        # The first field with a value, empty values are left out, and
        # blocked keys are never set from a request
        self.assertEqual(extra, {'invoice': {'reference': 'REF-1',
                                             'university': 'KTH'}})

        entry = self._request(email='other@example.org', university='SU',
                              invoice_city='Solna')
        self._login(self.manager)
        _, extra = self.dm.get_registration_approval(entry.id)
        self.assertEqual(extra, {'invoice': {'university': 'SU',
                                             'city': 'Solna'}})

    def test_only_registration_entries(self):
        self._login(self.manager)
        other = self.dm.create_project(user_id=self.manager.id, title='Other',
                                       status='active', validate=False)
        entry = self.dm.create_entry(project_id=other.id, type='registration',
                                     title='Fake', extra={'data': {
                                         'name': 'Fake', 'status': 'pending',
                                         'email': 'fake@example.org'}})
        with self.assertRaisesRegex(Exception, 'Invalid registration request'):
            self.dm.get_registration_approval(entry.id)


_instance = None
_fixture = {}


def get_test_instance():
    """ Create (once) an instance with the test dataset and registration. """
    global _instance
    if _instance is None:
        _instance = tempfile.mkdtemp(prefix='emhub-registration-test-')
        dm = DataManager(_instance, cleanDb=True)
        TestData(dm, TEST_JSON, fix_dates=True)
        users = dm.get_users()
        manager = next(u for u in users if u.is_manager and not u.is_admin)
        user = next(u for u in users if u.roles == ['user'] and u.is_active
                    and u.pi is not None)
        project = _setup_registration(dm, manager)
        inactive_pi = dm.create_user(
            username='inactive.pi', email='inactive.pi@example.org',
            name='Inactive PI', password='x', roles=['user', 'pi'],
            pi_id=None, status='inactive')
        _fixture.update({'manager_id': manager.id, 'user_id': user.id,
                         'user_email': user.email, 'project_id': project.id,
                         'inactive_pi_id': inactive_pi.id})
        dm.close()
    return _instance


def tearDownModule():
    if _instance:
        shutil.rmtree(_instance, ignore_errors=True)


class TestRegistrationApi(unittest.TestCase):
    """ Endpoints and pages: only the request and its page are public. """

    @classmethod
    def setUpClass(cls):
        os.environ['EMHUB_INSTANCE'] = get_test_instance()
        from emhub import create_app
        cls.app = create_app({'TESTING': True, 'SECRET_KEY': 'test'})
        cls.f = dict(_fixture)

    def setUp(self):
        self.app.nm.backend = MemoryBackend()

    def client(self, user_key=None):
        client = self.app.test_client()
        if user_key:
            with client.session_transaction() as sess:
                sess['_user_id'] = str(self.f[user_key])
                sess['_fresh'] = True
        return client

    def call(self, user_key, method, data):
        r = self.client(user_key).post(f'/api/{method}', json=data)
        self.assertEqual(r.status_code, 200)
        return json.loads(r.data)

    def send_request(self, email):
        return self.call(None, 'create_registration_request',
                         {'attrs': _request_attrs(email=email)})

    def request_id(self, email):
        entries = self.call('manager_id', 'get_entries', {
            'condition': f"project_id={self.f['project_id']}"})
        return next(e['id'] for e in entries
                    if e['extra']['data']['email'] == email)

    def test_request_without_login(self):
        self.assertEqual(self.send_request('api.request@example.org'),
                         {'request': 'OK'})
        self.request_id('api.request@example.org')
        # 'registration.requested' goes to the staff (managers)
        msgs = self.app.nm.backend.messages
        self.assertEqual(len(msgs), 1)
        self.assertIn('api.request@example.org', msgs[0]['body'])
        self.assertIn('registration_requests', msgs[0]['body'])

    def test_same_public_answer(self):
        # New, pending again, and an existing account: the same answer,
        # and only the new request notifies the staff
        for email in ['same.answer@example.org', 'Same.Answer@example.org',
                      self.f['user_email']]:
            with self.subTest(email=email):
                r = self.client().post('/api/create_registration_request',
                                       json={'attrs': _request_attrs(email=email)})
                self.assertEqual(r.status_code, 200)
                self.assertEqual(json.loads(r.data), {'request': 'OK'})
        self.assertEqual(len(self.app.nm.backend.messages), 1)

    def test_honeypot_same_answer(self):
        # A bot gets the same answer, but nothing is stored or sent
        def n_requests():
            return len([e for e in self.app.dm.get_entries()
                        if e.type == 'registration'])

        n = n_requests()
        r = self.client().post('/api/create_registration_request',
                               json={'attrs': _request_attrs(company_url='x')})
        self.assertEqual(json.loads(r.data), {'request': 'OK'})
        self.assertEqual(n_requests(), n)
        self.assertEqual(len(self.app.nm.backend.messages), 0)

    def parallel(self, user_key, method, attrs_list):
        """ Post the same API method at once from one thread per attrs
        (each thread has its own DB connection). Returns (status, json). """
        barrier = threading.Barrier(len(attrs_list))
        results = [None] * len(attrs_list)

        def post(i, attrs):
            client = self.client(user_key)
            barrier.wait()
            r = client.post(f'/api/{method}', json={'attrs': attrs})
            results[i] = (r.status_code, json.loads(r.data))

        threads = [threading.Thread(target=post, args=(i, a))
                   for i, a in enumerate(attrs_list)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return results

    def test_parallel_requests_same_answer(self):
        results = self.parallel(None, 'create_registration_request', [
            _request_attrs(email='Parallel.Request@example.org'),
            _request_attrs(email='parallel.request@example.org')])
        self.assertEqual(results, [(200, {'request': 'OK'})] * 2)
        entries = self.call('manager_id', 'get_entries', {
            'condition': f"project_id={self.f['project_id']}"})
        pending = [e for e in entries
                   if e['extra']['data']['email'].lower() == 'parallel.request@example.org']
        self.assertEqual(len(pending), 1)
        # One staff notification
        self.assertEqual(len(self.app.nm.backend.messages), 1)

    def test_parallel_approval_one_account(self):
        self.send_request('parallel.approve@example.org')
        rid = self.request_id('parallel.approve@example.org')
        self.app.nm.backend = MemoryBackend()
        results = self.parallel('manager_id', 'approve_registration_request',
                                [{'id': rid}, {'id': rid}])
        # No HTTP 500: both answers are 200, one user and one error
        self.assertEqual([s for s, _ in results], [200, 200])
        users = [r['user'] for _, r in results if 'user' in r]
        errors = [r['error'] for _, r in results if 'error' in r]
        self.assertEqual((len(users), len(errors)), (1, 1))
        with self.app.app_context():
            accounts = [u for u in self.app.dm.get_users()
                        if (u.email or '').lower() == 'parallel.approve@example.org']
        self.assertEqual(len(accounts), 1)
        # One 'account registered' mail
        self.assertEqual(len(self.app.nm.backend.messages), 1)

    def test_approve_while_other_manager_denies(self):
        # Another manager denies the request after the approve dialog read
        # it, before it is marked approved: no account and no mail
        self.send_request('raced.user@example.org')
        rid = self.request_id('raced.user@example.org')
        self.app.nm.backend = MemoryBackend()
        original = DataManager.get_registration_approval

        def approval_then_deny(dm, entry_id, changes=None):
            result = original(dm, entry_id, changes)
            dm.deny_registration_request(id=entry_id)
            return result

        with mock.patch.object(DataManager, 'get_registration_approval',
                               approval_then_deny):
            result = self.call('manager_id', 'approve_registration_request',
                               {'attrs': {'id': rid}})
        self.assertIn('already denied', result['error'])
        with self.app.app_context():
            self.assertIsNone(self.app.dm.get_user_by(
                email='raced.user@example.org'))
        self.assertEqual(self.app.nm.backend.messages, [])

    def test_request_error_has_no_traceback(self):
        result = self.send_request('not-an-email')
        self.assertIn('valid email', result['error'])
        self.assertNotIn('Traceback', result['error'])

    def test_registration_page_without_login(self):
        r = self.client().get('/get_content?content_id=user_registration')
        html = r.data.decode()
        self.assertIn('registration-form', html)
        # Required fields are marked with '*'
        self.assertIn('Institution *', html)
        self.assertIn('Invoice reference *', html)
        self.assertIn('Your PI *', html)
        self.assertNotIn('I am a PI *', html)
        # A choice can be a value, or a value (stored) with a label (shown)
        self.assertIn('<option value="KTH"', html)
        self.assertIn('<option value="SU"', html)
        self.assertIn('>SU (Stockholms universitet)</option>', html)
        r = self.client().get('/get_content?content_id=user_login')
        self.assertIn('Request an account', r.data.decode())

    def test_requests_page_only_for_managers(self):
        self.send_request('page.request@example.org')
        r = self.client('manager_id').get(
            '/get_content?content_id=registration_requests')
        self.assertIn('page.request@example.org', r.data.decode())
        r = self.client('user_id').get(
            '/get_content?content_id=registration_requests')
        self.assertNotIn('page.request@example.org', r.data.decode())
        r = self.client().get('/get_content?content_id=registration_requests')
        self.assertNotIn('page.request@example.org', r.data.decode())

    def test_requests_page_escapes_html(self):
        # Text from the public page is shown as text, never as HTML
        self.call(None, 'create_registration_request', {'attrs': _request_attrs(
            email='html.request@example.org', name='<script>alert(1)</script>',
            institution='<b>KTH</b>')})
        html = self.client('manager_id').get(
            '/get_content?content_id=registration_requests').data.decode()
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', html)
        self.assertIn('&lt;b&gt;KTH&lt;/b&gt;', html)
        self.assertNotIn('<script>alert(1)', html)
        self.assertNotIn('<b>KTH</b>', html)

    def test_only_managers_approve_or_deny(self):
        self.send_request('denied.user@example.org')
        rid = self.request_id('denied.user@example.org')
        for method in ['approve_registration_request',
                       'deny_registration_request']:
            with self.subTest(method=method):
                r = self.client().post(f'/api/{method}',
                                       json={'attrs': {'id': rid}})
                self.assertIn(r.status_code, (302, 401))
                result = self.call('user_id', method, {'attrs': {'id': rid}})
                self.assertIn('Only managers', result['error'])

    def test_users_do_not_see_requests(self):
        self.send_request('hidden.request@example.org')
        entries = self.call('user_id', 'get_entries', {
            'condition': f"project_id={self.f['project_id']}"})
        self.assertEqual(entries, [])

    def test_manager_approves_request(self):
        self.send_request('approved.user@example.org')
        rid = self.request_id('approved.user@example.org')
        # As in register_user, only admins can give the 'admin' role
        result = self.call('manager_id', 'approve_registration_request',
                           {'attrs': {'id': rid, 'roles': ['user', 'admin']}})
        self.assertIn("Only admins", result['error'])
        # Only known roles, and the PI must be a user with role 'pi'
        result = self.call('manager_id', 'approve_registration_request',
                           {'attrs': {'id': rid, 'roles': ['boss']}})
        self.assertIn("Invalid roles: boss", result['error'])
        result = self.call('manager_id', 'approve_registration_request',
                           {'attrs': {'id': rid, 'pi_id': self.f['user_id']}})
        self.assertIn("Invalid PI", result['error'])
        # An inactive PI is refused too
        result = self.call('manager_id', 'approve_registration_request',
                           {'attrs': {'id': rid, 'pi_id': self.f['inactive_pi_id']}})
        self.assertIn("Invalid PI", result['error'])

        self.app.nm.backend = MemoryBackend()
        result = self.call('manager_id', 'approve_registration_request',
                           {'attrs': {'id': rid}})
        user = result['user']
        self.assertEqual(user['email'], 'approved.user@example.org')
        self.assertEqual(user['username'], 'approved.user@example.org')
        self.assertEqual(user['roles'], ['user'])
        self.assertNotIn('password_hash', user)
        # The new user gets 'account.registered' with the reset link
        msgs = self.app.nm.backend.messages
        self.assertEqual(len(msgs), 1)
        self.assertIn('approved.user@example.org', msgs[0]['to'])

        result = self.call('manager_id', 'approve_registration_request',
                           {'attrs': {'id': rid}})
        self.assertIn('already approved', result['error'])

    def test_approve_dialog_corrects_request(self):
        self.send_request('dialog.typo@exmaple.org')
        rid = self.request_id('dialog.typo@exmaple.org')
        # The dialog shows the request values, only for managers
        r = self.client('manager_id').get(
            f'/get_content?content_id=registration_approve_form&entry_id={rid}')
        html = r.data.decode()
        self.assertIn('value="dialog.typo@exmaple.org"', html)
        self.assertIn('Institution *', html)
        r = self.client('user_id').get(
            f'/get_content?content_id=registration_approve_form&entry_id={rid}')
        self.assertNotIn('dialog.typo@exmaple.org', r.data.decode())

        # An invalid correction creates no user
        result = self.call('manager_id', 'approve_registration_request', {
            'attrs': {'id': rid, 'data': _request_attrs(email='bad')}})
        self.assertIn('valid email', result['error'])

        result = self.call('manager_id', 'approve_registration_request', {
            'attrs': {'id': rid,
                      'data': _request_attrs(email='dialog.fixed@example.org')}})
        self.assertEqual(result['user']['email'], 'dialog.fixed@example.org')
        self.assertEqual(result['user']['username'], 'dialog.fixed@example.org')
        with self.app.app_context():
            self.assertIsNone(self.app.dm.get_user_by(
                email='dialog.typo@exmaple.org'))


if __name__ == '__main__':
    unittest.main()
