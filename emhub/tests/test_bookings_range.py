# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
"""
Tests of the date range queries of bookings (get_bookings_range,
get_next_bookings): the database stores 'YYYY-MM-DD HH:MM:SS.ffffff' and
the queries must not compare it as text with ISO strings.

Run with:  python -m unittest emhub.tests.test_bookings_range
"""

import datetime as dt
import shutil
import tempfile
import unittest

from emhub.data import DataManager
from emhub.data.imports.test import TestData

from emhub.tests.test_issue_report import TEST_JSON


class TestBookingsRange(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.instance = tempfile.mkdtemp(prefix='emhub-range-')
        dm = DataManager(cls.instance, cleanDb=True)
        TestData(dm, TEST_JSON, fix_dates=True)
        dm.close()
        cls.dm = DataManager(cls.instance)
        cls.bookings = cls.dm.get_bookings()

    @classmethod
    def tearDownClass(cls):
        cls.dm.close()
        shutil.rmtree(cls.instance, ignore_errors=True)

    def expected(self, start, end, resource=None):
        """ Bookings overlapping the local days start..end, in Python. """
        utc = dt.timezone.utc
        s = self.dm.date(start.date()).astimezone(utc)
        e = self.dm.date(end.date()).astimezone(utc) + dt.timedelta(days=1)
        return {b.id for b in self.bookings
                if (resource is None or b.resource_id == resource.id) and
                (s <= b.start <= e or s <= b.end <= e or (b.start <= s and b.end >= e))}

    def test_range(self):
        dm = self.dm
        starts = sorted({dm.dt_as_local(b.start).date() for b in self.bookings})
        self.assertTrue(starts)
        # Single days with bookings that start and end on that day were
        # missed when comparing as text
        single_day = [b for b in self.bookings
                      if dm.dt_as_local(b.start).date() == dm.dt_as_local(b.end).date()]
        self.assertTrue(single_day)
        for day in starts:
            d = dm.date(day)
            for days in (0, 1, 7):
                e = d + dt.timedelta(days=days)
                got = {b.id for b in dm.get_bookings_range(d, e)}
                self.assertEqual(got, self.expected(d, e), f"{day} + {days} days")

        r = single_day[0].resource
        d = dm.dt_as_local(single_day[0].start)
        got = {b.id for b in dm.get_bookings_range(d, d, resource=r)}
        self.assertIn(single_day[0].id, got)
        self.assertEqual(got, self.expected(d, d, resource=r))

    def test_next_bookings(self):
        now = self.dm.now()
        got = {b.id for b in self.dm.get_next_bookings(None)}
        self.assertEqual(got, {b.id for b in self.bookings if b.start >= now})


if __name__ == '__main__':
    unittest.main()
