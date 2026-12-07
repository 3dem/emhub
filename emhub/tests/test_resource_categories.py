# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
"""
Tests of the resource categories (config:resources 'categories'), the
Resources page and their use in the Logbooks and Instrument Help pages.

Run with:  python -m unittest emhub.tests.test_resource_categories
"""

import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from emhub.data import DataManager
from emhub.data.imports.test import TestData
from emhub.data.resource_categories import (clean_categories, group_by_category,
                                            legacy_categories, OTHER)

from emhub.tests.test_issue_report import TEST_JSON, as_json, load_script, FakeMail


class TestCategoryFunctions(unittest.TestCase):

    def test_clean(self):
        cats = clean_categories([
            {'label': ' Electron microscopes ', 'resources': [1, 2, 99]},
            {'id': 'prep', 'label': 'Prep', 'resources': ['2', 5]},
            {'id': 'other', 'label': 'Misc', 'resources': []},
            {'label': 'Prep 2', 'id': 'prep'}], resource_ids=[1, 2, 5])
        self.assertEqual([c['id'] for c in cats], ['electron-microscopes', 'prep', 'other-2', 'prep-2'])
        self.assertEqual(cats[0]['label'], 'Electron microscopes')
        # Unknown ids dropped, a resource in one category only (the first)
        self.assertEqual([c['resources'] for c in cats], [[1, 2], [5], [], []])
        for bad in ([{'label': ''}], [{'label': 'A'}, {'label': 'a'}], [{'label': 'Other'}], {}):
            with self.assertRaises(Exception):
                clean_categories(bad)

    def test_group(self):
        cats = [{'id': 'em', 'label': 'EM', 'resources': [1, 3]},
                {'id': 'fib', 'label': 'FIB', 'resources': [9]},
                {'id': 'prep', 'label': 'Prep', 'resources': [2]}]
        items = [{'id': i, 'name': n} for i, n in [(1, 'K1'), (2, 'V1'), (3, 'K2'), (4, 'X')]]
        groups = group_by_category(cats, items)
        self.assertEqual([(g['label'], [i['name'] for i in g['items']]) for g in groups],
                         [('EM', ['K1', 'K2']), ('Prep', ['V1']), (OTHER['label'], ['X'])])
        self.assertEqual([g['label'] for g in group_by_category([], items)], ['Other'])

    def test_legacy(self):
        config = {'resource_types': {'K1': 'tem', 'V1': 'plunge', 'D': 'other'},
                  'instrument_groups': [
                      {'id': 'em', 'label': 'EM', 'icon': 'fa-x', 'types': ['tem']},
                      {'id': 'prep', 'label': 'Prep', 'types': ['plunge']},
                      {'id': 'other', 'label': 'Other instruments', 'types': ['other']}]}
        res = [{'id': 1, 'name': 'K1', 'is_microscope': True},
               {'id': 2, 'name': 'V1', 'is_microscope': False},
               {'id': 3, 'name': 'K2', 'is_microscope': True},
               {'id': 4, 'name': 'D', 'is_microscope': False}]
        self.assertEqual(legacy_categories(config, res), [
            {'id': 'em', 'label': 'EM', 'icon': 'fa-x', 'resources': [1, 3]},
            {'id': 'prep', 'label': 'Prep', 'icon': '', 'resources': [2]}])


