# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
"""
Tests of the Project, Entry and Resource dialogs (project_form.html,
entry_form.html, resource_form.html): what managers, project editors and
other users see in them.

Run with:  python -m unittest emhub.tests.test_dialog_forms
"""

import json
import os
import re
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from emhub.data import DataManager
from emhub.data.imports.test import TestData

HERE = os.path.dirname(os.path.abspath(__file__))
TEST_JSON = os.path.join(HERE, '..', 'data', 'imports', 'test_instance_data.json')

SAMPLE_FORM = {
    'title': 'Sample Description',
    'config': {'show_title': False, 'show_desc': False, 'show_date': False},
    'sections': [
        {'label': 'General', 'params': [
            {'id': 'name', 'label': 'Name'},
            {'id': 'status', 'label': 'Status',
             'enum': {'display': 'radio', 'choices': ['In preparation', 'Ready']}},
            {'id': 'status_note', 'label': '', 'type': 'label', 'layout': 'wide',
             'default': 'Ready samples can not be modified.'}]},
        {'label': 'Sample', 'params': [
            {'id': 'sample_description', 'label': 'Brief description', 'type': 'text'}]},
    ]
}


def as_json(resp):
    return json.loads(resp.get_data(as_text=True))


class TestDialogForms(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.instance = tempfile.mkdtemp(prefix='emhub-dialog-forms-')
        dm = DataManager(cls.instance, cleanDb=True)
        TestData(dm, TEST_JSON, fix_dates=True)
        dm.close()
        cls._old_instance = os.environ.get('EMHUB_INSTANCE')
        os.environ['EMHUB_INSTANCE'] = cls.instance

        from emhub import create_app
        cls.app = create_app({'TESTING': True, 'SECRET_KEY': 'test'})
        dm = cls.app.dm

        def _ns(obj, *attrs):
            return SimpleNamespace(**{a: getattr(obj, a) for a in attrs})

        users = dm.get_users()
        plain = [u for u in users if u.roles == ['user'] and u.is_active]
        owner = next(u for u in plain if u.get_pi() is not None)
        other = next(u for u in plain
                     if u.get_pi() is not None and u.get_pi() != owner.get_pi())
        cls.owner = _ns(owner, 'id', 'name')
        cls.other = _ns(other, 'id', 'name')
        cls.manager = _ns(next(u for u in users if u.is_manager and not u.is_admin),
                          'id', 'name')
        cls.krios_id = dm.get_resource_by(name='Krios01').id

        client = cls.client_for(cls.manager)
        resp = client.post('/api/create_form', json={'attrs': {
            'name': 'entry_form:sample', 'definition': SAMPLE_FORM}})
        assert 'form' in as_json(resp), resp.get_data(as_text=True)[:500]
        resp = client.post('/api/create_project', json={'attrs': {
            'status': 'active', 'title': 'Dialog test project', 'description': '',
            'user_id': cls.owner.id, 'user_can_edit': True}})
        cls.project_id = as_json(resp)['project']['id']
        resp = client.post('/api/create_entry', json={'attrs': {
            'type': 'sample', 'project_id': cls.project_id, 'title': '',
            'description': '', 'extra': {'data': {'name': 'Apoferritin',
                                                  'status': 'In preparation'}}}})
        cls.sample_id = as_json(resp)['entry']['id']

    @classmethod
    def tearDownClass(cls):
        if cls._old_instance is None:
            os.environ.pop('EMHUB_INSTANCE', None)
        else:
            os.environ['EMHUB_INSTANCE'] = cls._old_instance
        shutil.rmtree(cls.instance, ignore_errors=True)

    @classmethod
    def client_for(cls, user):
        client = cls.app.test_client()
        with client.session_transaction() as sess:
            sess['_user_id'] = str(user.id)
            sess['_fresh'] = True
        return client

    def content(self, user, **params):
        html = self.client_for(user).post('/get_content', data=params).get_data(as_text=True)
        self.assertNotIn('Traceback', html)
        return html

    # ------------------------- Project ---------------------------------------
    def test_project_manager(self):
        html = self.content(self.manager, content_id='project_form',
                            project_id=str(self.project_id))
        self.assertIn('pf-form', html)
        self.assertIn('id="project-user-select"', html)
        self.assertIn('id="user_can_edit-checkbox"', html)
        self.assertRegex(html, r'<select id="project-status"[^>]*>')
        self.assertRegex(html, r'<option value="inactive"')
        self.assertIn('id="project-btn-delete"', html)
        self.assertNotIn('id="project-user-id"', html)
        # Status panel: one sample, no bookings
        self.assertRegex(html, r'<dt>Samples</dt>\s*<dd>1</dd>')
        self.assertRegex(html, r'<dt>Bookings</dt><dd>0</dd>')

    def test_project_new(self):
        html = self.content(self.manager, content_id='project_form', project_id='')
        self.assertIn('New project', html)
        self.assertIn('>Create</button>', html)
        self.assertNotIn('id="project-btn-delete"', html)

    def test_project_owner(self):
        """ The owner edits the project, but not its owner or status. """
        html = self.content(self.owner, content_id='project_form',
                            project_id=str(self.project_id))
        self.assertNotIn('aria-label="Manager"', html)
        self.assertNotIn('id="project-user-select"', html)
        self.assertIn('id="project-user-id"', html)
        self.assertRegex(html, r'<input type="hidden" id="project-status" value="active">')
        self.assertIn('id="project-btn-ok"', html)
        self.assertNotRegex(html, r'id="project-title"[^>]*readonly|readonly[^>]*id="project-title"')

    def test_project_other_user(self):
        html = self.content(self.other, content_id='project_form',
                            project_id=str(self.project_id))
        self.assertIn('READ-ONLY', html)
        self.assertNotIn('id="project-btn-ok"', html)
        self.assertRegex(html, r'readonly[^>]*id="project-title"')

    # ------------------------- Entry -----------------------------------------
    def test_entry_sample(self):
        html = self.content(self.owner, content_id='entry_form',
                            entry_id=str(self.sample_id))
        self.assertIn('ef-form', html)
        self.assertIn('data-tab-fit="off"', html)
        self.assertIn('id="sections-tab-nav"', html)
        self.assertIn('dp-param dp-string', html)
        self.assertIn('dp-label dp-wide dp-nolabel', html)
        # Title/Description hidden by the form config, the date is kept hidden
        self.assertNotIn('id="entry-title"', html)
        self.assertRegex(html, r'class="ef-date" style="display: none;"')
        self.assertIn('In preparation</span>', html)
        self.assertIn('id="entry-btn-ok"', html)

    def test_entry_new(self):
        html = self.content(self.owner, content_id='entry_form', entry_id='',
                            entry_type='sample', entry_project_id=str(self.project_id))
        self.assertIn('(New)', html)
        self.assertIn('>Create</button>', html)

    def test_entry_read_only(self):
        """ Users who can not edit the project see read-only fields. """
        html = self.content(self.other, content_id='entry_form', entry_id='',
                            entry_type='note', entry_project_id=str(self.project_id))
        self.assertIn('Read-only', html)
        self.assertNotIn('id="entry-btn-ok"', html)
        self.assertRegex(html, r'readonly required="" placeholder="Enter a title" id="entry-title"')
        self.assertRegex(html, r'<textarea readonly class="form-control" id="entry-description"')

    # ------------------------- Resource --------------------------------------
    def test_resource_manager(self):
        html = self.content(self.manager, content_id='resource_form',
                            resource_id=str(self.krios_id))
        self.assertIn('rf-form', html)
        self.assertIn('id="image--thumb"', html)
        self.assertIn('id="image--browse"', html)
        self.assertIn('id="image--file"', html)
        self.assertIn('data-key="image"', html)
        for key in ['name', 'status', 'tags', 'color', 'latest_cancellation',
                    'daily_cost', 'min_booking', 'max_booking', 'requires_slot',
                    'requires_application']:
            self.assertIn(f'data-key="{key}"', html)
        self.assertIn('id="resource-btn-delete"', html)

    def test_resource_new(self):
        html = self.content(self.manager, content_id='resource_form', resource_id='')
        self.assertIn('New resource', html)
        self.assertNotIn('id="resource-btn-delete"', html)

    def test_resource_user(self):
        """ Non-managers only see the resource. """
        html = self.content(self.owner, content_id='resource_form',
                            resource_id=str(self.krios_id))
        self.assertIn('READ-ONLY', html)
        self.assertNotIn('id="image--browse"', html)
        self.assertNotIn('onclick="onResourceOkButtonClick()"', html)
        self.assertRegex(html, r'id="resource-name" data-key="name" value="Krios01"[^>]*readonly')


if __name__ == '__main__':
    unittest.main()
