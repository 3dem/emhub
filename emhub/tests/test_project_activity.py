""" Tests for the activity span and sessions grouping of the Projects list. """

import datetime as dt
import unittest

from emhub.data.content.project_activity import (project_activity,
                                                 group_sessions_by_month,
                                                 split_days)


def _d(y, m, d=1):
    return dt.datetime(y, m, d, 12, tzinfo=dt.timezone.utc)


class TestProjectActivity(unittest.TestCase):

    def test_no_events(self):
        self.assertIsNone(project_activity([]))
        self.assertIsNone(project_activity([(None, True)]))

    def test_monthly_bars(self):
        act = project_activity([(_d(2026, 8, 31), False),
                                (_d(2026, 10, 1), True),
                                (_d(2026, 10, 15), True),
                                (_d(2026, 11, 21), True)])
        self.assertEqual(act['step'], 'month')
        self.assertEqual(act['span'], 'Aug–Nov 2026')
        self.assertEqual(act['length'], '4 mo')
        self.assertEqual(act['days'], 82)  # Aug 31 to Nov 21
        self.assertEqual([b['count'] for b in act['bars']], [1, 0, 2, 1])
        self.assertEqual([b['session'] for b in act['bars']],
                         [False, False, True, True])
        # Empty month is a stub, the busiest month the tallest bar
        self.assertEqual(act['bars'][1]['height'], 2)
        self.assertEqual(max(b['height'] for b in act['bars']),
                         act['bars'][2]['height'])

    def test_single_month(self):
        act = project_activity([(_d(2026, 11, 3), False)])
        self.assertEqual(act['span'], 'Nov 2026')
        self.assertEqual(act['length'], '1 mo')
        self.assertEqual(len(act['bars']), 1)

    def test_quarters_and_years(self):
        act = project_activity([(_d(2025, 8), False), (_d(2026, 11), True)])
        self.assertEqual(act['step'], 'quarter')
        self.assertEqual(act['span'], 'Aug 2025 – Nov 2026')
        self.assertEqual(act['length'], '16 mo')
        self.assertTrue(act['bars'][0]['label'].startswith('Q3 2025'))
        self.assertTrue(act['bars'][-1]['label'].startswith('Q4 2026'))
        self.assertLessEqual(len(act['bars']), 12)

        act = project_activity([(_d(2014, 1), False), (_d(2026, 6), False)])
        self.assertEqual(act['step'], 'year')
        self.assertLessEqual(len(act['bars']), 13)
        self.assertEqual(act['length'], '12.5 yr')  # 150 months

    def test_split_days(self):
        # One project gets the whole booking
        self.assertEqual(split_days(2, {5: 3}), {5: 1.0 * 2})
        # Two projects with one session each share one day
        self.assertEqual(split_days(1, {1: 1, 2: 1}), {1: 0.5, 2: 0.5})
        # Shares follow the number of sessions, in half days
        self.assertEqual(split_days(2, {1: 3, 2: 1}), {1: 1.5, 2: 0.5})
        # A single session still gets half a day of a shared booking
        self.assertEqual(split_days(1, {241: 3, 243: 1}), {241: 0.5, 243: 0.5})
        self.assertEqual(split_days(2, {241: 3, 243: 1}), {241: 1.5, 243: 0.5})
        # More projects than half days: the total is kept, some get 0
        shares = split_days(1, {1: 1, 2: 1, 3: 1})
        self.assertEqual(sum(shares.values()), 1)
        self.assertTrue(all(d * 2 == int(d * 2) for d in shares.values()))
        self.assertEqual(sorted(shares.values()), [0, 0.5, 0.5])
        for days, w in [(3, {1: 1, 2: 1, 3: 1, 4: 2}), (5, {7: 2, 9: 5})]:
            shares = split_days(days, w)
            self.assertEqual(sum(shares.values()), days)
            self.assertTrue(all((d * 2).is_integer() for d in shares.values()))

    def test_group_sessions_by_month(self):
        items = [{'name': 'a', 'date': _d(2026, 10, 1), 'images': 10, 'size': 5},
                 {'name': 'b', 'date': _d(2026, 11, 21), 'images': 3, 'size': 2},
                 {'name': 'c', 'date': None, 'images': 0, 'size': 0},
                 {'name': 'd', 'date': _d(2026, 10, 24), 'images': 1, 'size': 1}]
        groups = group_sessions_by_month(items)
        self.assertEqual([g['month'] for g in groups],
                         ['November 2026', 'October 2026', 'No date'])
        self.assertEqual([it['name'] for it in groups[1]['items']], ['d', 'a'])
        self.assertEqual((groups[1]['count'], groups[1]['images'],
                          groups[1]['size']), (2, 11, 6))


if __name__ == '__main__':
    unittest.main()