class TestResourceCategories(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.instance = tempfile.mkdtemp(prefix='emhub-categories-')
        dm = DataManager(cls.instance, cleanDb=True)
        TestData(dm, TEST_JSON, fix_dates=True)
        dm.close()
        cls._old_instance = os.environ.get('EMHUB_INSTANCE')
        os.environ['EMHUB_INSTANCE'] = cls.instance

        from emhub import create_app
        cls.app = create_app({'TESTING': True, 'SECRET_KEY': 'test'})
        cls.app.mm = FakeMail()
        dm = cls.app.dm
        users = dm.get_users()
        cls.user = SimpleNamespace(id=next(u.id for u in users if u.roles == ['user'] and u.is_active))
        cls.manager = SimpleNamespace(id=next(u.id for u in users if u.is_manager and not u.is_admin))
        cls.rids = {r.name: r.id for r in dm.get_resources()}

        # config:issues as the release script makes it, and a Krios01 logbook
        script = load_script()
        config = script.build_issues_config(None, [{'name': r.name, 'tags': r.tags}
                                                   for r in dm.get_resources()])
        cls.issues_config = config
        client = cls.client_for(cls.manager)
        for name, definition in [('config:issues', config),
                                 ('entry_form:issue_report', script.ISSUE_REPORT_FORM)]:
            assert 'form' in as_json(client.post('/api/create_form', json={'attrs': {
                'name': name, 'definition': definition}}))
        if dm.get_form_by_name('config:resources') is None:
            assert 'form' in as_json(client.post('/api/create_form', json={'attrs': {
                'name': 'config:resources', 'definition': {'currency': '$'}}}))
        resp = client.post('/api/create_project', json={'attrs': {
            'status': 'special:logbook', 'title': 'Krios01', 'description': '',
            'extra': {'entries_menu': [], 'resource_id': cls.rids['Krios01']}}})
        assert 'project' in as_json(resp)

    @classmethod
    def tearDownClass(cls):
        if cls._old_instance is None:
            os.environ.pop('EMHUB_INSTANCE', None)
        else:
            os.environ['EMHUB_INSTANCE'] = cls._old_instance
        shutil.rmtree(cls.instance, ignore_errors=True)

    def tearDown(self):
        # Back to no saved categories (derived from config:issues)
        dm = self.app.dm
        form = dm.get_form_by_name('config:resources')
        definition = dict(form.definition)
        definition.pop('categories', None)
        self.client_for(self.manager).post('/api/update_form', json={'attrs': {
            'id': form.id, 'definition': definition}})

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

    def save(self, user, categories):
        return as_json(self.client_for(user).post('/api/update_resource_categories',
                                                  json={'attrs': {'categories': categories}}))

    def test_save(self):
        r = self.rids
        cats = [{'label': 'Big scopes', 'icon': 'fa-search', 'resources': [r['Krios02'], r['Krios01'], 12345]},
                {'label': 'Freezers', 'resources': [r['Vitrobot01'], r['Krios01']]}]
        resp = self.save(self.user, cats)
        self.assertIn('Only managers', resp['error'])
        self.assertNotIn('categories', self.app.dm.get_config('resources', cache=False))

        resp = self.save(self.manager, cats)
        self.assertNotIn('error', resp)
        config = self.app.dm.get_config('resources', cache=False)
        self.assertEqual(config['categories'], [
            {'id': 'big-scopes', 'label': 'Big scopes', 'icon': 'fa-search',
             'resources': [r['Krios02'], r['Krios01']]},
            {'id': 'freezers', 'label': 'Freezers', 'icon': '', 'resources': [r['Vitrobot01']]}])
        self.assertIn('currency', config)  # other keys are kept
        self.assertIn('Duplicated', self.save(self.manager, [{'label': 'A'}, {'label': 'A'}])['error'])

    def test_pages(self):
        # Before saving: the groups of config:issues
        html = self.content(self.manager, content_id='resources_list')
        self.assertNotIn('Traceback', html)
        tem_group = next(g['label'] for g in self.issues_config['instrument_groups']
                         if 'tem' in (g.get('types') or []))
        for text in (tem_group, 'id="rs-cards"', 'id="rs-list"', 'id="categories-modal"',
                     'showResource(null)', 'deleteResource('):
            self.assertIn(text, html)
        html = self.content(self.user, content_id='resources_list')
        self.assertNotIn('Traceback', html)
        for text in ('id="categories-modal"', 'showResource(null)', 'deleteResource('):
            self.assertNotIn(text, html)
        self.assertIn('Booking calendar', html)

        # Saved categories are used in Resources, Logbooks and Instrument Help
        r = self.rids
        self.save(self.manager, [{'label': 'Freezers', 'resources': [r['Vitrobot01']]},
                                 {'label': 'Big scopes', 'resources': [r['Krios01']]}])
        html = self.content(self.manager, content_id='resources_list')
        self.assertLess(html.index('Freezers'), html.index('Big scopes'))
        self.assertLess(html.index('Big scopes'), html.index('>Other <'))
        html = self.content(self.manager, content_id='logbooks')
        self.assertNotIn('Traceback', html)
        self.assertIn('Big scopes', html)
        self.assertNotIn(tem_group, html)
        html = self.content(self.user, content_id='issue_report_dialog')
        self.assertNotIn('Traceback', html)
        self.assertRegex(html, r'"label": "Big scopes", "resources": \[%d\]' % r['Krios01'])


if __name__ == '__main__':
    unittest.main()
