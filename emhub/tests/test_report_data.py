""" Tests for the helpers of the Data Generation report. """

import datetime as dt
import unittest
from types import SimpleNamespace

from emhub.data.content.report_data import (
    TB, decimal_size, short_number, session_kind, chart_colors,
    granularities, bucket_key, time_buckets, aggregate, summary, per_day,
    size_bins, size_bin_index, kinds, top_groups, nice_max, NO_COLOR,
    in_service_since, tick_label, heat_step, HEAT_RAMP, LabColors,
    hash_color, LAB_COLORS, OTHERS_COLOR)


def _item(day, rid, tb, images, kind=None, pi=None):
    kind = kind or ('spa' if images > 100 else 'other')
    return {'date': dt.datetime(2026, *day), 'rid': rid, 'size': int(tb * TB),
            'images': images, 'kind': kind, 'pi': pi}


class TestReportData(unittest.TestCase):

    def test_units(self):
        # Decimal units, not the 1024 ones of Pretty.size
        self.assertEqual(decimal_size(31_010_000_000_000), '31.0 TB')
        self.assertEqual(decimal_size(2_063_600_000_000_000), '2,064 TB')
        self.assertEqual(decimal_size(245_000_000_000), '245 GB')
        self.assertEqual(decimal_size(6_470_000_000), '6.5 GB')
        self.assertEqual(decimal_size(750_000_000), '750 MB')
        self.assertEqual(decimal_size(0), '0')
        self.assertEqual(decimal_size(None), '0')
        self.assertEqual(short_number(7_098_683), '7.10 M')
        self.assertEqual(short_number(72_241), '72 k')
        self.assertEqual(short_number(5_557), '5.6 k')
        self.assertEqual(short_number(950), '950')

    def test_session_kind(self):
        self.assertEqual(session_kind({'.tiff': {}, '.xml': {}}, 5000), 'spa')
        self.assertEqual(session_kind({'.eer': {}, '.MDOC': {}}, 400), 'tomo')
        # Atlases and screening: no data collection, even with mdoc files
        self.assertEqual(session_kind({'.mrc': {}}, 24), 'other')
        self.assertEqual(session_kind({'.mdoc': {}}, 100), 'other')
        self.assertEqual(session_kind(None, None), 'other')

    def test_chart_colors(self):
        resources = {1: {'color': 'rgba(58, 186, 232, 1.0)'},
                     2: {'color': '#123456'}, 3: {'color': ''}}
        colors = chart_colors([1, 2, 3, 4], resources)
        # The resource colour, whatever the order or the selection
        self.assertEqual(colors, {1: 'rgba(58, 186, 232, 1.0)', 2: '#123456',
                                  3: NO_COLOR, 4: NO_COLOR})
        self.assertEqual(chart_colors([2, 1], resources)[1], colors[1])

    def test_granularities(self):
        d = dt.date
        self.assertEqual(granularities(d(2026, 11, 1), d(2026, 11, 30)),
                         ('day', ['day', 'month', 'year']))
        self.assertEqual(granularities(d(2026, 10, 1), d(2026, 12, 31)),
                         ('month', ['day', 'month', 'year']))
        self.assertEqual(granularities(d(2026, 1, 1), d(2026, 12, 31)),
                         ('month', ['month', 'year']))
        self.assertEqual(granularities(d(2022, 1, 1), d(2026, 12, 31)),
                         ('year', ['month', 'year']))
        self.assertEqual(granularities(d(2015, 1, 1), d(2026, 12, 31)),
                         ('year', ['year']))

    def test_buckets(self):
        d = dt.date(2026, 11, 30)
        self.assertEqual(bucket_key(d, 'day'), '2026-11-30')
        self.assertEqual(bucket_key(d, 'month'), '2026-11')
        self.assertEqual(bucket_key(d, 'year'), '2026')

        days = time_buckets(dt.date(2026, 10, 30), dt.date(2026, 11, 5), 'day')
        self.assertEqual(len(days), 7)
        self.assertEqual(days[0]['label'], 'Oct 30')
        self.assertEqual(days[2]['label'], 'Nov 1')
        self.assertEqual([b['show_label'] for b in days],
                         [True, False, True, False, False, False, True])
        months = time_buckets(dt.date(2025, 11, 15), dt.date(2026, 2, 1), 'month')
        self.assertEqual([b['key'] for b in months], ['2025-11', '2025-12', '2026-01', '2026-02'])
        years = time_buckets(dt.date(2024, 3, 1), dt.date(2026, 2, 1), 'year')
        self.assertEqual([b['key'] for b in years], ['2024', '2025', '2026'])

    def test_aggregate_summary(self):
        items = [_item((1, 5), 1, 2.0, 10000),
                 _item((1, 20), 2, 4.0, 8000, 'tomo'),
                 _item((1, 21), 1, 0.001, 20),       # atlas
                 _item((3, 2), 1, 1.0, 5000),
                 _item((3, 2), 3, 9.0, 9000)]        # instrument not shown
        buckets = aggregate(items, [1, 2],
                            time_buckets(dt.date(2026, 1, 1), dt.date(2026, 3, 31), 'month'),
                            'month')
        jan, feb, mar = buckets
        self.assertEqual(jan['values'][1], {'size': int(2.001 * TB), 'images': 10020, 'sessions': 1})
        self.assertEqual(jan['values'][2]['sessions'], 1)
        self.assertEqual(jan['total']['sessions'], 2)
        self.assertEqual(feb['total'], {'size': 0, 'images': 0, 'sessions': 0})
        self.assertEqual(mar['total']['size'], 1 * TB)

        s = summary(items[:4])
        self.assertEqual(s['sessions'], 4)
        self.assertEqual(s['data_sessions'], 3)
        self.assertEqual(s['images'], 23020)
        # Averages only over the data sessions
        self.assertAlmostEqual(s['size_per_session'], 7 * TB / 3)
        self.assertAlmostEqual(s['images_per_session'], 23000 / 3)
        self.assertAlmostEqual(s['size_per_image'], 7 * TB / 23000)
        self.assertEqual(summary([])['size_per_image'], 0)

    def test_per_day(self):
        d = dt.date
        # Up to today, not to the end of the period
        self.assertEqual(per_day(100, 10, d(2026, 1, 1), d(2026, 12, 31), today=d(2026, 1, 10)),
                         (10, 1, 10))
        # From the first session of the instrument
        self.assertEqual(per_day(50, 5, d(2026, 1, 1), d(2026, 12, 31), d(2026, 1, 6), d(2026, 1, 10)),
                         (10, 1, 5))
        self.assertEqual(per_day(50, 5, d(2027, 1, 1), d(2027, 12, 31), today=d(2026, 1, 10)),
                         (0, 0, 0))

    def test_in_service(self):
        d = dt.date
        self.assertIsNone(in_service_since(d(2022, 1, 1), d(2022, 1, 7)))
        self.assertIsNone(in_service_since(d(2022, 1, 1), None))
        self.assertEqual(in_service_since(d(2026, 1, 1), d(2026, 11, 6)), d(2026, 11, 6))

    def test_tick_label(self):
        self.assertEqual(tick_label(7_500_000), '7.5 M')
        self.assertEqual(tick_label(25_000), '25 k')
        self.assertEqual(tick_label(3000), '3,000')
        self.assertEqual(tick_label(0), '0')
        self.assertEqual(tick_label(0.15), '0.15')

    def test_heat_step(self):
        self.assertEqual(heat_step(0, 100), 0)
        self.assertEqual(heat_step(5, 0), 0)
        self.assertEqual(heat_step(1, 100), 1)
        self.assertEqual(heat_step(50, 100), 4)
        self.assertEqual(heat_step(100, 100), len(HEAT_RAMP) - 1)

    def test_size_bins(self):
        items = [_item((1, 1), 1, tb, 1000) for tb in (0.2, 0.5, 1.5, 3, 16, 31)]
        items.append(_item((1, 1), 1, 40, 50))  # not a data session
        bins = size_bins(items)
        self.assertEqual([b['label'] for b in bins], ['<0.5', '0.5–1', '1–2', '2–4', '4–8', '8–16', '≥16'])
        self.assertEqual([b['count'] for b in bins], [1, 1, 1, 1, 0, 0, 2])
        self.assertEqual(size_bin_index(int(0.5 * TB)), 1)
        self.assertEqual(size_bin_index(0), 0)
        self.assertEqual(size_bin_index(100 * TB), 6)

    def test_kinds_and_groups(self):
        a, b = SimpleNamespace(id=1), SimpleNamespace(id=2)
        items = [_item((1, 1), 1, 2, 1000, pi=a), _item((1, 2), 1, 5, 1000, 'tomo', pi=b),
                 _item((1, 3), 1, 0.1, 10, pi=a), _item((1, 4), 1, 1, 1000)]
        k = {e['key']: e for e in kinds(items)}
        self.assertEqual((k['spa']['count'], k['tomo']['count'], k['other']['count']), (2, 1, 1))
        self.assertEqual(k['tomo']['size'], 5 * TB)
        groups = top_groups(items, lambda it: it['pi'].id if it['pi'] else None)
        self.assertEqual([g['key'] for g in groups], [2, 1])
        self.assertEqual(groups[1]['count'], 2)
        self.assertEqual(len(top_groups(items, lambda it: it['pi'].id if it['pi'] else None, 1)), 1)

    def test_nice_max(self):
        self.assertEqual(nice_max(259), (300, [0, 100, 200, 300]))
        self.assertEqual(nice_max(2063), (3000, [0, 1000, 2000, 3000]))
        self.assertEqual(nice_max(35.8), (45, [0, 15, 30, 45]))
        self.assertEqual(nice_max(0), (1, [0, 1]))
        self.assertEqual(nice_max(0.4), (0.45, [0, 0.15, 0.3, 0.45]))


