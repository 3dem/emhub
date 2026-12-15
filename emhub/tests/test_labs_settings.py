# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
"""
Tests of saving the Labs settings (dc_labs.plan_lab_changes / save_labs).

Run with:  python -m unittest emhub.tests.test_labs_settings
"""

import unittest
from types import SimpleNamespace

from emhub.data.content.dc_labs import plan_lab_changes, save_labs


def configs():
    return {
        'sessions': {
            'groups': {'Ana@x.org': 'anagrp', 'bob@x.org': 'bobgrp',
                       'carl@x.org': 'sharedgrp', 'dan@x.org': 'sharedgrp'},
            'centers': {'bob@x.org': 'Center B'},
            'raw': {'root': '/raw', 'jude_group_folder': '/data/{group}',
                    'jude_group_mapping': {'anagrp': '/research/ana',
                                           'sharedgrp': '/research/shared'}},
            'other': 1,
        },
        'reports': {'groups_colors': {'anagrp': '#111111',
                                      'sharedgrp': '#222222'},
                    'keep': True},
        'computing': {'accounts': {'ana_svc': 'ana@x.org'}},
    }


PIS = {1: 'Ana@x.org', 2: 'bob@x.org', 3: 'carl@x.org', 4: 'dan@x.org',
       5: 'eve@x.org'}


def lab(id, **kw):
    """ Current values of the lab id, updated with kw. """
    c = configs()
    email = PIS[id].lower()
    groups = {k.lower(): v for k, v in c['sessions']['groups'].items()}
    g = groups.get(email, '')
    values = dict(
        id=id, group=g, center=c['sessions']['centers'].get(email, ''),
        color=c['reports']['groups_colors'].get(g, ''),
        data_path=c['sessions']['raw']['jude_group_mapping'].get(g, ''),
        accounts=sorted(a for a, e in c['computing']['accounts'].items()
                        if e == email))
    values.update(kw)
    return values


def keyed(changes):
    return {(c['config'], c['key']): (c['old'], c['new']) for c in changes}


class TestPlanLabChanges(unittest.TestCase):

    def plan(self, *labs):
        return plan_lab_changes(configs(), PIS, list(labs))

    def test_no_changes(self):
        new, changes = self.plan(lab(2), lab(3), lab(5))
        self.assertEqual(changes, [])
        self.assertEqual(new['sessions']['other'], 1)
        self.assertTrue(new['reports']['keep'])

    def test_color_and_path(self):
        new, changes = self.plan(lab(2, color='#ABCDEF', data_path='/research/bob'))
        self.assertEqual(keyed(changes), {
            ('config:reports groups_colors', 'bobgrp'): (None, '#abcdef'),
            ('config:sessions raw.jude_group_mapping', 'bobgrp'): (None, '/research/bob')})
        self.assertEqual(new['reports']['groups_colors']['bobgrp'], '#abcdef')
        # Back to automatic / default: the entries are removed
        new, changes = self.plan(lab(1, color='', data_path=''))
        self.assertEqual(keyed(changes), {
            ('config:reports groups_colors', 'anagrp'): ('#111111', None),
            ('config:sessions raw.jude_group_mapping', 'anagrp'): ('/research/ana', None)})
        self.assertNotIn('anagrp', new['reports']['groups_colors'])

    def test_rename_group(self):
        """ The color and path move to the new group; the email key is
        normalized to lowercase. """
        new, changes = self.plan(lab(1, group='ana2grp'))
        k = keyed(changes)
        self.assertEqual(k[('config:sessions groups', 'Ana@x.org')], ('anagrp', None))
        self.assertEqual(k[('config:sessions groups', 'ana@x.org')], (None, 'ana2grp'))
        self.assertEqual(k[('config:reports groups_colors', 'anagrp')], ('#111111', None))
        self.assertEqual(k[('config:reports groups_colors', 'ana2grp')], (None, '#111111'))
        self.assertEqual(new['sessions']['raw']['jude_group_mapping'],
                         {'ana2grp': '/research/ana', 'sharedgrp': '/research/shared'})
        self.assertEqual(new['sessions']['groups']['ana@x.org'], 'ana2grp')

    def test_shared_group_kept(self):
        """ The entries of a group still used by another PI stay. """
        new, changes = self.plan(lab(3, group='carlgrp', color='', data_path=''))
        k = keyed(changes)
        self.assertEqual(k, {('config:sessions groups', 'carl@x.org'): ('sharedgrp', 'carlgrp')})
        self.assertEqual(new['reports']['groups_colors']['sharedgrp'], '#222222')

    def test_remove_group(self):
        new, changes = self.plan(lab(1, group='', color='', data_path='', center='C'))
        k = keyed(changes)
        self.assertEqual(k[('config:sessions groups', 'Ana@x.org')], ('anagrp', None))
        self.assertEqual(k[('config:sessions centers', 'ana@x.org')], (None, 'C'))
        self.assertNotIn('anagrp', new['reports']['groups_colors'])
        self.assertNotIn('anagrp', new['sessions']['raw']['jude_group_mapping'])

    def test_accounts(self):
        new, changes = self.plan(lab(1, accounts='ana_cs, ana_cs'), lab(2, accounts=['ana_svc']))
        self.assertEqual(keyed(changes), {
            ('config:computing accounts', 'ana_svc'): ('ana@x.org', 'bob@x.org'),
            ('config:computing accounts', 'ana_cs'): (None, 'ana@x.org')})
        # Created when config:computing has no accounts
        c = configs()
        del c['computing']
        new, changes = plan_lab_changes(c, PIS, [lab(5, accounts=['eve1'])])
        self.assertEqual(new['computing'], {'accounts': {'eve1': 'eve@x.org'}})

    def test_errors(self):
        cases = [
            (lab(1, group='Bad Group'), 'invalid Linux group'),
            (lab(1, color='red'), 'invalid color'),
            (lab(5, color='#123456'), 'needs a Linux group'),
            (lab(1, data_path='relative/path'), 'must be absolute'),
            (lab(1, accounts=['a b/c']), 'invalid HPC account'),
            (lab(2, accounts=['ana_svc']), 'already mapped to ana@x.org'),
            (dict(lab(1), id=99), 'unknown PI id 99'),
        ]
        for l, msg in cases:
            with self.subTest(msg=msg):
                with self.assertRaisesRegex(ValueError, msg):
                    self.plan(l)
        with self.assertRaisesRegex(ValueError, 'given to'):
            self.plan(lab(2, accounts=['x1']), lab(3, accounts=['x1']))


