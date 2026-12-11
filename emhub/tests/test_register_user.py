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

import json
import os
import shutil
import tempfile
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

    def test_reset_password_ldap(self):
        self.set_ldap(True)
        self.app.config['LDAP_PASSWORD_HELP'] = 'Contact the IT desk.'
        try:
            r = self.register(email='jennifer.doe@stjude.org')
            self.app.nm.backend = MemoryBackend()
            # Any case of the email; no reset email for LDAP users
            msgs = self.reset_request('Jennifer.Doe@STJUDE.org')
            self.assertEqual(self.app.nm.backend.messages, [])
            self.assertIn('can not reset', msgs[0])
            self.assertIn('jdoe17', msgs[0])
            # Also with the short email
            self.assertIn('can not reset', self.reset_request('jdoe17@stjude.org')[0])
            self.assertIn('not registered', self.reset_request('nobody@stjude.org')[0])
            # A token of an LDAP user is not accepted
            with self.app.test_request_context():
                u = self.app.dm.get_user_by(id=r['user']['id'])
                token = u.get_reset_password_token()
                self.app.dm.commit()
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

    def test_reset_password_local(self):
        self.set_ldap(True)
        self.register(email='guest.reset@other.org', auth_local=True)
        self.app.nm.backend = MemoryBackend()
        msgs = self.reset_request('guest.reset@other.org')
        self.assertIn('has been sent', msgs[0])
        self.assertEqual(len(self.app.nm.backend.messages), 1)
        # Without LDAP, the page has only the reset form
        self.set_ldap(False)
        html = self.app.test_client().post(
            '/get_content', data={'content_id': 'user_reset_password'}
        ).get_data(as_text=True)
        self.assertNotIn('Local EMhub accounts', html)


if __name__ == '__main__':
    unittest.main()
