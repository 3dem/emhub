""" The refinement history of a species of a Warp/M population
(emhub.data.warp_m): the chain of emwrap jobs that led to it, also through
the jobs that add a species to a population (emw-warp-mtools_add_species)
and that keep a subset of one (emw-warp-mtools_subset).

    python -m unittest emhub.tests.test_warp_refinement_history

Author: Daniel Marchan Torres
"""

import os
import shutil
import tempfile
import unittest

from emhub.data import warp_m

JOB_STAR = """
data_job

_rlnJobTypeLabel       {label}
_rlnJobIsContinue               0

data_joboptions_values

loop_
_rlnJobOptionVariable  #1
_rlnJobOptionValue  #2
{options}
"""

POPULATION = """<Population>
  <Param Name="Name" Value="{name}" />
  <Species>
{species}
  </Species>
  <Sources />
  <LastRefinementOptions>
    <Param Name="NIterations" Value="3" />
    <Param Name="BatchSize" Value="16" />
  </LastRefinementOptions>
</Population>
"""

SPECIES = """<Species>
  <Param Name="GUID" Value="{guid}" />
  <Param Name="Name" Value="{name}" />
  <Param Name="Version" Value="{version}" />
  <Param Name="PreviousVersion" Value="{previous}" />
  <Param Name="GlobalResolution" Value="{resolution}" />
  <Param Name="GlobalBFactor" Value="-100" />
</Species>
"""

RIBO, NUC, NUC_ADDED = 'ribo-guid', 'nuc-guid', 'nuc-added-guid'


