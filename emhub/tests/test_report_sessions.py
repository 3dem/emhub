""" Tests for the helpers of the Sessions Overview report. """

import datetime as dt
import unittest
from types import SimpleNamespace

from emhub.data.content.report_sessions import (image_bins, month_keys,
                                                label_every, is_staff_user,
                                                session_runner, session_people,
                                                usage_drilldown)


def _user(name, roles=()):
    roles = list(roles)
    unit = next((r[6:] for r in roles if r.startswith('staff-')), None)
    return SimpleNamespace(name=name, is_manager='manager' in roles, staff_unit=unit)


class TestReportSessions(unittest.TestCase):

    def test_image_bins(self):
        self.assertEqual(image_bins([]), [])
        values = [150, 900, 2600, 4000, 4999, 5000, 12000, 55000]
        bins = image_bins(values, max_bins=8, tail_quantile=0.85)
        # Every value in exactly one bin, round edges
        self.assertEqual(sum(b['count'] for b in bins), len(values))
        self.assertEqual(sorted(i for b in bins for i in b['indexes']), list(range(len(values))))
        step = bins[0]['hi']
        self.assertIn(step, (2000, 2500, 5000))
        for b in bins[:-1]:
            self.assertEqual(b['hi'] - b['lo'], step)
        # The huge one goes in a last open bin
        self.assertIsNone(bins[-1]['hi'])
        self.assertTrue(bins[-1]['label'].startswith('≥'))
        self.assertIn(7, bins[-1]['indexes'])
        self.assertEqual(image_bins([1200, 3000, 6100])[1]['label'], '1–2k')

    def test_image_bins_no_tail(self):
        bins = image_bins([200, 300, 900], max_bins=8)
        self.assertEqual([b['label'] for b in bins], ['<500', '500–1k'])
        self.assertEqual([b['count'] for b in bins], [2, 1])

    def test_month_keys(self):
        keys = month_keys(dt.date(2025, 11, 15), dt.date(2026, 2, 1))
        self.assertEqual([k for k, _ in keys], ['2025-11', '2025-12', '2026-01', '2026-02'])
        self.assertEqual([l for _, l in keys], ['Nov ’25', 'Dec', 'Jan ’26', 'Feb'])
        self.assertEqual(label_every(3), 1)
        self.assertEqual(label_every(12), 1)
        self.assertEqual(label_every(48), 7)

    def test_runner(self):
        staff = _user('Staff', ['user', 'staff-cryoem'])
        manager = _user('Manager', ['manager'])
        user = _user('User', ['user'])
        other = _user('Other', ['user'])
        self.assertTrue(is_staff_user(staff))
        self.assertTrue(is_staff_user(manager))
        self.assertFalse(is_staff_user(user))
        self.assertFalse(is_staff_user(None))

        def _b(owner, operator=None):
            return SimpleNamespace(owner=owner, operator=operator)

        self.assertEqual(session_runner(_b(user, staff)), ('staff', staff))
        self.assertEqual(session_runner(_b(user)), ('users', user))
        # A user as operator does not make it staff-run: the owner ran it
        self.assertEqual(session_runner(_b(user, other)), ('users', user))
        # Booked by staff without an operator
        self.assertEqual(session_runner(_b(manager)), ('staff', manager))

        # Dialog columns: owner, and the staff operator or None
        self.assertEqual(session_people(None), (None, None))
        self.assertEqual(session_people(_b(user, staff)), (user, staff))
        self.assertEqual(session_people(_b(user, other)), (user, None))
        self.assertEqual(session_people(_b(manager)), (manager, None))

    def test_usage_drilldown(self):
        """ Bookings of each PI entry counted per booking owner. """
        a, b = SimpleNamespace(name='Ann'), SimpleNamespace(name='Bob')
        bk = lambda u: SimpleNamespace(owner=u)
        entries = [{'label': 'Lab X', 'bookings': [bk(b), bk(a), bk(b)]},
                   {'label': 'Lab Y', 'bookings': []}]
        series = usage_drilldown(entries)
        self.assertEqual(series[0], {'id': 'Lab X', 'name': 'Lab X',
                                     'data': [('Bob', 2), ('Ann', 1)]})
        self.assertEqual(series[1]['data'], [])


if __name__ == '__main__':
    unittest.main()
