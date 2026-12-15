"""Information of Warp/M refinements of a population, for the WarpPopulation
viewer (blueprints/api_viewers_warp.py):

- species_params: the <Param> of a .species file.
- particles_stats: particles of a species, by half set and tilt series.
- refinement_history: the refinement rounds that led to a species, from the
  chain of emwrap jobs (job.star input population, info.json run time) or,
  without emwrap, from the versions of the species kept by Warp. A species
  that a job took from another population (Warp M Add Species) is followed
  into that population.
- local_resolution: the histogram of local resolution of a species.
- series_refinement: per tilt series scores and time of the M refinement,
  from its logs (refinement_temp/logs/refine_<series>.log).
"""

import glob
import json
import os
import re
import xml.etree.ElementTree as ET

from emtools.metadata import StarFile, WarpPopulation

# Short names of the emwrap jobs that write a population
JOB_PROGRAMS = {
    'emw-warp-mtools_create': 'Create population',
    'emw-warp-mtools_add_species': 'Add species',
    'emw-warp-mtools_subset': 'Subset species',
    'emw-warp-mcore': 'M refinement',
    'emw-warp-estimate_weights': 'Estimate weights',
    'emw-warp-mtools_resample': 'Resample',
}

# Options of emw-warp-mtools_add_species for a species taken from another
# population: the population, the species (empty: its first one) and the
# choice that says the species comes from M and not from RELION
SPECIES_POPULATION = 'input_species_population'
SPECIES_NAME = 'input_species'
SPECIES_ORIGIN = 'species_origin'
SPECIES_ORIGIN_M = '1'

_SCORE_LINE = re.compile(r'iteration (\d+)/(\d+), ([A-Za-z &]+?)(-?\d+(?:\.\d+)?(?:[eE]-?\d+)?)\s*$')
_FINAL_SCORE = re.compile(r'Final score: (-?[\d.]+(?:[eE]-?\d+)?)')
_TOOK = re.compile(r'Execution took ([\d.]+) seconds')


def species_params(species_file):
    """ The <Param Name Value> of a .species file as a dict ({} if unreadable). """
    try:
        root = ET.parse(species_file).getroot()
    except (OSError, ET.ParseError):
        return {}
    return {p.get('Name'): p.get('Value') for p in root.iter('Param')}


def _float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def particles_stats(particles_star):
    """ {'total', 'halves': {subset: n}, 'series': {source name: n}} of a
    species *_particles.star (None if missing). """
    if not particles_star or not os.path.exists(particles_star):
        return None
    halves, series = {}, {}
    total = 0
    with StarFile(particles_star) as sf:
        table = sf.getTableNames()[0]
        cols = sf.getTableInfo(table).getColumnNames()
        has_half = 'wrpRandomSubset' in cols
        has_source = 'wrpSourceName' in cols
        for row in sf.iterTable(table, guessType=False):
            total += 1
            if has_half:
                h = row.wrpRandomSubset
                halves[h] = halves.get(h, 0) + 1
            if has_source:
                s = row.wrpSourceName
                series[s] = series.get(s, 0) + 1
    return {'total': total, 'halves': halves, 'series': series}


def local_resolution(localres_star):
    """ [(resolution Å, voxels)] of a species *_localres.star, highest
    resolution last, without the empty bins (None if missing). """
    if not localres_star or not os.path.exists(localres_star):
        return None
    table = StarFile.getTableFromFile('', localres_star, guessType=False)
    bins = []
    for row in table:
        res, n = _float(row.wrpResolution), _float(row.wrpSamples)
        if res is None or n is None or res == float('inf'):
            continue
        bins.append((res, int(n)))
    while bins and not bins[0][1]:
        bins.pop(0)
    while bins and not bins[-1][1]:
        bins.pop()
    return bins


# ----------------------- Refinement history -----------------------------
def _job_folder(population_file):
    """ The emwrap job folder of a population (…/jobNNN/m/x.population),
    or None when it is not in one (no job.star). """
    folder = os.path.dirname(os.path.dirname(os.path.abspath(population_file)))
    return folder if os.path.exists(os.path.join(folder, 'job.star')) else None