class TestRefinementHistory(unittest.TestCase):
    """ A project where a nucleosome refined in its own population is added
    to the population of the ribosome:

        job001 create Nuc  -> job002 M  ----------------.
        job003 create Ribo -> job004 M  -> job005 add species -> job006 M
                                                           -> job007 subset
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        nuc = 'WarpMCore/job002/m/Nuc.population'
        ribo = 'WarpMCore/job004/m/Ribo.population'
        joint = 'WarpMAddSpecies/job005/m/Ribo.population'
        refined = 'WarpMCore/job006/m/Ribo.population'
        self.job('WarpMCreatePopulation/job001', 'emw-warp-mtools_create', {},
                 'Nuc', [(NUC, 'Nuc', 'n1', '', 12.0)])
        self.job('WarpMCore/job002', 'emw-warp-mcore',
                 {'mcore.population': 'WarpMCreatePopulation/job001/m/Nuc.population',
                  'mcore.refine_particles': 'Yes'},
                 'Nuc', [(NUC, 'Nuc', 'n2', 'n1', 9.9)])
        self.job('WarpMCreatePopulation/job003', 'emw-warp-mtools_create', {},
                 'Ribo', [(RIBO, 'Ribo', 'r1', '', 8.0)])
        self.job('WarpMCore/job004', 'emw-warp-mcore',
                 {'mcore.population': 'WarpMCreatePopulation/job003/m/Ribo.population'},
                 'Ribo', [(RIBO, 'Ribo', 'r2', 'r1', 3.3)])
        os.makedirs(self.path('WarpMCore/job004/m/refinement_temp/logs'))
        with open(self.path('WarpMCore/job004/m/refinement_temp/logs/'
                            'refine_TS_1.log'), 'w') as f:
            f.write('iteration 1/3, particle poses 0.5\nFinal score: 0.6\n')
        # The species gets a new GUID in the population it is added to
        self.job('WarpMAddSpecies/job005', 'emw-warp-mtools_add_species',
                 {'input_population': ribo, 'species_origin': '1',
                  'input_species_population': nuc, 'input_species': '""'},
                 'Ribo', [(RIBO, 'Ribo', 'r2', 'r1', 3.3),
                          (NUC_ADDED, 'Nuc', 'a1', '', 9.9)])
        self.job('WarpMCore/job006', 'emw-warp-mcore',
                 {'mcore.population': joint},
                 'Ribo', [(RIBO, 'Ribo', 'r3', 'r2', 3.2),
                          (NUC_ADDED, 'Nuc', 'a2', 'a1', 9.5)])
        self.job('WarpMSubset/job007', 'emw-warp-mtools_subset',
                 {'subset_species.population': refined,
                  'subset_species.species': 'Nuc'},
                 'Ribo', [(RIBO, 'Ribo', 'r3', 'r2', 3.2),
                          (NUC_ADDED, 'Nuc', 'a2', 'a1', 9.5)])

    def tearDown(self):
        self.tmp.cleanup()

    def path(self, *p):
        return os.path.join(self.root, *p)

    def job(self, folder, label, options, population, species):
        """ A job folder with its job.star and its population: species as
        (GUID, name, version, previous version, resolution). """
        os.makedirs(self.path(folder, 'm'))
        with open(self.path(folder, 'job.star'), 'w') as f:
            f.write(JOB_STAR.format(label=label, options='\n'.join(
                f'{k}  {v}' for k, v in options.items())))
        entries = []
        for guid, name, version, previous, resolution in species:
            rel = f'species/{name}_{guid}/{name}.species'
            os.makedirs(os.path.dirname(self.path(folder, 'm', rel)))
            with open(self.path(folder, 'm', rel), 'w') as f:
                f.write(SPECIES.format(guid=guid, name=name, version=version,
                                       previous=previous, resolution=resolution))
            entries.append(f'    <Species GUID="{guid}" Path="{rel}" />')
        with open(self.path(folder, 'm', f'{population}.population'), 'w') as f:
            f.write(POPULATION.format(name=population, species='\n'.join(entries)))

    def history(self, job, guid, name, population='Ribo'):
        steps = warp_m.refinement_history(
            self.path(job, 'm', f'{population}.population'),
            self.path(job, 'm', f'species/{name}_{guid}/{name}.species'),
            self.root)
        return [(s['job'], s['program'], s['version']) for s in steps]

    def test_species_added_from_another_population(self):
        """ The species is followed into the population it was taken from,
        not into the one it was added to. """
        self.assertEqual(self.history('WarpMSubset/job007', NUC_ADDED, 'Nuc'), [
            ('WarpMCreatePopulation/job001', 'Create population', 'n1'),
            ('WarpMCore/job002', 'M refinement', 'n2'),
            ('WarpMAddSpecies/job005', 'Add species', 'a1'),
            ('WarpMCore/job006', 'M refinement', 'a2'),
            ('WarpMSubset/job007', 'Subset species', 'a2')])
        # A species made from RELION particles has no map yet; one taken
        # from another population brings its own
        steps = warp_m.refinement_history(
            self.path('WarpMCore/job006/m/Ribo.population'),
            self.path(f'WarpMCore/job006/m/species/Nuc_{NUC_ADDED}/Nuc.species'))
        self.assertEqual([s['resolution'] for s in steps],
                         [None, 9.9, 9.9, 9.5])

    def test_species_of_the_population(self):
        self.assertEqual(self.history('WarpMSubset/job007', RIBO, 'Ribo'), [
            ('WarpMCreatePopulation/job003', 'Create population', 'r1'),
            ('WarpMCore/job004', 'M refinement', 'r2'),
            ('WarpMAddSpecies/job005', 'Add species', 'r2'),
            ('WarpMCore/job006', 'M refinement', 'r3'),
            ('WarpMSubset/job007', 'Subset species', 'r3')])

    def test_worked_population_gone(self):
        """ Without the population the job worked on, the history of one of
        its species ends at that job: it does not go on with the species of
        the population another one was taken from. """
        shutil.rmtree(self.path('WarpMCore/job004'))
        self.assertEqual(self.history('WarpMSubset/job007', RIBO, 'Ribo'), [
            ('WarpMAddSpecies/job005', 'Add species', 'r2'),
            ('WarpMCore/job006', 'M refinement', 'r3'),
            ('WarpMSubset/job007', 'Subset species', 'r3')])
        # Not a population file
        os.makedirs(self.path('WarpMCore/job004/m'))
        with open(self.path('WarpMCore/job004/m/Ribo.population'), 'w') as f:
            f.write('<Population>')
        self.assertEqual(
            [s[0] for s in self.history('WarpMSubset/job007', RIBO, 'Ribo')],
            ['WarpMAddSpecies/job005', 'WarpMCore/job006', 'WarpMSubset/job007'])

    def test_species_file_gone(self):
        """ A species the worked population lists is followed there, also
        when its file is gone: that step has no values. """
        os.remove(self.path(f'WarpMCore/job004/m/species/Ribo_{RIBO}/Ribo.species'))
        self.assertEqual(self.history('WarpMSubset/job007', RIBO, 'Ribo'), [
            ('WarpMCreatePopulation/job003', 'Create population', 'r1'),
            ('WarpMCore/job004', 'M refinement', ''),
            ('WarpMAddSpecies/job005', 'Add species', 'r2'),
            ('WarpMCore/job006', 'M refinement', 'r3'),
            ('WarpMSubset/job007', 'Subset species', 'r3')])

    def test_same_name_species(self):
        """ A species added to a population that has one with its name is
        not that one: it is followed by its GUID, into the population it
        was taken from, and each step has its own values. """
        old = 'nuc-old-guid'
        self.job('WarpMCreatePopulation/job013', 'emw-warp-mtools_create', {},
                 'Ribo', [(RIBO, 'Ribo', 'r1', '', 8.0),
                          (old, 'Nuc', 'o1', '', 20.0)])
        self.job('WarpMCore/job014', 'emw-warp-mcore',
                 {'mcore.population': 'WarpMCreatePopulation/job013/m/Ribo.population'},
                 'Ribo', [(RIBO, 'Ribo', 'r2', 'r1', 3.3),
                          (old, 'Nuc', 'o2', 'o1', 15.0)])
        self.job('WarpMAddSpecies/job015', 'emw-warp-mtools_add_species',
                 {'input_population': 'WarpMCore/job014/m/Ribo.population',
                  'species_origin': '1', 'input_species': '""',
                  'input_species_population': 'WarpMCore/job002/m/Nuc.population'},
                 'Ribo', [(RIBO, 'Ribo', 'r2', 'r1', 3.3),
                          (old, 'Nuc', 'o2', 'o1', 15.0),
                          (NUC_ADDED, 'Nuc', 'a1', '', 9.9)])
        self.job('WarpMCore/job016', 'emw-warp-mcore',
                 {'mcore.population': 'WarpMAddSpecies/job015/m/Ribo.population'},
                 'Ribo', [(RIBO, 'Ribo', 'r3', 'r2', 3.2),
                          (old, 'Nuc', 'o3', 'o2', 14.0),
                          (NUC_ADDED, 'Nuc', 'a2', 'a1', 9.5)])
        self.assertEqual(self.history('WarpMCore/job016', NUC_ADDED, 'Nuc'), [
            ('WarpMCreatePopulation/job001', 'Create population', 'n1'),
            ('WarpMCore/job002', 'M refinement', 'n2'),
            ('WarpMAddSpecies/job015', 'Add species', 'a1'),
            ('WarpMCore/job016', 'M refinement', 'a2')])
        # The one the population had is followed in its own jobs
        self.assertEqual(self.history('WarpMCore/job016', old, 'Nuc'), [
            ('WarpMCreatePopulation/job013', 'Create population', 'o1'),
            ('WarpMCore/job014', 'M refinement', 'o2'),
            ('WarpMAddSpecies/job015', 'Add species', 'o2'),
            ('WarpMCore/job016', 'M refinement', 'o3')])

    def test_species_by_guid_in_the_options(self):
        """ The species to take can be named by its GUID in the options. """
        self.job('WarpMAddSpecies/job017', 'emw-warp-mtools_add_species',
                 {'input_population': 'WarpMCore/job004/m/Ribo.population',
                  'species_origin': '1', 'input_species': NUC,
                  'input_species_population': 'WarpMCore/job002/m/Nuc.population'},
                 'Ribo', [(RIBO, 'Ribo', 'r2', 'r1', 3.3),
                          (NUC_ADDED, 'Nuc', 'a1', '', 9.9)])
        self.assertEqual(
            [s[0] for s in self.history('WarpMAddSpecies/job017', NUC_ADDED, 'Nuc')],
            ['WarpMCreatePopulation/job001', 'WarpMCore/job002',
             'WarpMAddSpecies/job017'])

    def test_species_without_map(self):
        """ A species made from RELION particles has no resolution until M
        refines it, whatever jobs come before. """
        self.job('WarpEstimateWeights/job011', 'emw-warp-estimate_weights',
                 {'estimate_weights.population':
                  'WarpMCreatePopulation/job001/m/Nuc.population'},
                 'Nuc', [(NUC, 'Nuc', 'n1', '', 12.0)])
        steps = warp_m.refinement_history(
            self.path('WarpEstimateWeights/job011/m/Nuc.population'),
            self.path(f'WarpEstimateWeights/job011/m/species/Nuc_{NUC}/Nuc.species'))
        self.assertEqual([(s['program'], s['resolution']) for s in steps],
                         [('Create population', None), ('Estimate weights', None)])

    def test_renamed_species(self):
        """ A species added with another name is the one named in the job
        (or the first one) in the population it was taken from. """
        self.job('WarpMAddSpecies/job008', 'emw-warp-mtools_add_species',
                 {'input_population': 'WarpMCore/job004/m/Ribo.population',
                  'species_origin': '1', 'input_species': 'Nuc',
                  'input_species_population': 'WarpMCore/job002/m/Nuc.population'},
                 'Ribo', [(RIBO, 'Ribo', 'r2', 'r1', 3.3),
                          ('other-guid', 'Histones', 'h1', '', 9.9)])
        self.assertEqual(
            [s[0] for s in self.history('WarpMAddSpecies/job008',
                                        'other-guid', 'Histones')],
            ['WarpMCreatePopulation/job001', 'WarpMCore/job002',
             'WarpMAddSpecies/job008'])

    def test_species_from_relion(self):
        """ A species added from RELION particles starts in that job, also
        with a population left in the hidden field. """
        self.job('WarpMAddSpecies/job009', 'emw-warp-mtools_add_species',
                 {'input_population': 'WarpMCore/job004/m/Ribo.population',
                  'species_origin': '0',
                  'input_species_population': 'WarpMCore/job002/m/Nuc.population'},
                 'Ribo', [(RIBO, 'Ribo', 'r2', 'r1', 3.3),
                          ('new-guid', 'Nuc', 'x1', '', 15.0)])
        self.assertEqual(self.history('WarpMAddSpecies/job009', 'new-guid', 'Nuc'),
                         [('WarpMAddSpecies/job009', 'Add species', 'x1')])

    def test_job_without_the_choice(self):
        """ Jobs saved before 'species_origin' existed. """
        self.job('WarpMCreatePopulation/job010', 'emw-warp-mtools_create',
                 {'input_population': 'WarpMCore/job004/m/Ribo.population',
                  'input_species_population': 'WarpMCore/job002/m/Nuc.population'},
                 'Ribo', [(RIBO, 'Ribo', 'r2', 'r1', 3.3),
                          (NUC_ADDED, 'Nuc', 'a1', '', 9.9)])
        self.assertEqual(
            [s[0] for s in self.history('WarpMCreatePopulation/job010',
                                        NUC_ADDED, 'Nuc')],
            ['WarpMCreatePopulation/job001', 'WarpMCore/job002',
             'WarpMCreatePopulation/job010'])

    def test_refinement_logs(self):
        """ The logs of the last M refinement of the population a job worked
        on, not of the one a species was taken from. """
        logs, population = warp_m.find_refinement_logs(
            self.path('WarpMAddSpecies/job005/m/Ribo.population'))
        self.assertEqual(population, self.path('WarpMCore/job004/m/Ribo.population'))
        self.assertEqual(logs, self.path('WarpMCore/job004/m/refinement_temp/logs'))
        self.assertEqual(warp_m.find_refinement_logs(
            self.path('WarpMCore/job002/m/Nuc.population')), (None, None))


if __name__ == '__main__':
    unittest.main()
