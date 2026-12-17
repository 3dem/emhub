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

    def set_samples_config(self, samples=None, **others):
        """ Set (or remove with None) 'samples' and other sections of
        config:projects. """
        form = self.app.dm.get_form_by(name='config:projects')
        form_id, definition = form.id, dict(form.definition)
        # The 'sample' entry type, for the project page
        definition['entries'] = dict(definition.get('entries', {}), sample={
            'label': 'Sample Description', 'group': 1,
            'iconClass': 'fas fa-vial fa-inverse', 'imageClass': 'img--picture'})
        for key, value in dict(others, samples=samples).items():
            definition.pop(key, None)
            if value is not None:
                definition[key] = value
        resp = self.client_for(self.manager).post('/api/update_form', json={
            'attrs': {'id': form_id, 'definition': definition}})
        self.assertIn('form', as_json(resp), resp.get_data(as_text=True)[:500])

    ST_JUDE_SAMPLES = {'required': True,
                       'status_colors': {'In preparation': 'warning',
                                         'Approved': 'success'}}

    # ------------------------- Project ---------------------------------------
    def test_samples_config(self):
        """ Samples are only shown with 'samples' in config:projects; its
        'required' makes a project without samples a warning and its
        'status_colors' color the sample pills. """
        resp = self.client_for(self.manager).post('/api/create_project', json={'attrs': {
            'status': 'inactive', 'title': 'No samples project', 'description': '',
            'user_id': self.owner.id, 'user_can_edit': True}})
        empty_id = str(as_json(resp)['project']['id'])
        pid = str(self.project_id)

        def pages(project_id):
            get = lambda **params: self.content(self.manager, **params)
            return {'form': get(content_id='project_form', project_id=project_id),
                    'details': get(content_id='project_details', project_id=project_id),
                    'list': get(content_id='projects_list_table'),  # active projects
                    'booking': get(content_id='booking_form',
                                   start='2027-03-01T09:00:00', end='2027-03-01T17:00:00',
                                   resource_id=str(self.krios_id))}

        # Without 'samples': nothing about samples in the pages
        self.addCleanup(self.set_samples_config, None)
        self.set_samples_config(None)
        for project_id in (pid, empty_id):
            html = pages(project_id)
            self.assertNotIn('<dt>Samples</dt>', html['form'])
            self.assertNotIn('Sample:</div>', html['details'])
            self.assertNotIn('Samples</th>', html['list'])
            self.assertNotIn('Apoferritin', html['list'])
            self.assertNotIn('id="bk-project-samples"', html['booking'])
        # The status badge has a color only for 'active' and the configured ones
        self.assertNotIn('#fff4d6', pages(empty_id)['form'])

        # With an empty 'samples': shown, gray pills and no warnings
        self.set_samples_config({})
        html = pages(pid)
        self.assertRegex(html['form'], r'<dt>Samples</dt>\s*<dd>1</dd>')
        self.assertRegex(html['details'], r'badge badge-secondary ml-1"[^>]*>In preparation<')
        self.assertIn('Samples</th>', html['list'])
        self.assertRegex(html['list'], r'badge badge-secondary mr-1[^>]*>Apoferritin<')
        self.assertIn('id="bk-project-samples" data-required="0"', html['booking'])
        html = pages(empty_id)
        self.assertRegex(html['form'], r'<dt>Samples</dt>\s*<dd>0</dd>')
        self.assertRegex(html['details'], r'class=""[^>]*>None<')
        self.assertNotIn('text-danger font-weight-bold', html['details'])

        # Required, with colors (and a color for a project status)
        self.set_samples_config(self.ST_JUDE_SAMPLES,
                                status_colors={'inactive': 'warning'})
        html = pages(pid)
        self.assertRegex(html['details'], r'badge badge-warning ml-1"[^>]*>In preparation<')
        self.assertRegex(html['list'], r'badge badge-warning mr-1[^>]*>Apoferritin<')
        self.assertIn('id="bk-project-samples" data-required="1"', html['booking'])
        html = pages(empty_id)
        self.assertRegex(html['form'], r'<dd><span class="text-danger font-weight-bold">None yet</span></dd>')
        self.assertRegex(html['details'], r'class="text-danger font-weight-bold"[^>]*>None<')
        self.assertIn('#fff4d6', html['form'])

    def test_project_page_unknown_entry_type(self):
        """ The project page shows the entries of a type that is not in
        config:projects 'entries' (here the sample), with a generic label. """
        form = self.app.dm.get_form_by(name='config:projects')
        definition = dict(form.definition)
        definition['entries'] = {k: v for k, v in definition['entries'].items()
                                 if k != 'sample'}
        resp = self.client_for(self.manager).post('/api/update_form', json={
            'attrs': {'id': form.id, 'definition': definition}})
        self.assertIn('form', as_json(resp))
        html = self.content(self.manager, content_id='project_details',
                            project_id=str(self.project_id))
        self.assertRegex(html, r'<h3>Sample \(id=\d+\)')
        self.assertNotIn('Something went wrong', html)

    def test_project_manager(self):
        self.addCleanup(self.set_samples_config, None)
        self.set_samples_config(self.ST_JUDE_SAMPLES)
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