def _job_options(job_folder):
    """ (job type label, {option: value}) from the job.star of a job. """
    job_star = os.path.join(job_folder, 'job.star')
    label = None
    with open(job_star) as f:
        for line in f:
            if line.startswith('_rlnJobTypeLabel'):
                label = line.split()[1]
                break
    options = {}
    table = StarFile.getTableFromFile('joboptions_values', job_star, guessType=False)
    for row in table:
        value = row.rlnJobOptionValue
        options[row.rlnJobOptionVariable] = '' if value in ('""', None) else value
    return label, options


def _job_elapsed(job_folder):
    """ Elapsed time of the last run of a job (h:mm:ss) from its info.json. """
    try:
        with open(os.path.join(job_folder, 'info.json')) as f:
            runs = json.load(f).get('runs') or []
        return runs[-1]['elapsed'].split('.')[0] if runs else ''
    except (OSError, ValueError, KeyError, TypeError):
        return ''


def _population_species(population_file):
    """ The species a population lists ([{'id', 'name', 'path'}]), or None
    when the population is gone or cannot be read. """
    try:
        return WarpPopulation(population_file).Species
    except Exception:
        return None


def _listed(species, guid, name, first=False):
    """ The species of a list with that GUID; by name only without a GUID
    (two species can have the same name: one added to a population that had
    one called so); with 'first' and neither of them, the first one. None
    when it is not in the list. """
    if guid:
        return next((s for s in species if s['id'] == guid), None)
    if name:
        return next((s for s in species if s['name'] == name), None)
    return species[0] if first and species else None


def _species_in(population_file, guid, name, first=False):
    """ The species file of a population with that GUID (by name only
    without a GUID, see _listed); with 'first' and neither of them, its
    first species. None when the population cannot be read, does not list
    the species or its file is gone. """
    s = _listed(_population_species(population_file) or [], guid, name, first)
    path = os.path.join(os.path.dirname(population_file), s['path']) if s else None
    return path if path and os.path.exists(path) else None


def _input_populations(job_folder, options):
    """ The populations in the options of a job: [(option, file)]. """
    project = os.path.dirname(os.path.dirname(job_folder))  # …/Type/jobNNN
    return [(k, os.path.join(project, v)) for k, v in options.items()
            if v.endswith('.population')]


def _worked_population(job_folder, options):
    """ The population a job worked on (the file, None if it has none or it
    is gone): not the one a species was only taken from. """
    for key, population in _input_populations(job_folder, options):
        if key != SPECIES_POPULATION:
            return population if os.path.exists(population) else None
    return None


def _species_before(job_folder, options, guid, name):
    """ Where a species of a job was before it: (population file, GUID,
    name, taken: the job took it from another population), or None when the
    job made the species (from RELION particles).

    It is the population the job worked on, if that one lists the species
    (also when the file of the species is gone there: that step has no
    values). If it lists other species only, the job added this one: a
    species taken from another population (emw-warp-mtools_add_species) is
    the one named in the options, with the GUID, and maybe the name, it had
    there. A population that is gone or cannot be read does not say which
    of the two it is: the history ends at this job (None), it does not go
    on with the species of the other population. """
    populations = dict(_input_populations(job_folder, options))
    taken_from = populations.pop(SPECIES_POPULATION, None)
    for population in populations.values():
        species = _population_species(population)
        if species is None:
            return None
        if _listed(species, guid, name):
            return population, guid, name, False
    # (a job saved before the choice existed only has the population when
    # the species was taken from it)
    if not taken_from or options.get(SPECIES_ORIGIN, SPECIES_ORIGIN_M) != SPECIES_ORIGIN_M:
        return None
    # The option is the name or the GUID of the species (empty: the first)
    wanted = options.get(SPECIES_NAME) or None
    species = (_species_in(taken_from, None, wanted, first=True)
               or (_species_in(taken_from, wanted, None) if wanted else None))
    if not species:
        return None
    p = species_params(species)
    return taken_from, p.get('GUID'), p.get('Name'), True


def _step(params, taken=False, **kwargs):
    # A new species (no previous version) has placeholder values, no map yet,
    # unless it was taken, with its maps, from another population
    created = not params.get('PreviousVersion') and not taken
    return dict({
        'version': params.get('Version', ''),
        'previous': params.get('PreviousVersion', ''),
        'resolution': None if created else _float(params.get('GlobalResolution')),
        'bfactor': None if created else _float(params.get('GlobalBFactor')),
    }, **kwargs)


