"""
Users restricted to some instruments (User.extra 'restricted_resources')
can only book those; managers are not restricted and can book any
instrument for them. An empty list means no restriction.
"""
import datetime as dt
import shutil
import tempfile
import unittest

from emhub.data import DataManager


class TestRestrictedResources(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.instance = tempfile.mkdtemp(prefix='emhub-restricted-')
        dm = cls.dm = DataManager(cls.instance, cleanDb=True)
        dm.create_admin()
        cls.admin = dm._user
        dm.create_form(name='config:permissions', definition={
            'create_booking': {'prep': ['user']},
            'delete_booking': {'prep': ['user']}})
        dm.create_form(name='config:bookings', definition={})
        dm.create_form(name='config:resources', definition={})

        def resource(name):
            return dm.create_resource(
                name=name, tags='prep', status='active', image='', color='',
                extra={'requires_slot': False, 'requires_application': False,
                       'min_booking': 0, 'max_booking': 0,
                       'latest_cancellation': 0})

        cls.vitrobot = resource('Vitrobot01')
        cls.gp2 = resource('Leica GP2')
        cls.ace = resource('Leica ACE600')

        def user(name, roles, extra=None):
            u = dm.create_user(username=name, email=f'{name}@x.org',
                               password=name, name=name, roles=roles, pi_id=None)
            if extra:
                dm.update_user(id=u.id, extra=extra)
            return dm.get_user_by(id=u.id)

        cls.restricted = user('restricted', ['user'],
                              {'restricted_resources': [cls.vitrobot.id, cls.gp2.id]})
        cls.free = user('free', ['user'], {'restricted_resources': []})
        cls.manager = user('manager', ['user', 'manager'])
        cls._day = 10

    @classmethod
    def tearDownClass(cls):
        cls.dm.close()
        shutil.rmtree(cls.instance, ignore_errors=True)

    def tearDown(self):
        self.dm._user = self.admin

    def book(self, user, resource, owner=None):
        """ Book 2 hours on a new day (no overlaps between tests). """
        self.dm._user = user
        TestRestrictedResources._day += 1
        start = self.dm.date(dt.date.today() + dt.timedelta(days=self._day),
                             dt.time(9))
        owner = owner or user
        return self.dm.create_booking(
            title='test', type='booking', resource_id=resource.id,
            start=start, end=start + dt.timedelta(hours=2),
            owner_id=owner.id, creator_id=user.id)[0]

    def test_model(self):
        self.assertTrue(self.restricted.can_book_resource(self.vitrobot.id))
        self.assertFalse(self.restricted.can_book_resource(self.ace.id))
        self.assertTrue(self.free.can_book_resource(self.ace.id))
        self.assertEqual(self.dm.restricted_names(self.restricted),
                         ['Vitrobot01', 'Leica GP2'])

    def test_restricted_user_books_listed(self):
        b = self.book(self.restricted, self.vitrobot)
        self.assertEqual(b.resource_id, self.vitrobot.id)

    def test_restricted_user_cannot_book_other(self):
        with self.assertRaisesRegex(Exception,
                                    'You can only book Vitrobot01 and Leica GP2'):
            self.book(self.restricted, self.ace)

    def test_restricted_user_cannot_move_to_other(self):
        b = self.book(self.restricted, self.gp2)
        self.dm._user = self.restricted
        with self.assertRaisesRegex(Exception, 'can only book'):
            self.dm.update_booking(id=b.id, resource_id=self.ace.id)

    def test_no_restriction(self):
        b = self.book(self.free, self.ace)
        self.assertEqual(b.resource_id, self.ace.id)

    def test_manager_books_for_restricted_user(self):
        b = self.book(self.manager, self.ace, owner=self.restricted)
        self.assertEqual(b.owner_id, self.restricted.id)

    def test_user_cannot_lift_own_restriction(self):
        self.dm._user = self.restricted
        with self.assertRaisesRegex(Exception, "Only 'managers'"):
            self.dm.update_user(id=self.restricted.id,
                                extra={'restricted_resources': []})


if __name__ == '__main__':
    unittest.main()