class FakeDM:
    def __init__(self, defs):
        self.forms = {f'config:{k}': SimpleNamespace(id=i, name=f'config:{k}', definition=v)
                      for i, (k, v) in enumerate(defs.items())}
        self.updated, self.created = [], []

    def get_config(self, name, default={}, cache=True):
        f = self.forms.get(f'config:{name}')
        return f.definition if f else default

    def get_users(self):
        return [SimpleNamespace(id=i, email=e, is_pi=True) for i, e in PIS.items()] + \
               [SimpleNamespace(id=9, email='m@x.org', is_pi=False)]

    def get_form_by_name(self, name):
        return self.forms.get(name)

    def update_form(self, id, definition):
        self.updated.append(next(f.name for f in self.forms.values() if f.id == id))
        next(f for f in self.forms.values() if f.id == id).definition = definition

    def create_form(self, name, definition):
        self.created.append(name)
        self.forms[name] = SimpleNamespace(id=len(self.forms), name=name, definition=definition)


class TestSaveLabs(unittest.TestCase):

    def test_save(self):
        c = configs()
        del c['computing']
        dm = FakeDM(c)
        changes = save_labs(dm, [lab(2, color='#abcdef')], dry_run=True)
        self.assertEqual(len(changes), 1)
        self.assertEqual(dm.updated, [])
        self.assertNotIn('bobgrp', dm.get_config('reports')['groups_colors'])

        save_labs(dm, [lab(2, color='#abcdef'), lab(5, accounts=['eve1'])])
        self.assertEqual(dm.updated, ['config:reports'])  # only the touched configs
        self.assertEqual(dm.created, ['config:computing'])
        self.assertEqual(dm.get_config('reports')['groups_colors']['bobgrp'], '#abcdef')
        self.assertEqual(dm.get_config('computing')['accounts'], {'eve1': 'eve@x.org'})

    def test_member_not_editable(self):
        with self.assertRaisesRegex(ValueError, 'unknown PI id 9'):
            save_labs(FakeDM(configs()), [dict(lab(1), id=9)])


if __name__ == '__main__':
    unittest.main()
