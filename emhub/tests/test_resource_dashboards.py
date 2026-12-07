# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
"""
Tests of the instrument dashboards (config:resources 'dashboards') and the
Dashboards dialog of the Resources page.

Run with:  python -m unittest emhub.tests.test_resource_dashboards
"""

import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from emhub.data import DataManager
from emhub.data.imports.test import TestData
import datetime as dt
import re

from emhub.data.resource_dashboards import (clean_dashboards, resource_ids, visible_dashboards,
                                            dashboard_resources, dashboard_tabs, week_info,
                                            day_status)

from emhub.tests.test_issue_report import TEST_JSON, as_json, FakeMail


class TestDashboardFunctions(unittest.TestCase):

    def test_resource_ids(self):
        res = [{'id': 1, 'name': 'K1'}, {'id': 2, 'name': 'LSM 900 '}, {'id': 3, 'name': 'V1'}]
        self.assertEqual(resource_ids(['V1', 1, 'LSM 900', '3', 'K1', 'X', 99], res), [3, 1, 2])
        self.assertEqual(resource_ids(None, res), [])

    def test_clean(self):
        dbs = clean_dashboards([
            {'id': 'tem', 'name': ' TEM ', 'roles': ['pi', ' '], 'instruments': [2, 1, 99],
             'status': [1, 7], 'extra': 'kept'},
            {'name': 'Prep stuff', 'instruments': ['1', 3]},
            {'id': 'tem', 'name': 'TEM 2'}], valid_ids=[1, 2, 3])
        self.assertEqual([d['id'] for d in dbs], ['tem', 'prep-stuff', 'tem-2'])
        self.assertEqual(dbs[0], {'id': 'tem', 'name': 'TEM', 'roles': ['pi'],
                                  'instruments': [2, 1], 'status': [1], 'extra': 'kept'})
        # An instrument in one dashboard only (the first)
        self.assertEqual([d['instruments'] for d in dbs], [[2, 1], [3], []])
        for bad in ([{'name': ''}], [{'name': 'A'}, {'name': 'a'}], {}):
            with self.assertRaises(Exception):
                clean_dashboards(bad)


    def test_visible_and_tabs(self):
        dbs = [{'id': 'a', 'name': 'A', 'roles': [], 'instruments': [2, 1]},
               {'id': 'b', 'name': 'B', 'roles': ['pi'], 'instruments': [3]}]
        user = SimpleNamespace(is_manager=False, has_any_role=lambda roles: not roles or 'user' in roles)
        self.assertEqual([d['id'] for d in visible_dashboards(dbs, user)], ['a'])
        user.is_manager = True
        self.assertEqual([d['id'] for d in visible_dashboards(dbs, user)], ['a', 'b'])
        res = [{'id': 1, 'image': 'i1'}, {'id': 2, 'image': None}, {'id': 3, 'image': 'i3'}]
        self.assertEqual([r['id'] for r in dashboard_resources(dbs[0], res)], [2, 1])
        self.assertEqual(dashboard_tabs(dbs, res), [
            {'id': 'a', 'name': 'A', 'count': 2, 'images': ['i1']},
            {'id': 'b', 'name': 'B', 'count': 1, 'images': ['i3']}])

    def test_week_info(self):
        info = week_info(dt.date(2026, 12, 14), dt.date(2026, 12, 7))
        self.assertEqual(info, {'number': 51, 'offset': 1, 'dates': 'Dec 14 – 20, 2026',
                                'date_str': '2026-12-14', 'prev_str': '2026-12-07',
                                'next_str': '2026-12-21'})
        info = week_info(dt.date(2026, 11, 30), dt.date(2026, 12, 7), sunday_first=True)
        self.assertEqual((info['offset'], info['dates']), (-1, 'Nov 29 – Dec 5, 2026'))


    def test_day_status(self):
        now = dt.datetime(2026, 12, 7, 12, tzinfo=dt.timezone.utc)
        dm = SimpleNamespace(now=lambda: now, dt_as_local=lambda d: d)
        owner = SimpleNamespace(name='Jane Smith')

        def booking(bid, btype, h1, h2):
            return SimpleNamespace(id=bid, type=btype, owner=owner,
                                   start=now.replace(hour=h1), end=now.replace(hour=h2))

        self.assertEqual(day_status(dm, []), {'tier': 'ok', 'label': 'Free today', 'booking_id': None})
        self.assertEqual(day_status(dm, [booking(1, 'request', 9, 17)])['booking_id'], None)
        st = day_status(dm, [booking(1, 'slot', 9, 17), booking(2, 'booking', 10, 14)])
        self.assertEqual((st['tier'], st['booking_id']), ('ok', 2))
        self.assertTrue(st['label'].startswith('In use · '))
        st = day_status(dm, [booking(2, 'booking', 10, 14), booking(3, 'downtime', 8, 17)])
        self.assertEqual(st, {'tier': 'down', 'label': 'Downtime · until 5 PM', 'booking_id': 3})
        st = day_status(dm, [booking(4, 'maintenance', 15, 18)])
        self.assertEqual((st['tier'], st['booking_id']), ('repair', 4))
        self.assertEqual(day_status(dm, [booking(5, 'slot', 13, 18)])['label'], 'Open slot')


