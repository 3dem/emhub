# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
"""
Tests of who can create a session from a booking, who owns it and which
project/sample it can be linked to (DataManager.check_create_session,
Session.owner / owner_id / sample).

Run with:  python -m unittest emhub.tests.test_session_owner
"""

import datetime as dt
import shutil
import tempfile
import unittest

from emhub.data import DataManager


class TestSessionOwner(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.instance = tempfile.mkdtemp(prefix='emhub-session-owner-')
        dm = cls.dm = DataManager(cls.instance, cleanDb=True)
        dm.create_admin()
        cls.admin = dm._user
        dm.create_form(name='config:permissions', definition={
            'create_booking': {'microscope': ['manager']},
            'delete_booking': {'microscope': ['manager']}})
        dm.create_form(name='config:bookings', definition={})
        dm.create_form(name='config:resources', definition={})

        cls.krios = dm.create_resource(
            name='Krios01', tags='microscope krios', status='active',
            image='', color='', extra={'requires_slot': False,
                                       'requires_application': False,
                                       'min_booking': 0, 'max_booking': 0,
                                       'latest_cancellation': 0})

        def user(name, roles, pi=None, status='active'):
            return dm.create_user(username=name, email=f'{name}@x.org',
                                  password=name, name=name, roles=roles,
                                  pi_id=pi.id if pi else None, status=status)

        # Lab A: PI + two members; Lab B: PI + one member
        cls.pi_a = user('pi_a', ['user', 'pi'])
        cls.owner = user('owner', ['user'], cls.pi_a)     # booking owner
        cls.member = user('member', ['user'], cls.pi_a)   # same lab
        cls.pi_b = user('pi_b', ['user', 'pi'])
        cls.other = user('other', ['user'], cls.pi_b)     # another lab
        cls.manager = user('manager', ['user', 'manager'])
        cls.nolab1 = user('nolab1', ['user'])
        cls.nolab2 = user('nolab2', ['user'])
        cls.inactive = user('inactive', ['user'], cls.pi_b, status='inactive')

        def project(title, u):
            return dm.create_project(title=title, user_id=u.id,
                                     status='active')

        cls.proj_a = project('Lab A project', cls.pi_a)
        cls.proj_a2 = project('Lab A member project', cls.member)
        cls.proj_b = project('Lab B project', cls.pi_b)
        cls.proj_nolab2 = project('No lab project', cls.nolab2)

        def sample(p, name):
            return dm.create_entry(project_id=p.id, type='sample', title=name,
                                   extra={'data': {'name': name}})

        cls.sample_a = sample(cls.proj_a, 'Apoferritin')
        cls.sample_a2 = sample(cls.proj_a2, 'RNAP')
        cls.sample_b = sample(cls.proj_b, 'Ribosome')
        cls.note_a = dm.create_entry(project_id=cls.proj_a.id, type='note',
                                     title='A note', extra={'data': {}})

        day = dm.date(dt.date.today() + dt.timedelta(days=7), dt.time(9))
        cls.booking = dm.create_booking(
            title='test', type='booking', resource_id=cls.krios.id,
            start=day, end=day + dt.timedelta(hours=10),
            owner_id=cls.owner.id, creator_id=cls.owner.id,
            project_id=cls.proj_a.id)[0]

    @classmethod
    def tearDownClass(cls):
        cls.dm.close()
        shutil.rmtree(cls.instance, ignore_errors=True)

    def tearDown(self):
        self.dm._user = self.admin

    def check(self, user, **extra):
        self.dm._user = user
        attrs = {'booking_id': self.booking.id, 'extra': dict(extra)}
        owner = self.dm.check_create_session(attrs)
        return owner, attrs['extra']

    # ----------------------- Who can create, who owns it ---------------------
    def test_booking_owner_owns_session(self):
        owner, extra = self.check(self.owner, project_id=self.proj_a.id,
                                  sample_id=self.sample_a.id)
        self.assertEqual(owner, self.owner)
        self.assertEqual(extra['owner_id'], self.owner.id)
        self.assertEqual(extra['sample_id'], self.sample_a.id)

    def test_lab_member_owns_session(self):
        """ A lab member (not the booking owner) owns the session. """
        owner, extra = self.check(self.member, project_id=self.proj_a2.id,
                                  sample_id=self.sample_a2.id)
        self.assertEqual(owner, self.member)
        self.assertEqual(extra['owner_id'], self.member.id)

    def test_pi_owns_session(self):
        owner, _ = self.check(self.pi_a, project_id=self.proj_a.id)
        self.assertEqual(owner, self.pi_a)

    def test_core_project_and_sample_not_required(self):
        """ Base EMhub does not require a project or a sample (that is a
        St. Jude rule, in its app_setup.py), also for non-managers. """
        owner, extra = self.check(self.member)
        self.assertEqual(owner, self.member)
        self.assertEqual((extra['project_id'], extra['sample_id']), (0, 0))
        # A project without sample is fine too
        owner, extra = self.check(self.member, project_id=self.proj_a.id)
        self.assertEqual((extra['project_id'], extra['sample_id']),
                         (self.proj_a.id, 0))

    def test_non_manager_can_not_set_owner(self):
        """ owner_id sent by a non-manager is ignored. """
        owner, extra = self.check(self.member, owner_id=self.other.id)
        self.assertEqual(owner, self.member)
        self.assertEqual(extra['owner_id'], self.member.id)

    def test_other_lab_can_not_create(self):
        with self.assertRaisesRegex(Exception, 'can not create Sessions'):
            self.check(self.other, project_id=self.proj_b.id)

    def test_project_editor_can_create(self):
        """ Collaborators of the booking's project can create sessions. """
        self.dm._user = self.admin
        self.dm.update_project(id=self.proj_a.id,
                               extra={'user_can_edit': True,
                                      'collaborators_ids': [str(self.other.id)]})
        try:
            owner, _ = self.check(self.other, project_id=self.proj_a.id)
            self.assertEqual(owner, self.other)
        finally:
            self.dm._user = self.admin
            self.dm.update_project(id=self.proj_a.id,
                                   extra={'collaborators_ids': []})

    def test_invalid_booking(self):
        self.dm._user = self.member
        with self.assertRaisesRegex(Exception, 'Invalid booking'):
            self.dm.check_create_session({'booking_id': 999999})

    # ----------------------- Managers ----------------------------------------
    def test_manager_default_owner_is_booking_owner(self):
        owner, extra = self.check(self.manager)
        self.assertEqual(owner, self.owner)
        self.assertEqual(extra['project_id'], 0)
        self.assertEqual(extra['sample_id'], 0)

    def test_manager_sets_owner_from_another_lab(self):
        owner, extra = self.check(self.manager, owner_id=self.other.id,
                                  project_id=self.proj_b.id,
                                  sample_id=self.sample_b.id)
        self.assertEqual(owner, self.other)
        self.assertEqual(extra['owner_id'], self.other.id)

    def test_manager_project_must_be_of_owner_lab(self):
        with self.assertRaisesRegex(Exception, 'not a project of the lab'):
            self.check(self.manager, owner_id=self.other.id,
                       project_id=self.proj_a.id)

    def test_manager_owner_does_not_open_all_projects(self):
        """ A manager as session owner: still only the projects of their
        own lab (the owner's role does not matter). """
        with self.assertRaisesRegex(Exception, 'not a project of the lab'):
            self.check(self.manager, owner_id=self.manager.id,
                       project_id=self.proj_a.id)

    def test_manager_invalid_or_inactive_owner(self):
        for oid in [999999, self.inactive.id]:
            with self.assertRaisesRegex(Exception, 'Invalid session owner'):
                self.check(self.manager, owner_id=oid)

    # ----------------------- Project / sample ---------------------------------
    def test_project_of_other_lab(self):
        with self.assertRaisesRegex(Exception, "'Lab B project' is not a project"):
            self.check(self.member, project_id=self.proj_b.id)

    def test_users_without_pi_are_not_one_lab(self):
        """ Two users without a PI are not in the same lab. """
        self.dm._user = self.admin
        day = self.dm.date(dt.date.today() + dt.timedelta(days=9), dt.time(9))
        b = self.dm.create_booking(
            title='nolab', type='booking', resource_id=self.krios.id,
            start=day, end=day + dt.timedelta(hours=10),
            owner_id=self.nolab1.id, creator_id=self.nolab1.id)[0]
        try:
            self.dm._user = self.manager
            with self.assertRaisesRegex(Exception, 'not a project of the lab'):
                self.dm.check_create_session(
                    {'booking_id': b.id,
                     'extra': {'project_id': self.proj_nolab2.id}})
        finally:
            self.dm._user = self.admin
            self.dm.delete_booking(id=b.id)

    def test_sample_of_other_project(self):
        with self.assertRaisesRegex(Exception, 'does not belong'):
            self.check(self.member, project_id=self.proj_a.id,
                       sample_id=self.sample_a2.id)

    def test_sample_without_project(self):
        with self.assertRaisesRegex(Exception, 'does not belong'):
            self.check(self.member, sample_id=self.sample_a.id)

    def test_entry_not_a_sample(self):
        with self.assertRaisesRegex(Exception, 'Invalid sample'):
            self.check(self.member, project_id=self.proj_a.id,
                       sample_id=self.note_a.id)

    def test_invalid_project(self):
        with self.assertRaisesRegex(Exception, 'Invalid project'):
            self.check(self.member, project_id=999999)

    # ----------------------- Session properties -------------------------------
    def test_session_owner_and_sample(self):
        owner, extra = self.check(self.member, project_id=self.proj_a2.id,
                                  sample_id=self.sample_a2.id)
        extra['raw'] = {}
        self.dm._user = self.admin
        s = self.dm.create_session(booking_id=self.booking.id,
                                   name='test_owner_session', extra=extra)
        try:
            self.assertEqual(s.owner, self.member)
            self.assertEqual(s.owner_id, self.member.id)
            self.assertEqual(s.sample.id, self.sample_a2.id)
            self.assertEqual(s.project.id, self.proj_a2.id)
        finally:
            self.dm.delete_session(id=s.id)

    def test_old_session_owner_is_booking_owner(self):
        self.dm._user = self.admin
        s = self.dm.create_session(booking_id=self.booking.id,
                                   name='test_old_session', extra={'raw': {}})
        try:
            self.assertEqual(s.owner, self.owner)
            self.assertEqual(s.owner_id, self.owner.id)
            self.assertIsNone(s.sample)
        finally:
            self.dm.delete_session(id=s.id)


if __name__ == '__main__':
    unittest.main()
