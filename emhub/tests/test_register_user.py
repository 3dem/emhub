# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
"""
Register user dialog (register_user_form.html) and api.register_user /
api.ldap_lookup_user, with local logins and with LDAP (the LDAP directory
is replaced by a fake app.ldap_find_user).

Run with:  python -m unittest emhub.tests.test_register_user
"""

import hashlib
import json
import os
import shutil
import tempfile
import threading
import unittest
from types import SimpleNamespace

from emhub.data import DataManager
from emhub.data.imports.test import TestData
from emhub.notifications import MemoryBackend

HERE = os.path.dirname(os.path.abspath(__file__))
TEST_JSON = os.path.join(HERE, '..', 'data', 'imports', 'test_instance_data.json')

# Fake LDAP directory: (username, mail)
LDAP = [('jdoe17', 'Jennifer.Doe@STJUDE.ORG'),
        ('asmith2', 'Anna.Smith@STJUDE.ORG')]


def fake_ldap_find_user(text):
    text = text.strip().lower()
    for username, mail in LDAP:
        logins = {username, mail.lower(), f'{username}@stjude.org'}
        if text in logins:
            first, last = mail.split('@')[0].split('.')
            return {'username': username, 'email': mail,
                    'name': f'{first} {last}', 'phone': '901-555-0100',
                    'department': 'Structural Biology', 'title': ''}
    return None


def as_json(resp):
    return json.loads(resp.get_data(as_text=True))


