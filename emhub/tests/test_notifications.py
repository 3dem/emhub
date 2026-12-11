# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
"""
Tests of the email notifications (emhub/notifications.py): registry, rules,
recipients, sandboxed templates, backends, log, API and page.

Run with:  python -m unittest emhub.tests.test_notifications
"""

import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from emhub.data import DataManager
from emhub.data.imports.test import TestData
from emhub.notifications import (Event, match_condition, OutboxBackend,
                                 MemoryBackend)
from emhub.tests.test_issue_report import TEST_JSON, as_json


def _ns(obj, *attrs):
    return SimpleNamespace(**{a: getattr(obj, a) for a in attrs})


class TestNotifications(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.instance = tempfile.mkdtemp(prefix='emhub-notifications-')
        dm = DataManager(cls.instance, cleanDb=True)
        TestData(dm, TEST_JSON, fix_dates=True)
        dm.close()
        cls._old_instance = os.environ.get('EMHUB_INSTANCE')
        os.environ['EMHUB_INSTANCE'] = cls.instance

        from emhub import create_app
        cls.app = create_app({'TESTING': True, 'SECRET_KEY': 'test'})
        cls.nm = cls.app.nm
        dm = cls.app.dm
        users = dm.get_users()
        plain = [u for u in users if u.roles == ['user'] and u.is_active and u.email and u.pi]
        cls.user = _ns(plain[0], 'id', 'email', 'name')
        cls.pi = _ns(plain[0].get_pi(), 'id', 'email', 'name')
        cls.manager = _ns(next(u for u in users if 'manager' in u.roles and not u.is_admin),
                          'id', 'email', 'name')
        cls.managers = sorted(u.email for u in users if 'manager' in u.roles and u.is_active)

        # A test event: about a user, with a 'level' variable
        def context(nm, user=None, level=0, old_level=None, **kwargs):
            ctx = {'user': {'name': user.name, 'email': user.email}, 'level': level,
                   'tags': ['a', 'b']}
            if old_level is not None:
                ctx['old'] = {'level': old_level}
            return ctx

        cls.nm.register(Event(
            'test.happened', group='Test', label='Test event', context=context,
            recipients={'user': 'to'}, allowed=['user', 'pi', 'staff', 'extra'],
            subject='Level {{ level }}', body='Hello {{ user.name }}, level {{ level }}.',
            sample=lambda nm: {'user': nm.app.dm.get_user_by(id=cls.user.id), 'level': 2}))

    @classmethod
    def tearDownClass(cls):
        if cls._old_instance is None:
            os.environ.pop('EMHUB_INSTANCE', None)
        else:
            os.environ['EMHUB_INSTANCE'] = cls._old_instance
        shutil.rmtree(cls.instance, ignore_errors=True)

    def setUp(self):
        self.nm.backend = MemoryBackend()
        self.set_config({})

    # ------------------------------ Helpers --------------------------------
    @classmethod
    def client_for(cls, user):
        client = cls.app.test_client()
        with client.session_transaction() as sess:
            sess['_user_id'] = str(user.id)
            sess['_fresh'] = True
        return client

    def set_config(self, config):
        with self.app.app_context():
            form = self.app.dm.get_form_by(name='config:notifications')
            form_id = form.id if form else None
        client = self.client_for(self.manager)
        if form_id is None:
            r = client.post('/api/create_form', json={'attrs': {
                'name': 'config:notifications', 'definition': config}})
        else:
            r = client.post('/api/update_form', json={'attrs': {
                'id': form_id, 'definition': config}})
        assert 'form' in as_json(r), r.get_data(as_text=True)[:300]

    def fire(self, event_id='test.happened', **objs):
        with self.app.test_request_context():
            dm = self.app.dm
            if 'user' not in objs:
                objs['user'] = dm.get_user_by(id=self.user.id)
            return self.nm.notify(event_id, **objs)

    def sent(self):
        return [(m['name'], m['to'], m['cc'], m['bcc']) for m in self.nm.outbox]

    # ------------------------------- Tests ---------------------------------
    def test_conditions(self):
        ctx = {'a': {'b': 'x'}, 'n': 3, 'tags': ['k3', 'ln2'], 'e': '',
               'old': {'n': 1, 'a': {'b': 'x'}}}
        cases = [
            ('a.b', 'eq', 'x', True), ('a.b', 'ne', 'x', False),
            ('a.b', 'in', ['y', 'x'], True), ('a.b', 'not_in', ['y'], True),
            ('n', 'gte', 3, True), ('n', 'gte', '4', False), ('n', 'lte', 3, True),
            ('tags', 'contains', 'ln2', True), ('tags', 'contains', 'x', False),
            ('e', 'empty', None, True), ('missing', 'empty', None, True),
            ('n', 'not_empty', None, True),
            ('n', 'changed', None, True), ('a.b', 'changed', None, False),
            ('n', 'changed_to', 3, True), ('n', 'changed_to', 2, False),
            ('missing.deep', 'eq', 'x', False),
        ]
        for field, op, value, expected in cases:
            with self.subTest(field=field, op=op, value=value):
                self.assertEqual(match_condition(ctx, {'field': field, 'op': op, 'value': value}),
                                 expected)
        with self.assertRaises(ValueError):
            match_condition(ctx, {'field': 'n', 'op': 'like'})

    def test_defaults_and_overrides(self):
        self.fire()
        self.assertEqual(self.sent(), [('test.happened', [self.user.email], [], [])])
        self.assertEqual(self.nm.outbox[0]['subject'], 'Level 0')

        self.set_config({'subject_prefix': '[EMhub] ', 'footer': 'The facility',
                         'events': {'test.happened': {
                             'recipients': {'user': 'to', 'pi': 'cc', 'extra': 'bcc'},
                             'extra': [self.user.email.upper(), 'x@example.org'],
                             'subject': 'L={{ level }}'}}})
        self.nm.backend = MemoryBackend()
        self.fire(level=5)
        m = self.nm.outbox[0]
        self.assertEqual(m['to'], [self.user.email])
        self.assertEqual(m['cc'], [self.pi.email])
        self.assertEqual(m['bcc'], ['x@example.org'])  # the user only once
        self.assertEqual(m['subject'], '[EMhub] L=5')
        self.assertTrue(m['body'].endswith('-- \nThe facility\n'), m['body'])

        # Disabled event, and globally disabled
        self.set_config({'events': {'test.happened': {'enabled': False}}})
        self.nm.backend = MemoryBackend()
        self.assertEqual(self.fire(), [])
        self.set_config({'enabled': False})
        self.assertEqual(self.fire(), [])
        self.assertEqual(self.nm.outbox, [])

    def test_rules_every_match_sends(self):
        self.set_config({'rules': [
            {'id': 'high', 'event': 'test.happened', 'label': 'High',
             'when': [{'field': 'level', 'op': 'gte', 'value': 3}],
             'recipients': {'extra': 'to', 'staff': 'cc'}, 'extra': ['oncall@example.org'],
             'subject': 'HIGH {{ level }}'},
            {'id': 'tags', 'event': 'test.happened',
             'when': [{'field': 'tags', 'op': 'contains', 'value': 'a'}],
             'recipients': {'user': 'to'}},
            {'id': 'off', 'event': 'test.happened', 'enabled': False,
             'recipients': {'extra': 'to'}, 'extra': ['off@example.org']},
            {'id': 'other', 'event': 'issue.created', 'recipients': {'extra': 'to'},
             'extra': ['issues@example.org']},
        ]})
        self.fire(level=1)
        self.assertEqual([s[0] for s in self.sent()], ['test.happened', 'test.happened/tags'])
        self.nm.backend = MemoryBackend()
        self.fire(level=4)
        sent = self.sent()
        self.assertEqual(sent[0], ('test.happened', [self.user.email], [], []))
        self.assertEqual(sent[1][:2], ('test.happened/high', ['oncall@example.org']))
        self.assertEqual(sorted(sent[1][2]), self.managers)
        self.assertEqual(sent[2][0], 'test.happened/tags')
        self.assertEqual(self.nm.outbox[1]['subject'], 'HIGH 4')
        self.assertEqual(self.nm.outbox[2]['subject'], 'Level 4')  # the event's text

    def test_skip_actor_and_changed(self):
        self.set_config({'events': {'test.happened': {'skip_actor': True}},
                         'rules': [{'id': 'up', 'event': 'test.happened',
                                    'when': [{'field': 'level', 'op': 'changed_to', 'value': 2}],
                                    'recipients': {'extra': 'to'}, 'extra': ['up@example.org']}]})
        with self.app.test_request_context():
            user = self.app.dm.get_user_by(id=self.user.id)
            records = self.nm.notify('test.happened', user=user, actor=user,
                                     level=2, old_level=1)
        self.assertEqual([r['status'] for r in records], ['skipped', 'captured'])
        self.assertEqual(self.sent(), [('test.happened/up', ['up@example.org'], [], [])])

    def test_sandbox_and_fallback(self):
        nm = self.nm
        with self.app.test_request_context():
            with self.assertRaises(Exception):
                nm.render("{{ ''.__class__.__mro__ }}", {})
        # A config text that fails falls back to the default texts
        self.set_config({'events': {'test.happened': {
            'body': "{{ ''.__class__.__mro__[1].__subclasses__() }}"}}})
        records = self.fire(level=1)
        self.assertEqual(records[0]['status'], 'captured')
        self.assertIn('level 1', self.nm.outbox[0]['body'])

    def test_registry(self):
        nm = self.nm
        with self.assertRaises(Exception):
            nm.register(Event('test.happened'))
        nm.register(Event('test.removed', recipients={'extra': 'to'}, extra=['r@example.org'],
                          body='x'))
        nm.remove('test.removed')
        self.assertEqual(self.fire('test.removed'), [])
        self.assertIn('test.removed', nm.removed)
        with self.assertRaises(KeyError):  # undeclared ids fail in tests
            self.fire('test.unknown')

        nm.register(Event('test.ext', recipients={'user': 'to'},
                          context=lambda nm, user=None, **kw: {'user': {'name': user.name}},
                          subject='{{ user.name }}', body='{{ extra_var }}'))
        nm.register_recipient('robots', 'Robots', lambda nm, objs, s: ['robot@example.org'])
        nm.extend('test.ext', context=lambda nm, **kw: {'extra_var': 'extended'},
                  allow=['robots'])
        nm.update('test.ext', subject='Updated {{ user.name }}', recipients={'robots': 'to'})
        self.fire('test.ext')
        m = self.nm.outbox[0]
        self.assertEqual(m['to'], ['robot@example.org'])
        self.assertEqual(m['subject'], f'Updated {self.user.name}')
        self.assertEqual(m['body'], 'extended')

    def test_outbox_backend_and_log(self):
        folder = os.path.join(self.instance, 'outbox-test')
        self.nm.backend = OutboxBackend(folder)
        records = self.fire(level=7)
        self.assertEqual(records[0]['status'], 'captured')
        with open(os.path.join(folder, f"{records[0]['id']}.eml")) as f:
            eml = f.read()
        self.assertIn('Subject: Level 7', eml)
        self.assertIn('X-EMhub-Event: test.happened', eml)
        log = self.nm.read_log()
        self.assertEqual(log[0]['id'], records[0]['id'])
        self.nm.log_status(records[0], 'failed', error='boom')
        log = self.nm.read_log()
        self.assertEqual((log[0]['status'], log[0]['error']), ('failed', 'boom'))

    def test_validate(self):
        errors = self.nm.validate({
            'events': {'test.happened': {'recipients': {'robots': 'to', 'user': 'xx'},
                                         'extra': ['bad'], 'subject': '{{ x'},
                       'gone.event': {'enabled': False}},
            'rules': [{'id': 'a b', 'event': 'nope'},
                      {'id': 'r', 'event': 'test.happened', 'when': [{'field': 'level', 'op': 'like'}]},
                      {'id': 'r', 'event': 'test.happened'},
                      {'id': 'p', 'event': 'account.password_reset'}]})
        text = '\n'.join(errors)
        for e in ["recipient 'robots' is not allowed", "mode 'xx'", "invalid email 'bad'",
                  'subject', "invalid id 'a b'", "unknown event 'nope'", "unknown operator 'like'",
                  'duplicated id', 'is locked']:
            self.assertIn(e, text)
        self.assertNotIn('gone.event', text)  # kept and ignored

    def test_account_emails(self):
        # Password reset: locked, sent even with notifications off
        self.set_config({'enabled': False, 'events': {
            'account.password_reset': {'enabled': False, 'subject': 'changed'}}})
        client = self.app.test_client()
        r = client.post('/reset_password_request', data={'user-email': self.user.email})
        self.assertEqual(r.status_code, 302)
        m = self.nm.outbox[0]
        self.assertEqual((m['name'], m['to'], m['subject']),
                         ('account.password_reset', [self.user.email], 'Reset your password'))
        self.assertIn('/do_reset_password/', m['body'])

    def test_api(self):
        user, manager = self.client_for(self.user), self.client_for(self.manager)
        args = {'attrs': {'dst': ['a@example.org'], 'subject': 'S', 'body': 'B'}}
        self.assertIn('Only managers', as_json(user.post('/api/send_email', json=args))['error'])
        self.assertEqual(as_json(manager.post('/api/send_email', json=args)), {'result': True})
        self.assertEqual(self.sent(), [('send_email', ['a@example.org'], [], [])])

        # Preview with the sample, and a test message (logged, not sent)
        config = {'rules': [{'id': 'hi', 'event': 'test.happened', 'subject': 'Hi {{ user.name }}',
                             'when': [{'field': 'level', 'op': 'gte', 'value': 5}],
                             'recipients': {'extra': 'to'}, 'extra': ['hi@example.org']}]}
        r = as_json(manager.post('/api/notifications_preview', json={'attrs': {
            'name': 'test.happened/hi', 'config': config, 'test': True}}))
        m = r['message']
        self.assertEqual((m['subject'], m['to'], m['matched'], m['status']),
                         (f'Hi {self.user.name}', ['hi@example.org'], False, 'test'))
        self.assertEqual(len(self.nm.outbox), 1)  # not delivered
        r = as_json(manager.post('/api/notifications_preview', json={'attrs': {
            'name': 'test.happened', 'config': {'events': {'test.happened': {
                'body': '{{ nope }}'}}}}}))
        self.assertIn("'nope' is undefined", r['error'])
        r = as_json(user.post('/api/notifications_preview', json={'attrs': {'name': 'test.happened'}}))
        self.assertIn('Only managers', r['error'])

        # Save: validated
        r = as_json(manager.post('/api/notifications_save', json={'attrs': {
            'config': {'rules': [{'id': 'x', 'event': 'nope'}]}}}))
        self.assertTrue(r['errors'])
        config['rules'][0]['when'].append({'field': 'unknown_var', 'op': 'empty'})
        r = as_json(manager.post('/api/notifications_save', json={'attrs': {'config': config}}))
        self.assertTrue(r['saved'])
        self.assertIn("unknown field 'unknown_var'", r['warnings'][0])
        self.assertEqual(self.nm.config()['rules'][0]['id'], 'hi')

        # Resend a failed message
        rec = self.nm.read_log()[0]
        self.assertEqual(rec['status'], 'test')
        self.assertIn('error', as_json(manager.post('/api/notifications_resend', json={'attrs': {'id': rec['id']}})))
        self.nm.log_status(rec, 'failed', error='smtp down')
        r = as_json(manager.post('/api/notifications_resend', json={'attrs': {'id': rec['id']}}))
        self.assertEqual(r['message']['status'], 'captured')

    def test_release_migration(self):
        """ The release script moves the issue recipients of config:issues. """
        from emhub.tests.test_issue_report import load_script
        script = load_script()
        notify = {'email': ['staff@example.org'], 'reporter_updates': False,
                  'resources': {'Krios01 ': ['k@example.org'], 'Arctica01': []}}
        config = script.build_notifications(None, notify)
        self.assertEqual(config['events'], {
            'issue.created': {'recipients': {'extra': 'to'}, 'extra': ['staff@example.org']},
            'issue.updated': {'enabled': False}})
        self.assertEqual([(r['id'], r['when'][0]['value'], r['extra']) for r in config['rules']],
                         [('krios01', 'Krios01', ['k@example.org'])])
        self.assertEqual(self.nm.validate(config), [])
        # Existing settings are kept, running it again changes nothing
        config['events']['issue.created']['extra'] = ['new@example.org']
        self.assertEqual(script.build_notifications(config, notify), config)

    def test_page(self):
        r = self.client_for(self.manager).post('/get_content', data={'content_id': 'notifications'})
        html = r.get_data(as_text=True)
        for text in ['Notifications', 'Test event', 'issue.created', 'New issue report',
                     'Password reset', 'Outbox']:
            self.assertIn(text, html)
        r = self.client_for(self.user).post('/get_content', data={'content_id': 'notifications'})
        self.assertIn('Only managers', r.get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()
