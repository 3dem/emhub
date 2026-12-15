""" Tests for the helpers of the Labs Activity report. """

import datetime as dt
import unittest
from types import SimpleNamespace

from emhub.data.content.report_labs import lab_activity, booking_days


def _user(uid, name):
    return SimpleNamespace(id=uid, name=name)


def _session(images, size):
    return SimpleNamespace(images=images, total_size=size, start=None)


def _booking(owner, rid, start, hours, sessions=()):
    start = dt.datetime(*start)
    b = SimpleNamespace(owner=owner, owner_id=owner.id, resource_id=rid,
                        start=start, end=start + dt.timedelta(hours=hours),
                        session=list(sessions))
    # Same as Booking.units
    b.units = lambda hours=24, h=hours: -(-h // hours)
    return b


class TestReportLabs(unittest.TestCase):

    def test_booking_days(self):
        b = _booking(_user(1, 'A'), 1, (2026, 1, 1, 9), 3)
        self.assertEqual(booking_days(b), 0.5)
        b = _booking(_user(1, 'A'), 1, (2026, 1, 1, 9), 40)
        self.assertEqual(booking_days(b), 2)

    def test_lab_activity(self):
        pi, ana, bo, out = (_user(1, 'Pi'), _user(2, 'Ana'), _user(3, 'Bo'),
                            _user(9, 'Other lab'))
        resources = [{'id': 10, 'name': 'Krios'}, {'id': 20, 'name': 'Vitrobot'},
                     {'id': 30, 'name': 'Unused'}]
        bookings = [
            _booking(ana, 10, (2026, 3, 2, 9), 24, [_session(100, 5), _session(50, 1)]),
            _booking(ana, 20, (2026, 3, 5, 9), 2),
            _booking(bo, 10, (2026, 4, 1, 9), 48, [_session(300, 10)]),
            _booking(out, 10, (2026, 4, 2, 9), 24, [_session(1, 1)]),
        ]
        data = lab_activity(bookings, [pi, ana, bo], resources,
                            can_view=lambda s: s.images > 60)

        # Bo has more days, then Ana; the PI has no bookings
        self.assertEqual([r['user'].name for r in data['rows']], ['Bo', 'Ana'])
        self.assertEqual([u.name for u in data['idle']], ['Pi'])
        self.assertEqual([c['id'] for c in data['columns']], [10, 20])

        ana_row = data['rows'][1]
        self.assertEqual(ana_row['cells'][10],
                         {'count': 1, 'days': 1, 'sessions': 2, 'images': 150, 'data': 6})
        self.assertEqual(ana_row['values']['count'], 2)
        self.assertEqual(ana_row['values']['days'], 1.5)
        self.assertEqual(data['totals'],
                         {'count': 3, 'days': 3.5, 'sessions': 3, 'images': 450, 'data': 16})
        self.assertEqual(data['columns'][0]['values']['days'], 3)

        # Months, newest first, with their totals
        self.assertEqual([g['month'] for g in data['groups']], ['April 2026', 'March 2026'])
        march = data['groups'][1]
        self.assertEqual((march['count'], march['days'], march['size']), (2, 1.5, 6))
        self.assertEqual([it['booking'].resource_id for it in march['items']], [20, 10])
        self.assertEqual([s['can_view'] for s in march['items'][1]['sessions']], [True, False])


if __name__ == '__main__':
    unittest.main()