class TestLabColors(unittest.TestCase):
    GROUPS = {'ana@x.org': 'anagrp', 'bo@x.org': 'bogrp',
              'cy@x.org': 'cygrp', 'Di@x.org': 'centergrp',
              'ed@x.org': 'centergrp'}
    CENTERS = {'di@x.org': 'Center', 'ed@x.org': 'Center',
               'fa@x.org': 'Lone'}

    def _colors(self, groups_colors=None):
        return LabColors(groups_colors, self.GROUPS, self.CENTERS,
                         pi_names={'Ana A': 'ana@x.org', 'Bo B': 'bo@x.org',
                                   'Di D': 'di@x.org'})

    def test_hash(self):
        # Stable (not Python's randomised hash), from the palette
        self.assertEqual(hash_color('anagrp'), hash_color('AnaGrp'))
        self.assertIn(hash_color('anagrp'), LAB_COLORS)
        # Not near-white nor the gray of Others
        for c in LAB_COLORS:
            rgb = [int(c[i:i + 2], 16) for i in (1, 3, 5)]
            self.assertLess(sum(rgb) / 3, 200, c)
            self.assertNotEqual(c, OTHERS_COLOR)

    def test_same_color_any_labs(self):
        """ A lab has the same colour with other labs, in another order. """
        emails = ['ana@x.org', 'bo@x.org', 'cy@x.org', 'zz@x.org']
        first = {e: self._colors().pi(e) for e in emails}
        lc = self._colors()  # a new report, other labs, other order
        for e in reversed(emails[1:]):
            self.assertEqual(lc.pi(e), first[e])
        self.assertEqual(first['ana@x.org'], hash_color('anagrp'))
        self.assertEqual(first['zz@x.org'], hash_color('zz@x.org'))  # no group
        self.assertEqual(lc.pi('ANA@x.org'), first['ana@x.org'])

    def test_config_color_wins(self):
        lc = self._colors({'anagrp': '#123456', 'centergrp': '#654321'})
        self.assertEqual(lc.pi('ana@x.org'), '#123456')
        self.assertEqual(lc.pi('bo@x.org'), hash_color('bogrp'))
        # A center: the colour of its PIs group, whoever is met first
        self.assertEqual(lc.pi('ed@x.org'), '#654321')
        self.assertEqual(lc.pi('di@x.org'), '#654321')
        self.assertEqual(lc.center('Center'), '#654321')

    def test_centers(self):
        lc = self._colors()
        self.assertEqual(lc.pi('ed@x.org'), lc.pi('di@x.org'))
        self.assertEqual(lc.center('Center'), hash_color('centergrp'))
        # A center whose PIs have no group: the hash of the center
        self.assertEqual(lc.center('Lone'), hash_color('center:Lone'))

    def test_by_name(self):
        lc = self._colors({'anagrp': '#123456'})
        self.assertEqual(lc.by_name('Ana A'), '#123456')
        self.assertEqual(lc.by_name('Bo B'), lc.pi('bo@x.org'))
        self.assertEqual(lc.by_name('Di D'), lc.center('Center'))
        self.assertEqual(lc.by_name('Center'), lc.center('Center'))
        self.assertEqual(lc.by_name('acct_x'), hash_color('acct_x'))
        self.assertEqual(lc.by_name('Others'), OTHERS_COLOR)


if __name__ == '__main__':
    unittest.main()
