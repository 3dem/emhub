# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
"""
Tests of the experiment form of each resource in the booking dialog
(config:bookings 'experiment_forms' and 'display.show_experiment').

Run with:  python -m unittest emhub.tests.test_booking_experiment_forms
"""

import unittest

from emhub.data.content.dc_bookings import experiment_forms_config


class TestExperimentFormsConfig(unittest.TestCase):

    def test_plain_names_use_global_display(self):
        cfg = {'display': {'show_experiment': 'embedded'},
               'experiment_forms': {'Krios01': 'experiment_simple',
                                    'Krios02': 'experiment_simple'}}
        self.assertEqual(experiment_forms_config(cfg), {
            'Krios01': {'form': 'experiment_simple', 'display': 'embedded'},
            'Krios02': {'form': 'experiment_simple', 'display': 'embedded'}})

    def test_per_resource_display(self):
        cfg = {'display': {'show_experiment': 'embedded'},
               'experiment_forms': {
                   'Krios01': 'experiment_simple',
                   'Krios02': {'form': 'experiment_simple', 'display': 'modal'},
                   'Arctica01': {'form': 'experiment_simple'},
                   ' LSM 900 ': 'experiment_simple'}}
        result = experiment_forms_config(cfg)
        self.assertEqual(result['Krios01']['display'], 'embedded')
        self.assertEqual(result['Krios02']['display'], 'modal')
        self.assertEqual(result['Arctica01']['display'], 'embedded')
        self.assertIn('LSM 900', result)  # names are stripped

    def test_missing_or_invalid(self):
        self.assertEqual(experiment_forms_config({}), {})
        # No global display: plain names have no valid mode
        self.assertEqual(experiment_forms_config(
            {'experiment_forms': {'Krios01': 'experiment_simple'}}), {})
        cfg = {'display': {'show_experiment': 'modal'},
               'experiment_forms': {'Krios01': {'display': 'modal'},  # no form
                                    'Krios02': {'form': 'f', 'display': 'other'},
                                    'Talos': ''}}
        self.assertEqual(experiment_forms_config(cfg), {})


if __name__ == '__main__':
    unittest.main()