class TestResourceDashboards(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.instance = tempfile.mkdtemp(prefix='emhub-dashboards-')
        dm = DataManager(cls.instance, cleanDb=True)
        TestData(dm, TEST_JSON, fix_dates=True)
        dm.close()
        cls._old_instance = os.environ.get('EMHUB_INSTANCE')
        os.environ['EMHUB_INSTANCE'] = cls.instance

        from emhub import create_app
        cls.app = create_app({'TESTING': True, 'SECRET_KEY': 'test'})
        cls.app.mm = FakeMail()
        users = cls.app.dm.get_users()
        cls.user = SimpleNamespace(id=next(u.id for u in users if u.roles == ['user'] and u.is_active))
        cls.manager = SimpleNamespace(id=next(u.id for u in users if u.is_manager and not u.is_admin))
        cls.rids = {r.name: r.id for r in cls.app.dm.get_resources()}

    @classmethod
    def tearDownClass(cls):
        if cls._old_instance is None:
            os.environ.pop('EMHUB_INSTANCE', None)
        else:
            os.environ['EMHUB_INSTANCE'] = cls._old_instance
        shutil.rmtree(cls.instance, ignore_errors=True)

    def setUp(self):
        # Dashboards with resource names, as older configs have them
        definition = {'currency': '$', 'dashboards': [
            {'id': 'tem', 'name': 'TEM', 'roles': [], 'instruments': ['Krios01', 'Arctica01'],
             'status': ['Arctica01'], 'note': 'not edited by the dialog'},
            {'id': 'prep', 'name': 'Prep', 'roles': ['manager'], 'instruments': ['Vitrobot01']}]}
        form = self.app.dm.get_form_by_name('config:resources')
        client = self.client_for(self.manager)
        if form is None:
            resp = client.post('/api/create_form', json={'attrs': {
                'name': 'config:resources', 'definition': definition}})
        else:
            resp = client.post('/api/update_form', json={'attrs': {
                'id': form.id, 'definition': definition}})
        assert 'form' in as_json(resp)

    @classmethod
    def client_for(cls, user):
        client = cls.app.test_client()
        with client.session_transaction() as sess:
            sess['_user_id'] = str(user.id)
            sess['_fresh'] = True
        return client

    def content(self, user, **params):
        r = self.client_for(user).post('/get_content', data=params)
        return r.get_data(as_text=True)

    def save(self, user, dashboards):
        return as_json(self.client_for(user).post('/api/update_resource_dashboards',
                                                  json={'attrs': {'dashboards': dashboards}}))

    def test_save(self):
        r = self.rids
        dbs = [{'id': 'tem', 'name': 'TEM', 'roles': [],
                'instruments': [r['Arctica01'], r['Krios01'], r['Vitrobot01']],
                'status': [r['Krios01'], r['Vitrobot01']]},
               {'id': 'prep', 'name': 'Prep', 'roles': ['manager'],
                'instruments': [r['Vitrobot01']], 'status': [r['Vitrobot01']]}]
        resp = self.save(self.user, dbs)
        self.assertIn('Only managers', resp['error'])

        resp = self.save(self.manager, dbs)
        self.assertNotIn('error', resp)
        config = self.app.dm.get_config('resources', cache=False)
        self.assertEqual(config['dashboards'], [
            {'id': 'tem', 'name': 'TEM', 'roles': [], 'note': 'not edited by the dialog',
             'instruments': [r['Arctica01'], r['Krios01'], r['Vitrobot01']],
             'status': [r['Krios01'], r['Vitrobot01']]},
            # Vitrobot01 is already in TEM
            {'id': 'prep', 'name': 'Prep', 'roles': ['manager'], 'instruments': [], 'status': []}])
        self.assertEqual(config['currency'], '$')  # other keys are kept
        self.assertIn('Duplicated', self.save(self.manager, [{'name': 'A'}, {'name': 'a'}])['error'])

    def test_page(self):
        r = self.rids
        html = self.content(self.manager, content_id='resources_list')
        self.assertNotIn('Traceback', html)
        self.assertIn('id="dashboards-modal"', html)
        self.assertIn('showDashboards()', html)
        # Names of the stored config come as ids, status in display order
        self.assertRegex(html, r'"instruments": \[%d, %d\]' % (r['Krios01'], r['Arctica01']))
        html = self.content(self.user, content_id='resources_list')
        self.assertNotIn('Traceback', html)
        self.assertNotIn('id="dashboards-modal"', html)
        self.assertNotIn('showDashboards()', html)

    def test_dashboard_page(self):
        r = self.rids
        # Tabs for the dashboards the user can see, instruments in their order
        html = self.content(self.user, content_id='dashboard')
        self.assertNotIn('Traceback', html)
        self.assertIn('dashboard_id=tem', html)
        self.assertNotIn('dashboard_id=prep', html)  # only for managers
        self.assertIn('This week', html)
        cards = r'id="instrument_card_(\d+)"'
        self.assertEqual(re.findall(cards, html), [str(r['Krios01']), str(r['Arctica01'])])
        # News and Status today, with the dashboard's 'status' instruments only
        self.assertIn('class="dn-top-row"', html)
        status = html[html.index('Status today'):html.index('dn-tabbar')]
        self.assertIn('>Arctica01<', status)
        self.assertNotIn('>Krios01<', status)

        html = self.content(self.manager, content_id='dashboard', dashboard_id='prep',
                            date='2026-12-16')
        self.assertIn('dashboard_id=tem', html)
        self.assertIn('Week 51', html)
        self.assertEqual(re.findall(cards, html), [str(r['Vitrobot01'])])
        html = self.content(self.user, content_id='dashboard', dashboard_id='prep')
        self.assertIn('You do not have access to this dashboard', html)

        # Without dashboards: all resources and no tabs
        form = self.app.dm.get_form_by_name('config:resources')
        self.client_for(self.manager).post('/api/update_form', json={'attrs': {
            'id': form.id, 'definition': {'currency': '$'}}})
        html = self.content(self.user, content_id='dashboard')
        self.assertNotIn('Traceback', html)
        self.assertNotIn('role="tab"', html)
        self.assertGreater(len(re.findall(cards, html)), 2)


if __name__ == '__main__':
    unittest.main()
