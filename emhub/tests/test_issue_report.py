# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
"""
Tests of the instrument issue reports (Instrument Help, dc_issues.py):
'issue_report' entries in the instrument logbooks.

Run with:  python -m unittest emhub.tests.test_issue_report
"""

import importlib.util
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace

from emhub.data import DataManager
from emhub.data.imports.test import TestData

HERE = os.path.dirname(os.path.abspath(__file__))
TEST_JSON = os.path.join(HERE, '..', 'data', 'imports', 'test_instance_data.json')
SCRIPT = os.path.join(HERE, '..', 'client', 'scripts', '202612_updates_releaseJan27.py')

# A tiny PNG image
PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00'
       b'\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05'
       b'\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82')


def as_json(resp):
    """ EMhub API responses are JSON, but not sent as application/json. """
    return json.loads(resp.get_data(as_text=True))


def load_script():
    """ The release script (its name starts with a date, so load it by path). """
    spec = importlib.util.spec_from_file_location('issue_report_script', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Outbox:
    """ Messages captured by the memory mail backend (TESTING). """
    def __init__(self, nm):
        self.nm = nm

    @property
    def sent(self):
        return [{'to': m['to'] + m['cc'] + m['bcc'], 'subject': m['subject'],
                 'body': m['body'], 'name': m['name']} for m in self.nm.outbox]

    def clear(self):
        self.nm.outbox.clear()


class ApiClient:
    """ The dc.request(method, jsonData) of the EMhub client, over a Flask
    test client, to run the release script functions. """
    def __init__(self, client):
        self.client = client

    def request(self, method, jsonData=None):
        resp = self.client.post(f'/api/{method}', json=jsonData or {})
        data = as_json(resp)
        if isinstance(data, dict) and 'error' in data:
            raise Exception(data['error'])
        return SimpleNamespace(json=lambda: data)


class TestIssueReport(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.instance = tempfile.mkdtemp(prefix='emhub-issue-report-')
        dm = DataManager(cls.instance, cleanDb=True)
        TestData(dm, TEST_JSON, fix_dates=True)
        dm.close()
        cls._old_instance = os.environ.get('EMHUB_INSTANCE')
        os.environ['EMHUB_INSTANCE'] = cls.instance

        from emhub import create_app
        cls.app = create_app({'TESTING': True, 'SECRET_KEY': 'test'})
        cls.mail = Outbox(cls.app.nm)
        dm = cls.app.dm

        # Plain values: the DB objects are detached after each request
        def _ns(obj, *attrs):
            return SimpleNamespace(**{a: getattr(obj, a) for a in attrs})

        users = dm.get_users()
        plain = [u for u in users if u.roles == ['user'] and u.is_active and u.email]
        cls.reporter, cls.other = [_ns(u, 'id', 'email', 'name') for u in plain[:2]]
        cls.manager = _ns(next(u for u in users if u.is_manager and not u.is_admin),
                          'id', 'email', 'name')
        cls.admin = _ns(next(u for u in users if u.is_admin), 'id', 'email', 'name')
        cls.krios = _ns(dm.get_resource_by(name='Krios01'), 'id', 'name')
        cls.vitrobot = _ns(dm.get_resource_by(name='Vitrobot01'), 'id', 'name')
        cls.arctica_id = dm.get_resource_by(name='Arctica01').id

        # Set up the forms as the script does, with the real problem areas
        script = load_script()
        resources = [{'name': r.name, 'tags': r.tags} for r in dm.get_resources()]
        config = script.build_issues_config(None, resources)
        cls.config = config
        # Issue recipients, as the release script moves them from config:issues
        notifications = script.build_notifications(None, {
            'email': ['staff@example.org'], 'resources': {'Krios01': ['krios@example.org']},
            'reporter_updates': True})
        client = cls.client_for(cls.manager)
        for name, definition in [('config:issues', config),
                                 ('config:notifications', notifications),
                                 ('entry_form:issue_report', script.ISSUE_REPORT_FORM)]:
            resp = client.post('/api/create_form', json={'attrs': {
                'name': name, 'definition': definition}})
            assert 'form' in as_json(resp), resp.get_data(as_text=True)[:500]

        # Krios01 and Vitrobot01 have a logbook, Arctica01 does not
        cls.logbooks = {}
        for r in (cls.krios, cls.vitrobot):
            resp = client.post('/api/create_project', json={'attrs': {
                'status': 'special:logbook', 'title': r.name, 'description': '',
                'extra': {'entries_menu': [], 'resource_id': r.id}}})
            cls.logbooks[r.id] = as_json(resp)['project']['id']

    @classmethod
    def tearDownClass(cls):
        if cls._old_instance is None:
            os.environ.pop('EMHUB_INSTANCE', None)
        else:
            os.environ['EMHUB_INSTANCE'] = cls._old_instance
        shutil.rmtree(cls.instance, ignore_errors=True)

    def setUp(self):
        self.mail.clear()

    # ------------------------- helpers ---------------------------------------
    @classmethod
    def client_for(cls, user):
        client = cls.app.test_client()
        with client.session_transaction() as sess:
            sess['_user_id'] = str(user.id)
            sess['_fresh'] = True
        return client

    def report(self, user=None, resource=None, files=None, title='', **data):
        """ Create an issue report as the user, return the JSON response. """
        resource = resource or self.krios
        values = {'severity': 'degraded', 'problem_area': 'stage', 'symptoms': 'drift',
                  'contact': 'Room 101', 'tried': 'Checked the stage'}
        values.update(data)
        attrs = {'type': 'issue_report', 'project_id': self.logbooks[resource.id],
                 'title': title, 'description': 'Drift above 5 A/s',
                 'extra': {'data': values}}
        form = {'attrs': json.dumps(attrs)}
        for key, (name, content) in (files or {}).items():
            form[key] = (io.BytesIO(content), name)
        client = self.client_for(user or self.reporter)
        return as_json(client.post('/api/create_entry', data=form,
                                   content_type='multipart/form-data'))

    def entry(self, entry_id):
        with self.app.app_context():
            dm = self.app.dm
            e = dm.get_entry_by(id=entry_id)
            dm._db_session.refresh(e)
            return e

    def update(self, user, entry_id, data):
        e = self.entry(entry_id)
        attrs = {'id': e.id, 'type': e.type, 'project_id': e.project_id,
                 'title': e.title, 'description': e.description,
                 'extra': {'data': data}}
        return as_json(self.client_for(user).post('/api/update_entry',
                                                  json={'attrs': attrs}))

    def content(self, user, **params):
        r = self.client_for(user).post('/get_content', data=params)
        return r.get_data(as_text=True)

    # ------------------------- tests -----------------------------------------
    def test_config_areas(self):
        """ All the problem areas of #190 are in the config, ids are unique. """
        areas = self.config['problem_areas']
        self.assertEqual(len(areas), 40)
        self.assertEqual(len({a['id'] for a in areas}), 40)
        for a in areas:
            ids = [s['id'] for s in a['symptoms']]
            self.assertEqual(len(ids), len(set(ids)), a['id'])
        self.assertEqual(self.config['resource_types']['Krios01'], 'tem')
        self.assertEqual(self.config['resource_types']['Vitrobot01'], 'plunge')

    def test_user_reports_issue(self):
        r = self.report(files={'photo1_file': ('photo1.png', PNG)})
        self.assertIn('entry', r, r)
        e = self.entry(r['entry']['id'])
        data = e.extra['data']
        self.assertEqual(e.creation_user_id, self.reporter.id)
        self.assertTrue(e.title.startswith('Stage'))
        self.assertEqual(data['severity'], 'degraded')
        self.assertEqual(data['status'], 'medium')
        self.assertEqual(len(data['actions']), 1)
        self.assertEqual(data['actions'][0]['user'], self.reporter.id)
        self.assertEqual(data['photo1_file'], 'photo1.png')
        with self.app.app_context():
            self.assertTrue(os.path.exists(self.app.dm.get_entry_path(e, 'photo1.png')))
        # Staff of the facility, and the instrument staff by its rule
        self.assertEqual([(m['name'], m['to']) for m in self.mail.sent],
                         [('issue.created', ['staff@example.org']),
                          ('issue.created/krios01', ['krios@example.org'])])
        self.assertIn('Room 101', self.mail.sent[0]['body'])
        self.assertIn('Krios01', self.mail.sent[0]['subject'])

    def test_severity_raised_to_minimum(self):
        r = self.report(problem_area='loader', symptoms='ln2', severity='question')
        data = self.entry(r['entry']['id']).extra['data']
        self.assertEqual(data['severity'], 'stop')
        self.assertEqual(data['status'], 'critical')
        self.assertIn('urgency raised', data['actions'][0]['action'])

    def test_invalid_reports(self):
        cases = [
            ({'problem_area': 'fib'}, 'problem area'),  # FIB area on a TEM
            ({'symptoms': 'drift,nope'}, 'Unknown symptom'),
            ({'severity': 'whatever'}, 'how urgent'),
        ]
        for data, error in cases:
            with self.subTest(data=data):
                r = self.report(**data)
                self.assertNotIn('entry', r)
                self.assertIn(error, r['error'])

    def test_plunge_freezer_areas(self):
        r = self.report(resource=self.vitrobot, problem_area='plunge_blot', symptoms='')
        self.assertIn('entry', r, r)
        r = self.report(resource=self.vitrobot, problem_area='stage', symptoms='')
        self.assertIn('problem area', r['error'])

    def test_only_staff_update(self):
        entry_id = self.report()['entry']['id']
        data = self.entry(entry_id).extra['data']
        data['actions'].append({'date': '2030/01/01', 'status': 'solved',
                                'user': self.reporter.id, 'action': 'Fixed it myself'})
        r = self.update(self.reporter, entry_id, data)
        # Refused by the API project check, or by issue_report_validate
        self.assertRegex(r.get('error', ''), 'Only staff|do not have permissions')
        self.assertEqual(len(self.entry(entry_id).extra['data']['actions']), 1)

    def test_staff_follow_up(self):
        entry_id = self.report()['entry']['id']
        self.mail.clear()
        data = self.entry(entry_id).extra['data']
        first_date = data['actions'][0]['date']
        data['actions'].append({'date': first_date, 'status': 'solved',
                                'user': self.manager.id, 'action': 'Resolved: re-aligned'})
        r = self.update(self.manager, entry_id, data)
        self.assertIn('entry', r, r)
        data = self.entry(entry_id).extra['data']
        self.assertEqual(data['status'], 'solved')
        # Fields not in the request are kept (e.g. the photos)
        self.assertEqual(data['problem_area'], 'stage')
        # The reporter gets the update
        self.assertEqual([m['to'] for m in self.mail.sent], [[self.reporter.email]])
        self.assertIn('re-aligned', self.mail.sent[0]['body'])

    def test_bad_history(self):
        entry_id = self.report()['entry']['id']
        data = self.entry(entry_id).extra['data']
        data['actions'].append({'date': '2000/01/01', 'status': 'low',
                                'user': self.manager.id, 'action': 'x'})
        r = self.update(self.manager, entry_id, data)
        self.assertIn('chronological', r.get('error', ''))

    def test_report_page(self):
        """ The Instrument Help page opens the dialog with the url arguments. """
        html = self.content(self.other, content_id='issue_report', booking_id='12')
        self.assertIn('Instrument Help', html)
        self.assertIn('showIssueReport({"booking_id": "12"})', html)

    def test_report_dialog(self):
        self.report(title='Visible open issue')
        html = self.content(self.other, content_id='issue_report_dialog',
                            resource_id=str(self.krios.id))
        self.assertIn('Report an instrument problem', html)
        self.assertIn('modal-dialog', html)
        for button in ['Send to staff', 'Clear form', 'Cancel']:
            self.assertIn(button, html)
        self.assertNotIn('Issues in Logbooks', html)
        # No booking: no booking card, the instrument is picked in step 1
        self.assertIn('var REPORT_FOR = null;', html)
        self.assertNotIn('id="ir-for"', html)
        self.assertIn('Which instrument?', html)
        self.assertIn('Krios01', html)
        self.assertIn('Visible open issue', html)
        self.assertNotIn('Arctica01', html)  # no logbook
        self.assertIn('"logbook_id"', html)

    def test_issue_view(self):
        entry_id = self.report(title='Issue view test')['entry']['id']
        html = self.content(self.manager, content_id='entry_report', entry_id=str(entry_id))
        self.assertIn('Issue view test', html)
        self.assertIn('Add update', html)
        html = self.content(self.reporter, content_id='entry_report', entry_id=str(entry_id))
        self.assertIn('Issue view test', html)
        self.assertNotIn('Add update', html)
        html = self.content(self.other, content_id='entry_report', entry_id=str(entry_id))
        self.assertIn('only see your own', html)

    def test_no_logbook_notice(self):
        """ Staff see which instruments have no logbook (no reports there). """
        html = self.content(self.manager, content_id='issue_report_dialog')
        self.assertIn('Create Instrument Logbook', html)
        self.assertRegex(html, r'Without one: [^<]*Arctica01')
        html = self.content(self.other, content_id='issue_report_dialog')
        self.assertNotIn('Create Instrument Logbook', html)

    def test_logbook_form_defaults(self):
        """ New instrument logbooks get the issue reports in their menu. """
        html = self.content(self.manager, content_id='logbook_form',
                            logbook_id='0', resources='1')
        # Selected entry types are the active chips (title = entry type)
        self.assertRegex(html, r'dl-chip active"[^>]*title="issue_report"')
        self.assertNotIn('Krios01</option>', html)  # it already has a logbook

    def test_logbook_without_entry_types(self):
        """ A logbook created from the web UI without entry types does not
        break the Logbooks page. """
        client = self.client_for(self.manager)
        r = as_json(client.post('/api/create_project', json={'attrs': {
            'status': 'special:logbook', 'title': 'Empty menu', 'description': '',
            'extra': {'entries_menu': []}}}))
        self.assertIn('project', r, r)
        r = client.post('/get_content', data={'content_id': 'logbooks'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('Empty menu', r.get_data(as_text=True))

    # ------------------------- reporting from a booking ----------------------
    def booking(self, resource, start_days, end_days, owner=None, title='B'):
        """ Booking from now + start_days to now + end_days (can be < 0). """
        import datetime as dt
        with self.app.app_context():
            dm = self.app.dm
            now = dm.now()
            owner_id = (owner or self.reporter).id
            # All user ids given: create_basic_booking does not use dm._user
            b = dm.create_basic_booking({
                'resource_id': resource.id, 'title': title, 'type': 'booking',
                'start': now + dt.timedelta(days=start_days),
                'end': now + dt.timedelta(days=end_days),
                'owner_id': owner_id, 'operator_id': self.manager.id,
                'creator_id': self.manager.id})
            dm._db_session.add(b)
            dm._db_session.commit()
            return b.id

    def can_report(self, user_id, booking_id):
        import flask_login
        with self.app.test_request_context():
            dm = self.app.dm
            flask_login.login_user(dm.get_user_by(id=user_id))
            return self.app.dc.can_report_issue(dm.get_booking_by(id=booking_id))

    def test_can_report_issue(self):
        now = self.booking(self.krios, -0.1, 0.1)
        ended_today = self.booking(self.krios, -2, -0.01)
        old = self.booking(self.krios, -5, -3)
        future = self.booking(self.krios, 1.5, 2)
        no_logbook = self.booking(SimpleNamespace(id=self.arctica_id), -0.1, 0.1)
        with self.app.app_context():
            pi = self.app.dm.get_user_by(id=self.reporter.id).get_pi()
            pi_id = pi.id if pi else None

        self.assertTrue(self.can_report(self.reporter.id, now))  # owner
        self.assertTrue(self.can_report(self.reporter.id, ended_today))
        self.assertFalse(self.can_report(self.reporter.id, old))
        self.assertFalse(self.can_report(self.reporter.id, future))
        self.assertFalse(self.can_report(self.reporter.id, no_logbook))
        self.assertFalse(self.can_report(self.other.id, now))  # not owner or PI
        # Managers at any time, also to record past problems
        self.assertTrue(self.can_report(self.manager.id, now))
        self.assertTrue(self.can_report(self.manager.id, old))
        self.assertTrue(self.can_report(self.manager.id, future))
        self.assertFalse(self.can_report(self.manager.id, no_logbook))
        if pi_id and pi_id != self.reporter.id:
            self.assertTrue(self.can_report(pi_id, now))

    def test_report_from_booking(self):
        bid = self.booking(self.krios, -2, -0.01, title='Yesterday booking')
        def _dialog(user):
            html = self.content(user, content_id='issue_report_dialog', booking_id=str(bid))
            report_for = json.loads(re.search(r'var REPORT_FOR = (.*?);\n', html).group(1))
            selected = json.loads(re.search(r'var selected = (.*?);\n', html).group(1))
            return html, report_for, selected

        html, report_for, selected = _dialog(self.reporter)
        self.assertEqual(report_for['booking_id'], bid)
        self.assertIn(f'#{bid} Yesterday booking', html)
        # The instrument of the booking is fixed, in the booking card
        self.assertEqual(selected, self.krios.id)
        self.assertIn('id="ir-for"', html)
        self.assertNotIn('Which instrument?', html)
        # Not the owner or PI: reported for no booking, any instrument
        html, report_for, selected = _dialog(self.other)
        self.assertIsNone(report_for)
        self.assertNotIn('id="ir-for"', html)
        self.assertIn('Which instrument?', html)

        r = self.report(booking_id=str(bid), title='From a booking')
        self.assertEqual(self.entry(r['entry']['id']).extra['data']['booking_id'], bid)
        html = self.content(self.manager, content_id='entry_report', entry_id=str(r['entry']['id']))
        self.assertIn('Yesterday booking', html)
        # A booking of another instrument is refused
        other = self.booking(self.vitrobot, -0.1, 0.1)
        r = self.report(booking_id=str(other))
        self.assertIn('Invalid booking', r['error'])

    def test_release_script(self):
        """ update_issues of the release script: keeps the facility settings,
        creates the missing logbooks and adds Issue Report to their menus. """
        script = load_script()
        # An old 'logbook_microscope' entry and its form, in the menu
        krios = self.logbooks[self.krios.id]
        dc = ApiClient(self.client_for(self.admin))
        dc.request('create_form', {'attrs': {'name': script.OLD_LOGBOOK_FORM,
                                             'definition': {'title': 'Logbook Microscope'}}})
        old_id = dc.request('create_entry', {'attrs': {
            'project_id': krios, 'type': script.OLD_LOGBOOK_TYPE, 'title': 'Old entry',
            'extra': {'data': {'tags': [], 'actions': [
                {'date': '2026/06/10', 'status': 'solved', 'user': '1', 'action': 'Fixed'}]}}}}).json()['entry']['id']
        dc.request('update_project', {'attrs': {'id': krios, 'extra': {'entries_menu': [
            [script.OLD_LOGBOOK_TYPE, 'Logbook Microscope'], ['issue_report', 'Issue Report']]}}})
        dc = ApiClient(self.client_for(self.admin))
        forms = {f['name']: f for f in dc.request('get_forms').json()}
        resources = {r['id']: r for r in dc.request('get_resources').json()}
        script.LOGBOOK_RESOURCES = [rid for rid, r in resources.items()
                                    if r['name'] in ('Talos', 'Vitrobot01')]

        script.update_issues(dc, forms, resources, dry_run=True)
        self.assertFalse(self.logbook_of('Talos'))  # nothing changed
        self.assertEqual(self.entry(old_id).type, script.OLD_LOGBOOK_TYPE)

        script.update_issues(dc, forms, resources, dry_run=False)
        with self.app.app_context():
            config = self.app.dm.get_config('issues')
        self.assertNotIn('notify', config)  # moved to config:notifications
        self.assertEqual(len(config['problem_areas']), 40)
        talos = self.logbook_of('Talos')
        self.assertEqual(len(talos), 1)
        self.assertIn('issue_report', [m[0] for m in talos[0]['extra']['entries_menu']])
        vitrobot = self.logbook_of('Vitrobot01')
        self.assertEqual(vitrobot[0]['id'], self.logbooks[self.vitrobot.id])
        self.assertIn('issue_report', [m[0] for m in vitrobot[0]['extra']['entries_menu']])

        # The old entry is an issue logged by staff, its type is gone
        e = self.entry(old_id)
        self.assertEqual(e.type, 'issue_report')
        self.assertEqual(e.extra['data']['origin'], 'staff')
        self.assertEqual(e.extra['data']['status'], 'solved')
        self.assertEqual(self.mail.sent, [])
        self.assertEqual(self.logbook_of('Krios01')[0]['extra']['entries_menu'],
                         [['issue_report', 'Issue Report']])
        self.assertNotIn(script.OLD_LOGBOOK_FORM, [f['name'] for f in dc.request('get_forms').json()])

        # Running it again changes nothing
        forms = {f['name']: f for f in dc.request('get_forms').json()}
        script.update_issues(dc, forms, resources, dry_run=False)
        self.assertEqual(len(self.logbook_of('Talos')), 1)

    def test_release_news(self):
        """ update_news of the release script: the active news become
        inactive and the guidelines news is created (active, warning) once. """
        script = load_script()
        dc = ApiClient(self.client_for(self.admin))
        project_id = min(p['id'] for p in dc.request('get_projects', {
            'condition': 'status="special:news"'}).json())

        def news(title, active):
            return dc.request('create_entry', {'attrs': {
                'type': 'news', 'project_id': project_id, 'title': title,
                'description': '<p>Old</p>', 'date': '2026-11-02T14:00:00.000Z',
                'extra': {'data': {'type': 'info', 'active': active}}}}).json()['entry']['id']

        old_active, old_inactive = news('Old banner', True), news('Older', False)
        resources = {r['id']: r for r in dc.request('get_resources').json()}
        script.REQUEST_RESOURCES = {self.krios.id: {'days': 2}, self.arctica_id: {'days': 1}}

        script.update_news(dc, resources, dry_run=True)
        self.assertTrue(self.entry(old_active).extra['data']['active'])  # nothing changed

        for _ in range(2):  # running it again changes nothing
            script.update_news(dc, resources, dry_run=False)
            entries = dc.request('get_entries', {'condition': "type='news'"}).json()
            active = [e for e in entries if e['extra']['data'].get('active')]
            self.assertEqual([e['title'] for e in active], [script.NEWS_TITLE])
            self.assertFalse(self.entry(old_inactive).extra['data']['active'])
            new = active[0]
            self.assertEqual(new['project_id'], project_id)
            self.assertEqual(new['extra']['data'], {'type': 'warning', 'active': True})
            self.assertIn('Krios01 and Arctica01 can not be booked directly',
                          new['description'])
            self.assertIn('at least 48 hours', new['description'])

        # A row per guideline linked to its guide, as the Documentation page
        for url in ('pages/?page_id=booking_instruments#1-before-you-book-an-active-project',
                    'pages/?page_id=booking_rules#projects-and-samples',
                    'pages/?page_id=issue_reports#1-report-a-problem',
                    'pages/?page_id=index'):
            self.assertIn(f'href="{url}"', new['description'])

        # The Dashboard shows only the guidelines banner (its HTML opens in
        # a dialog, from the JSON of the news)
        html = self.content(self.reporter, content_id='dashboard')
        self.assertIn(script.NEWS_TITLE, html)
        self.assertIn('Projects and samples', html)
        self.assertNotIn('Old banner', html)

    def logbook_of(self, name):
        dc = ApiClient(self.client_for(self.manager))
        rid = next(r['id'] for r in dc.request('get_resources').json() if r['name'] == name)
        return [p for p in dc.request('get_projects', {
                    'condition': 'status="special:logbook"'}).json()
                if (p.get('extra') or {}).get('resource_id') == rid]

    def test_logbooks_new_badge(self):
        self.report(title='Pending issue')
        html = self.content(self.manager, content_id='logbooks_entries_content',
                            logbook=str(self.logbooks[self.krios.id]))
        self.assertIn('Pending issue', html)
        self.assertIn('>new</span>', html)

    def test_logbooks_page(self):
        """ Logbooks page: instruments grouped as in config:issues, with
        their image and type, and the cards and list views. """
        self.report(title='Pending issue')
        html = self.content(self.manager, content_id='logbooks')
        self.assertNotIn('Traceback', html)
        for view in ('id="lb-cards"', 'id="lb-list"', 'data-view="list"'):
            self.assertIn(view, html)
        tem_group = next(g['label'] for g in self.config['instrument_groups']
                         if 'tem' in (g.get('types') or []))
        self.assertIn(tem_group, html)
        self.assertIn(self.config['instrument_types']['tem'], html)
        self.assertRegex(html, r'class="lb-new">\d+ new<')
        self.assertIn('All entries', html)

    def test_logbook_entries_page(self):
        """ Entries page: one logbook (with its card), several logbooks
        (with a Logbook column) and the date range. """
        self.report(title='Entry in range')
        krios, vitro = self.logbooks[self.krios.id], self.logbooks[self.vitrobot.id]
        html = self.content(self.manager, content_id='logbook_content', logbook=str(krios))
        self.assertNotIn('Traceback', html)
        self.assertIn('Entry in range', html)
        self.assertIn('id="logbooks-entries-content"', html)  # left panel + right panel
        self.assertRegex(html, r'value="%d" checked' % krios)
        self.assertNotRegex(html, r'value="%d" checked' % vitro)
        self.assertNotIn('<th style="width: 120px">Logbook</th>', html)
        self.assertIn(self.config['instrument_types']['tem'], html)  # logbook card

        html = self.content(self.manager, content_id='logbooks_entries_content',
                            logbook=f'{krios},{vitro}')
        self.assertIn('<th style="width: 120px">Logbook</th>', html)
        self.assertIn('Entry in range', html)
        self.assertNotIn('id="lb-daterange"', html)  # only the right panel

        html = self.content(self.manager, content_id='logbooks_entries_content',
                            logbook=str(krios), start='2001/01/01', end='2001/12/31')
        self.assertNotIn('Entry in range', html)
        self.assertIn('2001/01/01', html)

    def test_entry_dialog(self):
        """ Issues open in their own dialog (form config 'dialog'): report
        and history with thumbnails that open in a larger view. """
        entry_id = self.report(title='Dialog issue',
                               files={'photo1_file': ('photo1.png', PNG)})['entry']['id']
        krios = str(self.logbooks[self.krios.id])
        html = self.content(self.manager, content_id='entry_dialog', entry_id=str(entry_id),
                            entry_project_id=krios, mode='view')
        self.assertNotIn('Traceback', html)
        for text in ['modal-dialog', 'Dialog issue', 'History', 'Add update', 'Resolve',
                     'ird-lightbox', 'class="ird-thumb"', 'Reported by a user']:
            self.assertIn(text, html)
        # A new issue logged by staff
        html = self.content(self.manager, content_id='entry_dialog', entry_id='',
                            entry_project_id=krios, entry_type='issue_report')
        self.assertIn('Create issue', html)
        self.assertIn('data-tag="LN2"', html)
        html = self.content(self.reporter, content_id='entry_dialog', entry_id='',
                            entry_project_id=krios, entry_type='issue_report')
        self.assertIn('Only staff can log issues', html)
        # Before the release script, the issue form has no 'dialog': issues
        # still open in their dialog (registered in dc.entry_dialogs)
        no_dialog = lambda dm, name, default={}: {'config': {'report': 'issue_report_view'}}
        views = [dict(content_id='entry_dialog', entry_id=str(entry_id), mode='view'),
                 dict(content_id='entry_report', entry_id=str(entry_id))]
        with mock.patch.object(type(self.app.dm), 'get_form_definition', no_dialog):
            for params in views:
                html = self.content(self.manager, **params)
                self.assertNotIn('Save PDF', html)
                self.assertIn('Add update', html)
            # Types with only a report: View shows it (it included itself)
            with mock.patch.dict(self.app.dc.entry_dialogs, clear=True):
                for params in views:
                    html = self.content(self.manager, **params)
                    self.assertNotIn('Traceback', html)
                    self.assertIn('Save PDF', html)
                    self.assertIn('Dialog issue', html)
        html = self.content(self.manager, content_id='entry_report', entry_id=str(entry_id))
        self.assertNotIn('Save PDF', html)
        self.assertIn('Add update', html)
        # Types without a dialog: the generic entry form
        html = self.content(self.manager, content_id='entry_dialog', entry_id='',
                            entry_project_id=krios, entry_type='note')
        self.assertNotIn('Traceback', html)
        self.assertIn('onEntryOkButtonClick', html)

    def staff_issue(self, user=None, files=None, project_id=None, **data):
        values = {'origin': 'staff', 'tags': ['LN2'],
                  'actions': [{'date': '2030/01/01', 'status': 'high',
                               'user': str(self.manager.id), 'action': 'Dewar not filling'}]}
        values.update(data)
        attrs = {'type': 'issue_report', 'project_id': project_id or self.logbooks[self.krios.id],
                 'title': 'Nitrogen filling failed', 'description': 'Ticket 123',
                 'extra': {'data': values}}
        form = {'attrs': json.dumps(attrs)}
        for key, (name, content) in (files or {}).items():
            form[key] = (io.BytesIO(content), name)
        client = self.client_for(user or self.manager)
        return as_json(client.post('/api/create_entry', data=form,
                                   content_type='multipart/form-data'))

    def test_staff_logged_issue(self):
        """ Issues logged by staff: no report fields, no emails, never new,
        and pictures uploaded with the history rows. """
        r = self.staff_issue(files={'upload_file': ('row1_dewar.png', PNG)},
                             actions=[{'date': '2030/01/01', 'status': 'high', 'user': str(self.manager.id),
                                       'action': 'Dewar', 'image_file': 'row1_dewar.png'}])
        self.assertIn('entry', r, r)
        entry_id = r['entry']['id']
        e = self.entry(entry_id)
        data = e.extra['data']
        self.assertEqual(data['status'], 'high')
        self.assertEqual(data['tags'], ['LN2'])
        with self.app.app_context():
            self.assertTrue(os.path.exists(self.app.dm.get_entry_path(e, 'row1_dewar.png')))
        self.assertEqual(self.mail.sent, [])
        from emhub.data.content.dc_issues import issue_pending
        self.assertFalse(issue_pending(data))  # never 'new'

        # A new row with a picture: no email, the picture shown as a thumbnail
        data['actions'].append({'date': '2030/01/02', 'status': 'solved', 'user': str(self.manager.id),
                                'action': 'Refilled', 'image_file': 'row2_ok.png'})
        attrs = {'id': entry_id, 'type': e.type, 'project_id': e.project_id, 'title': e.title,
                 'description': e.description, 'extra': {'data': data}}
        r = as_json(self.client_for(self.manager).post('/api/update_entry', data={
            'attrs': json.dumps(attrs), 'upload_file': (io.BytesIO(PNG), 'row2_ok.png')},
            content_type='multipart/form-data'))
        self.assertIn('entry', r, r)
        data = self.entry(entry_id).extra['data']
        self.assertEqual(data['status'], 'solved')
        self.assertNotIn('upload_file', data)
        self.assertEqual(self.mail.sent, [])
        html = self.content(self.manager, content_id='entry_dialog', entry_id=str(entry_id))
        self.assertEqual(html.count('class="ird-thumb"'), 2)
        self.assertIn('Logged by staff', html)

        # Users can not log issues as staff, a title is required
        r = self.staff_issue(user=self.reporter)
        self.assertIn('Only staff', r.get('error', ''))
        r = self.staff_issue(actions=[])
        self.assertIn('can not be empty', r.get('error', ''))

        # Staff log issues also in logbooks of no instrument (e.g. Computing)
        client = self.client_for(self.manager)
        general = as_json(client.post('/api/create_project', json={'attrs': {
            'status': 'special:logbook', 'title': 'Computing', 'description': '',
            'extra': {'entries_menu': [['issue_report', 'Issue Report']]}}}))['project']['id']
        r = self.staff_issue(project_id=general)
        self.assertIn('entry', r, r)
        html = self.content(self.manager, content_id='entry_dialog', entry_id='',
                            entry_project_id=str(general), entry_type='issue_report')
        self.assertIn('Create issue', html)

    def test_entry_type_change(self):
        """ Only admins can change the type of an entry (release scripts). """
        entry_id = self.staff_issue()['entry']['id']
        e = self.entry(entry_id)
        attrs = {'id': entry_id, 'type': 'note', 'extra': e.extra, 'validate': False}
        r = as_json(self.client_for(self.manager).post('/api/update_entry', json={'attrs': attrs}))
        self.assertIn('Only admins', r.get('error', ''))
        r = as_json(self.client_for(self.admin).post('/api/update_entry', json={'attrs': attrs}))
        self.assertIn('entry', r, r)
        self.assertEqual(self.entry(entry_id).type, 'note')

    def test_logbooks_group_links(self):
        """ Each instrument group links to the entries of its logbooks. """
        html = self.content(self.manager, content_id='logbooks')
        krios = self.logbooks[self.krios.id]
        links = re.findall(r'content_id=logbook_content&amp;logbook=([\d%C,]+)"\s+title="Entries of', html)
        self.assertTrue(links, html[:300])
        ids = [l.replace('%2C', ',') for l in links]
        self.assertTrue(any(str(krios) in i.split(',') for i in ids), ids)

    def test_insights_compute(self):
        """ Insights from known issue rows (see issue_insights.py). """
        import datetime as dt
        from emhub.data.content.issue_insights import compute
        D = dt.date

        def row(id, day, staff=False, area='Stage', lab='Lab A', actions=()):
            return {'id': id, 'title': f'#{id}', 'logbook_id': 1, 'date': day, 'staff': staff,
                    'status': actions[-1][1] if actions else '', 'area': '' if staff else area,
                    'symptoms': [], 'reporter': 'x', 'lab': lab, 'actions': list(actions)}

        issues = [
            row(1, D(2026, 11, 2), actions=[('2026/11/02', 'critical'), ('2026/11/02', 'high'),
                                             ('2026/11/05', 'solved')]),
            row(2, D(2026, 11, 20), actions=[('2026/11/20', 'medium'), ('2026/11/22', 'medium')]),
            row(3, D(2026, 11, 25), lab='Lab B', area='Vacuum', actions=[('2026/11/25', 'high')]),
            row(4, D(2026, 11, 26), staff=True, actions=[('2026/11/26', 'low'), ('2026/11/30', 'solved')]),
            row(5, D(2025, 1, 1), actions=[('2025/01/01', 'high')]),  # old, still open
        ]
        ins = compute(issues, D(2026, 11, 1), D(2026, 11, 30), D(2026, 12, 1),
                      booked_hours={1: 400}, logbooks=[(1, 'Krios01')])
        t = ins['totals']
        self.assertEqual((t['issues'], t['users'], t['staff']), (4, 3, 1))
        self.assertEqual(t['open'], 3)  # 2, 3 and the old one
        self.assertEqual(t['open_note'], '2 high · 1 medium')
        self.assertEqual((t['response']['n'], t['response']['median']), (2, 1.0))  # 0 and 2 days
        self.assertEqual((t['solve']['n'], t['solve']['median']), (2, 3.5))  # 3 and 4 days
        self.assertEqual(t['per_100'], 1.0)
        self.assertEqual(t['recurring'], 1)  # Stage on Nov 2 and Nov 20
        self.assertEqual([a['label'] for a in ins['by_area']], ['Stage', 'Vacuum'])
        self.assertEqual([(l['label'], l['value']) for l in ins['by_lab']], [('Lab A', 2), ('Lab B', 1)])
        self.assertEqual(ins['trend']['unit'], 'week')
        self.assertEqual(sum(b['total'] for b in ins['trend']['bars']), 4)
        self.assertEqual([a['value'] for a in ins['by_age']], [0, 1, 1, 1])  # 3: 6 days, 2: 11 days
        self.assertEqual(ins['oldest_open'][0]['id'], 5)
        self.assertEqual(ins['per_logbook'], [])  # only with several logbooks
        # Long periods are shown per month
        ins = compute(issues, D(2025, 1, 1), D(2026, 11, 30), D(2026, 12, 1))
        self.assertEqual(ins['trend']['unit'], 'month')

    def test_insights_view(self):
        """ The entries page shows the insights with view=insights, by
        default for the last 90 days, and the Logbooks page links both. """
        self.report(title='Insights issue')
        krios, vitro = self.logbooks[self.krios.id], self.logbooks[self.vitrobot.id]
        html = self.content(self.manager, content_id='logbook_content', logbook=str(krios), view='insights')
        self.assertNotIn('Traceback', html)
        for text in ['Issues per week, by urgency', 'Open issues by age', 'Recurring problems',
                     'Insights issue', 'var lbView = "insights"']:
            self.assertIn(text, html)
        self.assertNotIn('Export CSV', html)
        self.assertNotIn('lbi-chip', html)
        self.assertNotIn('id="entries-table"', html)
        self.assertNotIn('By logbook', html)
        html = self.content(self.manager, content_id='logbooks_entries_content',
                            logbook=f'{krios},{vitro}', view='insights', start='2001/01/01', end='2001/12/31')
        self.assertIn('By logbook', html)
        self.assertIn('2001/01/01', html)
        self.assertNotIn('Insights issue', html.split('Oldest open issues')[0])
        html = self.content(self.manager, content_id='logbooks_entries_content', logbook=str(krios))
        self.assertIn('id="entries-table"', html)
        self.assertIn("setLogbookView('insights')", html)
        self.assertIn("setLogbookView('entries')", html)
        html = self.content(self.manager, content_id='logbooks')
        self.assertRegex(html, r'logbook=[\d%C,]+&amp;view=insights"\s+title="Insights of')
        html = self.content(self.reporter, content_id='logbooks_entries_content', view='insights')
        self.assertIn('not authorized', html)


if __name__ == '__main__':
    unittest.main()
