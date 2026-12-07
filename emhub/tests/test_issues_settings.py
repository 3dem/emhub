# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
"""
Tests of the Instrument Help settings page (dc_issues_settings.py): the
problem areas of 'config:issues' edited by managers.

Run with:  python -m unittest emhub.tests.test_issues_settings
"""

import copy
import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from emhub.data import DataManager
from emhub.data.imports.test import TestData
from emhub.data.content.dc_issues_settings import merge_issues_config, make_id

from emhub.tests.test_issue_report import TEST_JSON, as_json, load_script, FakeMail


class TestIssuesSettings(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.instance = tempfile.mkdtemp(prefix='emhub-issues-settings-')
        dm = DataManager(cls.instance, cleanDb=True)
        TestData(dm, TEST_JSON, fix_dates=True)
        dm.close()
        cls._old_instance = os.environ.get('EMHUB_INSTANCE')
        os.environ['EMHUB_INSTANCE'] = cls.instance

        from emhub import create_app
        cls.app = create_app({'TESTING': True, 'SECRET_KEY': 'test'})
        cls.app.mm = FakeMail()
        dm = cls.app.dm

        def _ns(obj, *attrs):
            return SimpleNamespace(**{a: getattr(obj, a) for a in attrs})

        users = dm.get_users()
        cls.user = _ns(next(u for u in users if u.roles == ['user'] and u.is_active), 'id')
        cls.manager = _ns(next(u for u in users if u.is_manager and not u.is_admin), 'id')
        cls.krios = _ns(dm.get_resource_by(name='Krios01'), 'id', 'name')

        script = load_script()
        resources = [{'name': r.name, 'tags': r.tags} for r in dm.get_resources()]
        config = script.build_issues_config(None, resources)
        config['notify'] = {'email': ['staff@example.org'], 'resources': {'Krios01': ['k@example.org']},
                            'reporter_updates': True}
        config['tags'] = ['k3', 'LN2']  # A key the page does not edit
        cls.config = config
        client = cls.client_for(cls.manager)
        for name, definition in [('config:issues', config),
                                 ('entry_form:issue_report', script.ISSUE_REPORT_FORM)]:
            resp = as_json(client.post('/api/create_form', json={'attrs': {
                'name': name, 'definition': definition}}))
            assert 'form' in resp, resp
            if name == 'config:issues':
                cls.form_id = resp['form']['id']
        resp = client.post('/api/create_project', json={'attrs': {
            'status': 'special:logbook', 'title': 'Krios01', 'description': '',
            'extra': {'entries_menu': [], 'resource_id': cls.krios.id}}})
        cls.logbook_id = as_json(resp)['project']['id']

        # Two issues in 'stage' (one with 'drift'), used by the delete warning
        for symptoms in ['drift', '']:
            attrs = {'type': 'issue_report', 'project_id': cls.logbook_id, 'title': '',
                     'description': '', 'extra': {'data': {
                         'severity': 'degraded', 'problem_area': 'stage', 'symptoms': symptoms}}}
            r = as_json(cls.client_for(cls.user).post('/api/create_entry',
                        data={'attrs': json.dumps(attrs)}, content_type='multipart/form-data'))
            assert 'entry' in r, r

    @classmethod
    def tearDownClass(cls):
        if cls._old_instance is None:
            os.environ.pop('EMHUB_INSTANCE', None)
        else:
            os.environ['EMHUB_INSTANCE'] = cls._old_instance
        shutil.rmtree(cls.instance, ignore_errors=True)

    def tearDown(self):
        # Restore the initial config:issues
        self.client_for(self.manager).post('/api/update_form', json={'attrs': {
            'id': self.form_id, 'definition': self.config}})

    # ------------------------- helpers ---------------------------------------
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

    def check(self, settings, user=None):
        """ issues_settings_check as the page calls it (JSON result). """
        html = self.content(user or self.manager, content_id='issues_settings_check',
                            settings=json.dumps(settings))
        return json.loads(html)

    def page_settings(self):
        """ The settings the page edits, as it gets them. """
        return {'problem_areas': copy.deepcopy(self.config['problem_areas']),
                'staff_phone': self.config['staff_phone'],
                'notify_email': list(self.config['notify']['email'])}

    def save(self, result, user=None):
        """ Save as the page does: update_form with the checked definition. """
        return as_json(self.client_for(user or self.manager).post('/api/update_form', json={'attrs': {
            'id': result['form_id'], 'definition': result['definition']}}))

    def saved_config(self):
        with self.app.app_context():
            dm = self.app.dm
            form = dm.get_form_by(name='config:issues')
            dm._db_session.refresh(form)
            return form.definition

    # ------------------------- tests -----------------------------------------
    def test_managers_only(self):
        html = self.content(self.manager, content_id='issues_settings')
        self.assertIn('Instrument Help settings', html)
        self.assertIn('Autoloader, cassette or grid transfer', html)
        self.assertIn('"stage": {"count": 2', html.replace("'", '"'))

        for content_id in ['issues_settings', 'issues_settings_check']:
            with self.subTest(content_id=content_id):
                html = self.content(self.user, content_id=content_id, settings='{}')
                self.assertIn('Only managers', html)
                self.assertNotIn('problem_areas', html)
        # Nor can they save the form directly
        r = self.save({'form_id': self.form_id, 'definition': {}}, user=self.user)
        self.assertNotIn('form', r)
        self.assertEqual(len(self.saved_config()['problem_areas']), 40)

    def test_save_keeps_other_keys(self):
        s = self.page_settings()
        s['staff_phone'] = ' 555-0100 '
        s['notify_email'] = ['a@example.org', 'b@example.org', 'a@example.org']
        s['problem_areas'][0]['label'] = 'Autoloader (renamed)'
        result = self.check(s)
        self.assertEqual(result['errors'], [])
        self.assertIn('form', self.save(result))

        saved = self.saved_config()
        self.assertEqual(saved['staff_phone'], '555-0100')
        self.assertEqual(saved['notify']['email'], ['a@example.org', 'b@example.org'])
        self.assertEqual(saved['problem_areas'][0]['label'], 'Autoloader (renamed)')
        # Keys the page does not edit are kept
        for key in ['severities', 'instrument_types', 'instrument_groups', 'resource_types',
                    'exclude_resources', 'facility_name', 'tags', '_note']:
            self.assertEqual(saved[key], self.config[key], key)
        self.assertEqual(saved['notify']['resources'], {'Krios01': ['k@example.org']})
        self.assertTrue(saved['notify']['reporter_updates'])
        # Area keys the page does not show are kept too
        area = dict(self.config['problem_areas'][0], label='Autoloader (renamed)')
        self.assertEqual(saved['problem_areas'][0], area)

    def test_ids_stable(self):
        s = self.page_settings()
        areas = s['problem_areas']
        stage = next(a for a in areas if a['id'] == 'stage')
        # Rename, reorder, add an area and a symptom
        stage['label'] = 'Stage and drift'
        stage['symptoms'][0]['label'] = 'Drift is too high'
        stage['symptoms'].reverse()
        stage['symptoms'].append({'label': 'Drift is too high', 'steps': ['Wait 5 min', '']})
        areas.remove(stage)
        areas.insert(0, stage)
        areas.append({'label': 'Stage', 'symptoms': [{'label': 'New one'}],
                      'only_types': list(self.config['instrument_types'])})
        result = self.check(s)
        self.assertEqual(result['errors'], [])
        self.save(result)

        saved = self.saved_config()['problem_areas']
        old_stage = next(a for a in self.config['problem_areas'] if a['id'] == 'stage')
        self.assertEqual(saved[0]['id'], 'stage')
        self.assertEqual(saved[0]['label'], 'Stage and drift')
        old_ids = [x['id'] for x in old_stage['symptoms']]
        self.assertEqual([x['id'] for x in saved[0]['symptoms'][:-1]], old_ids[::-1])
        drift = next(x for x in saved[0]['symptoms'] if x['id'] == old_ids[0])
        self.assertEqual(drift['label'], 'Drift is too high')
        # New ones get a new id from the label, not taken by existing ones
        new_sym = saved[0]['symptoms'][-1]
        self.assertNotIn(new_sym['id'], old_ids)
        self.assertEqual(new_sym['steps'], ['Wait 5 min'])
        new_area = saved[-1]
        self.assertEqual(new_area['id'], 'stage_2')
        self.assertNotIn('only_types', new_area)  # All types: no limit
        self.assertEqual(new_area['symptoms'][0]['id'], 'new_one')
        self.assertEqual(len({a['id'] for a in saved}), 41)

        # Saving again keeps all the ids
        s2 = {'problem_areas': saved}
        result = self.check(s2)
        self.assertEqual(result['definition']['problem_areas'], saved)

    def test_delete_warning(self):
        s = self.page_settings()
        stage = next(a for a in s['problem_areas'] if a['id'] == 'stage')
        # Deleting a symptom used by one issue
        stage['symptoms'] = [x for x in stage['symptoms'] if x['id'] != 'drift']
        result = self.check(s)
        self.assertEqual([(r['kind'], r['id'], r['count']) for r in result['removed']],
                         [('symptom', 'drift', 1)])
        # Deleting the area used by two issues
        s['problem_areas'].remove(stage)
        result = self.check(s)
        self.assertEqual([(r['kind'], r['id'], r['count']) for r in result['removed']],
                         [('area', 'stage', 2)])
        # Deleting areas nobody used: no warning
        s = self.page_settings()
        s['problem_areas'] = [a for a in s['problem_areas'] if a['id'] != 'loader']
        self.assertEqual(self.check(s)['removed'], [])
        # The check saves nothing
        self.assertEqual(len(self.saved_config()['problem_areas']), 40)

    def test_invalid_settings(self):
        s = self.page_settings()
        s['problem_areas'][0]['label'] = ' '
        s['problem_areas'][1]['min_severity'] = 'panic'
        s['problem_areas'][2]['only_types'] = ['tem', 'spaceship']
        s['problem_areas'][3]['symptoms'].append({'label': ''})
        s['problem_areas'][4]['id'] = s['problem_areas'][5]['id']
        s['notify_email'] = ['not-an-email']
        errors = self.check(s)['errors']
        for text in ['name can not be empty', "unknown urgency 'panic'", 'spaceship',
                     'text can not be empty', 'duplicated id', 'not-an-email']:
            self.assertTrue(any(text in e for e in errors), (text, errors))

    def test_merge_helpers(self):
        self.assertEqual(make_id('Grid / Cassette!', {'grid_cassette'}), 'grid_cassette_2')
        # A new area never takes the id of a deleted area used by issues
        current = {'problem_areas': []}
        config, errors = merge_issues_config(current, {'problem_areas': [{'label': 'Stage'}]},
                                             usage={'stage': {'count': 1, 'symptoms': {}}})
        self.assertEqual(errors, [])
        self.assertEqual(config['problem_areas'][0]['id'], 'stage_2')
        # Only the keys given are changed
        config, _ = merge_issues_config({'staff_phone': '1', 'x': 2}, {})
        self.assertEqual(config, {'staff_phone': '1', 'x': 2})


if __name__ == '__main__':
    unittest.main()