class TestRegisterUser(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.instance = tempfile.mkdtemp(prefix='emhub-register-')
        dm = DataManager(cls.instance, cleanDb=True)
        TestData(dm, TEST_JSON, fix_dates=True)
        dm.close()
        cls._old_instance = os.environ.get('EMHUB_INSTANCE')
        os.environ['EMHUB_INSTANCE'] = cls.instance

        from emhub import create_app
        cls.app = create_app({'TESTING': True, 'SECRET_KEY': 'test'})
        users = cls.app.dm.get_users()
        manager = next(u for u in users if u.is_manager and not u.is_admin)
        admin = next(u for u in users if u.is_admin)
        cls.manager = SimpleNamespace(id=manager.id)
        cls.admin = SimpleNamespace(id=admin.id)
        cls.user = SimpleNamespace(id=next(u for u in users
                                           if u.roles == ['user']).id)
        cls.pi_id = next(u for u in users if u.is_pi).id

    @classmethod
    def tearDownClass(cls):
        if cls._old_instance is None:
            os.environ.pop('EMHUB_INSTANCE', None)
        else:
            os.environ['EMHUB_INSTANCE'] = cls._old_instance
        shutil.rmtree(cls.instance, ignore_errors=True)

    def setUp(self):
        self.app.nm.backend = MemoryBackend()
        self.set_ldap(False)

    def set_ldap(self, on):
        self.app.use_ldap = on
        self.app.ldap_find_user = fake_ldap_find_user if on else self._no_ldap
        self.app.config['CASE_SENSITIVE_USERNAMES'] = not on

    @staticmethod
    def _no_ldap(text):
        raise Exception("LDAP authentication is not configured.")

    @classmethod
    def client_for(cls, user):
        client = cls.app.test_client()
        with client.session_transaction() as sess:
            sess['_user_id'] = str(user.id)
            sess['_fresh'] = True
        return client

    def content(self, user):
        html = self.client_for(user).post(
            '/get_content', data={'content_id': 'register_user_form'}
        ).get_data(as_text=True)
        self.assertNotIn('Traceback', html)
        return html

    def register(self, user=None, **attrs):
        attrs.setdefault('name', 'New User')
        attrs.setdefault('roles', ['user'])
        attrs.setdefault('pi_id', self.pi_id)
        return as_json(self.client_for(user or self.manager).post(
            '/api/register_user', json={'attrs': attrs}))

    def lookup(self, text, user=None):
        return as_json(self.client_for(user or self.manager).post(
            '/api/ldap_lookup_user', json={'attrs': {'text': text}}))

    def get_user(self, user_id):
        with self.app.app_context():
            return self.app.dm.get_user_by(id=user_id)

    def mail_body(self):
        msgs = self.app.nm.backend.messages
        self.assertEqual(len(msgs), 1)
        return msgs[0]['body']

    # ------------------------------ Dialog ---------------------------------
    def test_dialog_local(self):
        html = self.content(self.manager)
        self.assertIn('rf-form', html)
        self.assertIn('id="user-password"', html)
        self.assertNotIn('type="radio" name="rf-auth"', html)
        self.assertNotIn('id="rf-lookup-btn"', html)
        # Managers can not give the admin role, admins can
        self.assertRegex(html, r'value="admin"\s+disabled')
        self.assertNotRegex(self.content(self.admin), r'value="admin"\s+disabled')

    def test_dialog_ldap(self):
        self.set_ldap(True)
        self.app.config['LDAP_ACCOUNT_LABEL'] = 'St. Jude account'
        try:
            html = self.content(self.manager)
        finally:
            self.app.config.pop('LDAP_ACCOUNT_LABEL')
        self.assertIn('type="radio" name="rf-auth"', html)
        self.assertIn('St. Jude account (LDAP)', html)
        self.assertIn('id="rf-lookup-btn"', html)

    # ---------------------------- Local login ------------------------------
    def test_register_local_with_password(self):
        r = self.register(email='local.pw@example.org', phone='123',
                          password='secret1')
        self.assertIn('user', r, r)
        u = self.get_user(r['user']['id'])
        self.assertEqual(u.username, 'local.pw@example.org')
        self.assertEqual(u.phone, '123')
        self.assertTrue(u.check_password('secret1'))
        self.assertEqual(u.status, 'active')
        self.assertNotIn('auth_local', u.extra or {})  # no LDAP: always local
        self.assertIn('password given to you', self.mail_body())

    def test_register_local_without_password(self):
        r = self.register(email='local.nopw@example.org')
        self.assertIn('user', r, r)
        self.assertIn('reset your EMhub password', self.mail_body())

    def test_register_errors(self):
        self.assertIn('spaces', self.register(email='a@b.org', password='a b')['error'])
        self.assertIn('Only admins', self.register(email='a@b.org',
                                                   roles=['user', 'admin'])['error'])
        self.assertIn('user', self.register(email='Dup.User@example.org'))
        # Duplicates are found ignoring the case
        self.assertIn('already registered',
                      self.register(email='dup.user@EXAMPLE.org')['error'])
        # Only managers register users; errors come without the traceback
        error = self.register(user=self.user, email='x@y.org')['error']
        self.assertIn('Only managers', error)
        self.assertNotIn('Traceback', error)

    # ------------------------------- LDAP ----------------------------------
    def test_lookup(self):
        self.set_ldap(True)
        for text in ['jennifer.doe@stjude.org', 'jdoe17@stjude.org', 'jdoe17']:
            r = self.lookup(text)
            self.assertEqual(r['account']['username'], 'jdoe17', text)
        self.assertIsNone(self.lookup('nobody@stjude.org')['account'])
        self.assertIn('error', self.lookup(''))
        self.assertIn('error', self.lookup('jdoe17', user=self.user))

    def test_register_ldap(self):
        self.set_ldap(True)
        # The username always comes from the directory
        r = self.register(email='Anna.Smith@stjude.org', username='other')
        self.assertIn('user', r, r)
        u = self.get_user(r['user']['id'])
        self.assertEqual((u.username, u.email), ('asmith2', 'anna.smith@stjude.org'))
        self.assertFalse(u.auth_local)
        body = self.mail_body()
        self.assertIn('institutional account', body)
        self.assertIn('asmith2', body)
        # Now it is found as already registered, with any of its logins
        r = self.lookup('asmith2@stjude.org')
        self.assertEqual([e['id'] for e in r['existing']], [u.id])
        self.assertIn('already registered',
                      self.register(email='asmith2@stjude.org')['error'])

    def test_register_ldap_not_found(self):
        self.set_ldap(True)
        self.assertIn('No LDAP account', self.register(email='nobody@stjude.org')['error'])

    def test_register_ldap_local(self):
        self.set_ldap(True)
        r = self.register(email='Guest@Other.org', auth_local=True, password='pw')
        self.assertIn('user', r, r)
        u = self.get_user(r['user']['id'])
        self.assertEqual(u.username, 'guest@other.org')
        self.assertTrue(u.auth_local)
        self.assertTrue(u.check_password('pw'))

    # -------------------------- Forgot password ----------------------------
    def reset_request(self, email):
        client = self.app.test_client()
        client.post('/reset_password_request', data={'user-email': email})
        with client.session_transaction() as sess:
            return [m for _, m in sess.get('_flashes', [])]

    SAME_ANSWER = 'If this email belongs to an EMhub account'

    def reset_token(self, user_id, **kwargs):
        """ A new reset token of the user (as sent in the email). """
        with self.app.test_request_context():
            u = self.app.dm.get_user_by(id=user_id)
            token = u.get_reset_password_token(**kwargs)
            self.app.dm.commit()
        return token

    def new_local_user(self, email):
        r = self.register(email=email, password='old-pw')
        self.assertIn('user', r, r)
        self.app.nm.backend = MemoryBackend()  # forget the welcome email
        return r['user']['id']

    def test_reset_request_same_answer(self):
        # Local account, LDAP account, unknown email: the same answer, so
        # the page does not tell who has an account
        self.set_ldap(True)
        self.register(email='guest.reset@other.org', auth_local=True)
        self.app.config['LDAP_PASSWORD_HELP'] = 'Contact the IT desk.'
        try:
            r = self.register(email='jennifer.doe@stjude.org')
            self.assertIn('user', r, r)
            self.app.nm.backend = MemoryBackend()
            for email in ['guest.reset@other.org', 'Jennifer.Doe@STJUDE.org',
                          'nobody@stjude.org']:
                msgs = self.reset_request(email)
                self.assertEqual(len(msgs), 1)
                self.assertIn(self.SAME_ANSWER, msgs[0], email)
                self.assertNotIn('jdoe17', msgs[0])
            mails = self.app.nm.backend.messages
            self.assertEqual([m['to'] for m in mails],
                             [['guest.reset@other.org'], ['jennifer.doe@stjude.org']])
            # Local account: a link; LDAP account: how to sign in, no link
            self.assertIn('/do_reset_password/', mails[0]['body'])
            self.assertIn('valid for 20 minutes', mails[0]['body'])
            self.assertNotIn('/do_reset_password/', mails[1]['body'])
            self.assertIn('can not reset', mails[1]['body'])
            self.assertIn('jdoe17', mails[1]['body'])
            self.assertIn('Contact the IT desk.', mails[1]['body'])
            # A token of an LDAP user is not accepted
            token = self.reset_token(r['user']['id'])
            resp = self.app.test_client().get(f'/do_reset_password/{token}')
            self.assertIn('user_reset_password', resp.headers['Location'])
            # The page explains it
            html = self.app.test_client().post(
                '/get_content', data={'content_id': 'user_reset_password'}
            ).get_data(as_text=True)
            self.assertIn('Contact the IT desk.', html)
            self.assertIn('Local EMhub accounts', html)
        finally:
            self.app.config.pop('LDAP_PASSWORD_HELP')
        self.assertIn('Enter your email', self.reset_request('  ')[0])
        # Without LDAP, the page has only the reset form
        self.set_ldap(False)
        html = self.app.test_client().post(
            '/get_content', data={'content_id': 'user_reset_password'}
        ).get_data(as_text=True)
        self.assertNotIn('Local EMhub accounts', html)
        self.assertIn('valid for 20 minutes', html)

    def test_reset_token_stored_as_hash(self):
        uid = self.new_local_user('hash.reset@example.org')
        token = self.reset_token(uid)
        stored = self.get_user(uid).reset_token
        self.assertNotEqual(stored, token)
        self.assertEqual(stored, hashlib.sha256(token.encode()).hexdigest())
        # A new token replaces the old one
        token2 = self.reset_token(uid)
        with self.app.app_context():
            self.assertIsNone(self.app.dm.User.verify_reset_password_token(token))
            self.assertEqual(self.app.dm.User.verify_reset_password_token(token2).id, uid)
            # The stored hash itself is not a token
            self.assertIsNone(self.app.dm.User.verify_reset_password_token(
                self.get_user(uid).reset_token))

    def test_reset_token_expires(self):
        uid = self.new_local_user('expired.reset@example.org')
        token = self.reset_token(uid, expires_in=-10)
        with self.app.app_context():
            self.assertIsNone(self.app.dm.User.verify_reset_password_token(token))
        resp = self.app.test_client().get(f'/do_reset_password/{token}')
        self.assertIn('user_reset_password', resp.headers['Location'])
        # The lifetime comes from the config
        self.app.config['RESET_PASSWORD_EXPIRES'] = 120
        try:
            self.assertIn('valid for 2 minutes', self.reset_mail('expired.reset@example.org'))
        finally:
            self.app.config.pop('RESET_PASSWORD_EXPIRES')

    def reset_mail(self, email):
        self.app.nm.backend = MemoryBackend()
        self.reset_request(email)
        return self.mail_body()

    def test_reset_link_open_does_not_use_token(self):
        # Opening the link (e.g. an email link scanner) only shows the form
        uid = self.new_local_user('open.reset@example.org')
        token = self.reset_token(uid)
        for _ in range(2):
            client = self.app.test_client()
            resp = client.get(f'/do_reset_password/{token}')
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.headers['Referrer-Policy'], 'no-referrer')
            with client.session_transaction() as sess:
                self.assertNotIn('_user_id', sess)  # not logged in
        with self.app.app_context():
            self.assertEqual(self.app.dm.User.verify_reset_password_token(token).id, uid)
        resp = self.app.test_client().post(
            '/get_content', data={'content_id': 'user_set_password', 'token': token})
        self.assertEqual(resp.headers['Cache-Control'], 'no-store')
        html = resp.get_data(as_text=True)
        self.assertIn('set-password-form', html)
        self.assertIn('open.reset@example.org', html)
        # An invalid token gets no form
        html = self.app.test_client().post(
            '/get_content', data={'content_id': 'user_set_password', 'token': 'bad'}
        ).get_data(as_text=True)
        self.assertNotIn('set-password-form', html)
        self.assertIn('Ask for a new link', html)

    def test_reset_link_sets_password(self):
        uid = self.new_local_user('set.reset@example.org')
        token = self.reset_token(uid)
        url = f'/do_reset_password/{token}'
        client = self.app.test_client()
        # Missing or different passwords: nothing changes, the link stays valid
        for data in [{}, {'password': 'new-pw', 'password2': 'other'}]:
            resp = client.post(url, data=data)
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(self.get_user(uid).check_password('old-pw'))
        resp = client.post(url, data={'password': 'new-pw', 'password2': 'new-pw'})
        self.assertIn('/login', resp.headers['Location'])
        with client.session_transaction() as sess:
            self.assertNotIn('_user_id', sess)  # no automatic login
            self.assertIn('password has been changed', sess['_flashes'][-1][1])
        u = self.get_user(uid)
        self.assertTrue(u.check_password('new-pw'))
        self.assertIsNone(u.reset_token)
        # The user is told by email
        mails = self.app.nm.backend.messages
        self.assertEqual([(m['name'], m['to']) for m in mails],
                         [('account.password_changed', ['set.reset@example.org'])])
        # The link can not be used again
        resp = self.app.test_client().post(url, data={'password': 'x', 'password2': 'x'})
        self.assertIn('user_reset_password', resp.headers['Location'])
        self.assertTrue(self.get_user(uid).check_password('new-pw'))

    def test_reset_inactive_account(self):
        # A deactivated account gets no link, and an older link stops working
        uid = self.new_local_user('inactive.reset@example.org')
        token = self.reset_token(uid)
        with self.app.app_context():
            self.app.dm.get_user_by(id=uid).status = 'inactive'
            self.app.dm.commit()
        msgs = self.reset_request('inactive.reset@example.org')
        self.assertIn(self.SAME_ANSWER, msgs[0])
        self.assertEqual(self.app.nm.backend.messages, [])
        url = f'/do_reset_password/{token}'
        self.assertIn('user_reset_password',
                      self.app.test_client().get(url).headers['Location'])
        resp = self.app.test_client().post(url, data={'password': 'x', 'password2': 'x'})
        self.assertIn('user_reset_password', resp.headers['Location'])
        self.assertTrue(self.get_user(uid).check_password('old-pw'))

    def set_user(self, uid, **attrs):
        """ Change attributes of a user directly in the DB. """
        with self.app.app_context():
            u = self.app.dm.get_user_by(id=uid)
            for k, v in attrs.items():
                setattr(u, k, v)
            self.app.dm.commit()

    def assert_link_rejected(self, token, uid, password='old-pw'):
        """ GET and POST of the link go back to the request page, and the
        password does not change. """
        url = f'/do_reset_password/{token}'
        for resp in [self.app.test_client().get(url),
                     self.app.test_client().post(url, data={'password': 'x', 'password2': 'x'})]:
            self.assertEqual(resp.status_code, 302)
            self.assertIn('user_reset_password', resp.headers['Location'])
            self.assertEqual(resp.headers['Cache-Control'], 'no-store')
            self.assertEqual(resp.headers['Referrer-Policy'], 'no-referrer')
        if uid is not None:
            self.assertTrue(self.get_user(uid).check_password(password))

    def test_reset_link_rejected(self):
        # Expired, changed, of a deleted user, of an account that is LDAP now
        uid = self.new_local_user('rejected.reset@example.org')
        self.assert_link_rejected(self.reset_token(uid, expires_in=-10), uid)
        token = self.reset_token(uid)
        self.assert_link_rejected(token[:-2] + ('AA' if token[-2:] != 'AA' else 'BB'), uid)
        # The response headers are also there on the form
        resp = self.app.test_client().get(f'/do_reset_password/{token}')
        self.assertEqual(resp.headers['Cache-Control'], 'no-store')
        # LDAP account now (after the link was sent)
        self.set_ldap(True)
        self.set_user(uid, auth_local=False)
        self.assert_link_rejected(token, uid)
        self.set_ldap(False)
        # Deleted user
        gone = self.new_local_user('gone.reset@example.org')
        token = self.reset_token(gone)
        with self.app.app_context():
            self.app.dm.delete(self.app.dm.get_user_by(id=gone))
        self.assert_link_rejected(token, None)

    def test_reset_local_account_with_ldap(self):
        # A local account (auth_local) in an LDAP instance can set a password
        self.set_ldap(True)
        r = self.register(email='guest.ldap.reset@other.org', auth_local=True,
                          password='old-pw')
        uid = r['user']['id']
        token = self.reset_token(uid)
        resp = self.app.test_client().post(f'/do_reset_password/{token}',
                                           data={'password': 'new-pw', 'password2': 'new-pw'})
        self.assertIn('/login', resp.headers['Location'])
        self.assertTrue(self.get_user(uid).check_password('new-pw'))

    def test_password_change_ends_reset_link(self):
        # A password changed in the profile makes an open reset link invalid
        uid = self.new_local_user('profile.reset@example.org')
        token = self.reset_token(uid)
        r = as_json(self.client_for(self.manager).post(
            '/api/update_user', json={'attrs': {'id': uid, 'password': 'profile-pw'}}))
        self.assertNotIn('error', r, r)
        self.assertIsNone(self.get_user(uid).reset_token)
        self.assert_link_rejected(token, uid, password='profile-pw')

    def test_reset_token_replaced(self):
        # An older token does not work after a new one was sent
        uid = self.new_local_user('replaced.reset@example.org')
        old = self.reset_token(uid)
        self.reset_token(uid)
        with self.app.app_context():
            self.assertIsNone(self.app.dm.reset_password_with_token(old, 'x'))
        self.assertTrue(self.get_user(uid).check_password('old-pw'))

    def test_reset_token_used_once_in_parallel(self):
        # Two DB connections (two DataManagers on the same file, each in its
        # own thread) set a password with the same token at the same time:
        # only one of them can use it
        other = DataManager(self.instance)
        try:
            for i in range(5):
                uid = self.new_local_user(f'race{i}.reset@example.org')
                token = self.reset_token(uid)
                barrier = threading.Barrier(2)
                results, errors = [], []

                def use(dm, password):
                    with self.app.app_context():
                        barrier.wait()
                        try:
                            user = dm.reset_password_with_token(token, password)
                            results.append(None if user is None else password)
                        except Exception as ex:
                            errors.append(ex)
                        finally:
                            dm.close()

                threads = [threading.Thread(target=use, args=(dm, pw))
                           for dm, pw in [(self.app.dm, 'pw-a'), (other, 'pw-b')]]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()

                with self.subTest(i=i):
                    self.assertEqual(errors, [])
                    winners = [r for r in results if r]
                    self.assertEqual(len(winners), 1, results)
                    u = self.get_user(uid)
                    self.assertTrue(u.check_password(winners[0]))
                    self.assertIsNone(u.reset_token)
        finally:
            other.close()

    def test_reset_email_uses_configured_url(self):
        # With EMHUB_URL, the link does not come from the request host
        self.new_local_user('host.reset@example.org')
        self.app.config['EMHUB_URL'] = 'https://emhub.example.org/'
        try:
            self.app.test_client().post('/reset_password_request',
                                        data={'user-email': 'host.reset@example.org'},
                                        headers={'Host': 'attacker.example'})
        finally:
            self.app.config.pop('EMHUB_URL')
        body = self.mail_body()
        self.assertIn('https://emhub.example.org/do_reset_password/', body)
        self.assertNotIn('attacker.example', body)

    def test_reset_link_not_in_logs(self):
        # The email has the link, the notification log (read by managers)
        # and the application log do not
        self.new_local_user('log.reset@example.org')
        client = self.app.test_client()
        data = {'user-email': 'log.reset@example.org'}

        def log_record():
            return next(r for r in self.app.nm.read_log()
                        if r['event'] == 'account.password_reset')

        client.post('/reset_password_request', data=data)
        token = self.mail_body().split('/do_reset_password/')[1].split()[0]
        rec = log_record()
        self.assertTrue(rec.get('redacted'))
        self.assertIn('/do_reset_password/***', rec['body'])
        with open(self.app.nm.log_path) as f:
            self.assertNotIn(token, f.read())

        # The email could not be sent: no link in the logs either, and
        # the logged message (without the link) can not be sent again
        tokens = []

        class Failing:
            name = 'failing'

            def deliver(self, nm, msg):
                tokens.append(msg['body'].split('/do_reset_password/')[1].split()[0])
                raise RuntimeError('smtp down')

        self.app.nm.backend = Failing()
        with self.assertLogs(self.app.logger, level='ERROR') as logs:
            client.post('/reset_password_request', data=data)
        self.assertNotIn(tokens[0], '\n'.join(logs.output))
        self.assertIn('could not be sent', '\n'.join(logs.output))
        with open(self.app.nm.log_path) as f:
            self.assertNotIn(tokens[0], f.read())
        rec = log_record()
        self.assertEqual(rec['status'], 'failed')
        r = as_json(self.client_for(self.manager).post(
            '/api/notifications_resend', json={'attrs': {'id': rec['id']}}))
        self.assertIn('can not be sent again', r.get('error', ''), r)

if __name__ == '__main__':
    unittest.main()