def refinement_history(population_file, species_file, root=None, max_steps=100):
    """ The steps (oldest first) that led to a species: one per emwrap job
    of the chain of input populations (job, program, refined options, run
    time) followed back from the job of population_file, or, outside
    emwrap jobs, one per version of the species in its versions folder.
    root: paths of the jobs are given relative to it. """
    params = species_params(species_file)
    guid, name = params.get('GUID'), params.get('Name')
    steps = []
    job = _job_folder(population_file)
    seen = set()
    while job and (job, guid) not in seen and len(steps) < max_steps:
        seen.add((job, guid))
        label, options = _job_options(job)
        pop_files = glob.glob(os.path.join(job, 'm', '*.population'))
        sp = _species_in(pop_files[0], guid, name) if pop_files else None
        p = species_params(sp) if sp else {}
        program = label.split('.')[0] if label else ''
        # Options of the program (e.g. mcore.refine_particles = Yes)
        refined = [k.split('.', 1)[1] for k, v in options.items()
                   if '.' in k and v == 'Yes' and not k.startswith(('queue.', 'do_'))]
        before = _species_before(job, options, guid, name)
        steps.append(_step(
            p,
            taken=bool(before) and before[3],
            job=os.path.relpath(job, root) if root else os.path.basename(job),
            program=JOB_PROGRAMS.get(program, program),
            refined=refined,
            elapsed=_job_elapsed(job),
        ))
        if not before:
            break
        prev, guid, name, _ = before
        job = _job_folder(prev)

    if not steps:
        # Warp alone: the versions of the species
        versions = os.path.join(os.path.dirname(species_file), 'versions')
        by_version = {}
        for path in glob.glob(os.path.join(versions, '*', os.path.basename(species_file))):
            p = species_params(path)
            by_version[p.get('Version')] = (p, os.path.getmtime(path))
        current = params.get('Version')
        while current in by_version and len(steps) < max_steps:
            p, mtime = by_version.pop(current)
            steps.append(_step(p, mtime=mtime))
            current = p.get('PreviousVersion')
        if not steps:
            steps.append(_step(params))
    steps.reverse()
    return steps


# ----------------------- Per tilt series ---------------------------------
def _logs_folder(population_file):
    """ The refinement logs next to a population, if they are of an M
    refinement (EstimateWeights also writes refine_*.log, with no
    optimization iterations). """
    folder = os.path.join(os.path.dirname(population_file), 'refinement_temp', 'logs')
    logs = glob.glob(os.path.join(folder, 'refine_*.log'))
    return folder if logs and _parse_refine_log(logs[0])['iterations'] else None


def find_refinement_logs(population_file, max_jobs=50):
    """ (logs folder, population file) of the last M refinement that led to
    this population: its own, or the one of an earlier emwrap job (e.g. the
    input of EstimateWeights), or (None, None). """
    pop = os.path.abspath(population_file)
    for _ in range(max_jobs):
        if folder := _logs_folder(pop):
            return folder, pop
        job = _job_folder(pop)
        if not job:
            break
        _, options = _job_options(job)
        pop = _worked_population(job, options)
        if not pop:
            break
    return None, None


def _parse_refine_log(path):
    """ {'start', 'final', 'seconds', 'iterations'} of one refine_*.log. """
    start = final = seconds = None
    iterations = 0
    with open(path, errors='replace') as f:
        for line in f:
            if m := _SCORE_LINE.search(line):
                if start is None:
                    start = float(m.group(4))
                iterations = int(m.group(2))
            elif m := _FINAL_SCORE.search(line):
                final = float(m.group(1))
            elif m := _TOOK.search(line):
                seconds = float(m.group(1))
    return {'start': start, 'final': final, 'seconds': seconds, 'iterations': iterations}


def series_refinement(logs_folder, series_particles=None):
    """ One dict per tilt series refined by M: name, particles, start and
    final score, gain (%) and seconds. series_particles: {name.tomostar: n}. """
    series_particles = series_particles or {}
    rows = []
    for path in sorted(glob.glob(os.path.join(logs_folder, 'refine_*.log'))):
        name = os.path.basename(path)[len('refine_'):-len('.log')]
        r = _parse_refine_log(path)
        gain = None
        if r['start'] and r['final'] is not None:
            gain = (r['final'] - r['start']) / abs(r['start']) * 100
        rows.append(dict(r, name=name, gain=gain,
                         particles=series_particles.get(f'{name}.tomostar')))
    return rows
