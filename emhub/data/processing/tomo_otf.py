# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
""" Reader for on-the-fly CryoET sessions.

Walks a RELION 5 tomography project, locates the jobs of the OTF pipeline
(import -> motion correction -> CTF -> tilt series alignment -> tomogram)
and computes the metrics needed by the OTF dashboard.

Nothing in this module depends on Flask, so it can be used from a worker,
a script or the test suite.  Run it standalone for a quick check:

    python -m emhub.data.processing.tomo_otf /path/to/project
"""

import os
import re
import sys
import json
import math
import time
import logging
import argparse
import uuid
from glob import glob
from collections import OrderedDict, Counter

from emtools.metadata import StarFile, RelionStar
# The curation rule (reject limits, flags, tilts after a lost field) lives
# there only: shared with the emw-tilt-curation job and the curation skill
from emwrap.base.tilt_quality_curation import TiltQualityCuration

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------
# Pipeline definition
# --------------------------------------------------------------------------
# Stages are ordered: each one consumes the output of the previous.  The job
# types are the ones emwrap registers in default_pipeline.star.  Alternative
# job types for the same stage are listed together, so a project that used
# emw-warp-aretomo or emw-aretomo3-align instead of emw-warp-tsalign still
# resolves.  The Warp reconstruction is emw-warp-reconstruct;
# emw-warp-ctfrec is its type before both jobs were merged, kept for the
# jobs saved with it.  Jobs that do several stages at once (Warp OTF,
# AreTomo3) are in MULTI_STAGE_STARS.
STAGES = OrderedDict([
    ('import',    {'label': 'Tilt series movies imported',
                   'jobtypes': ['emw-import-ts']}),
    ('motioncorr', {'label': 'Motion correction',
                    'jobtypes': ['emw-warp-mctf']}),
    ('ctf',        {'label': 'CTF estimation',
                    'jobtypes': ['emw-warp-mctf']}),
    ('align',      {'label': 'Tilt series alignment',
                    'jobtypes': ['emw-warp-tsalign', 'emw-warp-aretomo',
                                 'emw-aretomo3-align']}),
    ('tomogram',   {'label': 'Tomogram reconstruction',
                    'jobtypes': ['emw-warp-reconstruct', 'emw-warp-ctfrec',
                                 'emw-aretomo3-reconstruct', 'emw-imod-reconstruct']}),
])
# The curation only needs motion correction and CTF: alignment and
# reconstruction are shown when there.  A job of theirs still running (or
# not written anything yet) does not change the status of a tilt series; a
# failure marks it failed, but its data is still judged and shown, and it
# can still be curated.
OPTIONAL_STAGES = ('align', 'tomogram')

# emw-warp-mctf does motion correction and CTF in one job, so both stages
# point at it.  Keep the distinction in the UI: the metrics differ.

# The global star file each emwrap job writes.  It is preferred among the
# job's pipeline output nodes, and used even before the node is registered,
# which happens while the job is still running -- exactly the case the
# dashboard cares about.
JOB_OUTPUT_STAR = {
    'emw-import-ts': 'tilt_series.star',
    'emw-warp-mctf': 'tilt_series.star',
    'emw-warp-tsalign': 'aligned_tilt_series.star',
    'emw-warp-aretomo': 'aligned_tilt_series.star',
    'emw-aretomo3-align': 'aligned_tilt_series.star',
    'emw-warp-reconstruct': 'tomograms.star',
    'emw-warp-ctfrec': 'tomograms.star',
    'emw-aretomo3-reconstruct': 'tomograms.star',
    'emw-imod-reconstruct': 'tomograms.star',
}

# Every emwrap tilt series job writes the series it could not process to a
# separate star file, so a per tilt series failure is recorded explicitly
# rather than inferred from missing output.
FAILED_STAR = 'failed_tilt_series.star'

# A dashboard shows one tilt analysis job (emwrap emw-tilt-analyze): the
# tilt series it analyzes, its jpegs, CTF fit views and image measures.  Its
# output, tilt_analysis.star, points to its thumbnails folder and to the
# tilt series it analyzes; a project may have several, one dashboard each.
ANALYSIS_JOBTYPE = 'emw-tilt-analyze'
ANALYSIS_STAR = 'tilt_analysis.star'
ANALYSIS_THUMBNAILS = 'thumbnails'
# Warp OTF and the AreTomo3 pipeline do motion correction, CTF, alignment
# and reconstruction in one job: an analysis of its tilt series gets those
# stages from it.  Job type -> the star file it writes for each stage after
# motion correction and CTF (the tomograms only when it reconstructs).
_ALIGN_AND_TOMOGRAM_STARS = OrderedDict([('align', 'aligned_tilt_series.star'),
                                         ('tomogram', 'tomograms.star')])
MULTI_STAGE_STARS = {
    'emw-warp-otf': _ALIGN_AND_TOMOGRAM_STARS,
    'emw-aretomo3': _ALIGN_AND_TOMOGRAM_STARS,
}

# The user's curation of a dashboard, in the folder of its tilt analysis
# job.  It lists what was taken out (deselected tilt series, excluded tilts
# per series by movie index), so anything not listed, such as a tilt series
# acquired later, is selected.
SELECTION_FILE = 'otf_selection.json'
# The labels of the tomograms (tilt series) of the project: at most one per
# tomogram, with an optional description.  Kept in the project, not in a
# job, so every dashboard of the project (and whatever else lists its
# tomograms) sees the same ones.  Not the labels of the jobs of the project
# (emwrap ProjectLabels, .emhub/labels.json).
LABELS_FILE = os.path.join('.emhub', 'tomo_labels.json')
LABEL_MAX_LENGTH = 40
LABEL_DESCRIPTION_MAX_LENGTH = 2000
# Asked for as the alignment or reconstruction job to show: none
NO_JOB = 'none'

# RELION 5 per-tilt columns we read.  Everything is optional: a job that did
# not run yet simply leaves the column out, and the metric comes back as None.
COL_TILT_ANGLE = 'rlnTomoNominalStageTiltAngle'
COL_PRE_EXPOSURE = 'rlnMicrographPreExposure'
COL_MICROGRAPH = 'rlnMicrographName'
COL_MOVIE_INDEX = 'rlnTomoTiltMovieIndex'
COL_MOVIE_NAME = 'rlnMicrographMovieName'
COL_POWER_SPECTRUM = 'rlnCtfPowerSpectrum'
# Not a RELION column: the CTF profile correlation from <movie>_ctf.json
COL_CTF_CORRELATION = 'ctfCorrelation'
# Not RELION columns either: the image content measures emwrap writes per
# tilt series, <tomoName>_imageqc.json beside the jpegs (emwrap TiltQualityCuration),
# kept raw in t['imageQc']; these are what the strips show.  Texture and
# dark area are relative to the series (TiltQualityCuration.relative_measures).
COL_IMAGE_QC = 'imageQc'
COL_IMAGE_TEXTURE = 'imageTexture'     # fraction of the series median
COL_DARK_AREA = 'darkAreaExcess'       # fraction of the field black beyond the series median
COL_MATCH_PEAK = 'matchPeak'           # phase correlation with the last good neighbour
COL_MATCH_NCC = 'matchNcc'             # normalised cross correlation with it
COL_FIELD_SHIFT = 'fieldShift'         # from the first tilt, fractions of the field of view

MOTION_COLS = ['rlnAccumMotionTotal', 'rlnAccumMotionEarly', 'rlnAccumMotionLate']
CTF_COLS = ['rlnDefocusU', 'rlnDefocusV', 'rlnCtfAstigmatism',
            'rlnCtfMaxResolution', 'rlnCtfFigureOfMerit', 'rlnCtfIceRingDensity']
ALIGN_COLS = ['rlnTomoXTilt', 'rlnTomoYTilt', 'rlnTomoZRot',
              'rlnTomoXShiftAngst', 'rlnTomoYShiftAngst']

# Global (per tilt series) columns.
COL_TOMO_NAME = 'rlnTomoName'
COL_TS_STAR = 'rlnTomoTiltSeriesStarFile'
COL_TS_PIXEL_SIZE = 'rlnTomoTiltSeriesPixelSize'
COL_PIXEL_SIZE = 'rlnMicrographOriginalPixelSize'
COL_ALIGNED_STACK = 'rlnTiltSeriesAligned'
COL_TOMOGRAM = 'rlnTomoReconstructedTomogram'
COL_TOMOGRAM_DENOISED = 'rlnTomoReconstructedTomogramDenoised'
COL_TOMO_BINNING = 'rlnTomoTomogramBinning'

# Columns that emwrap writes as a literal 0 when the value was never
# measured: updateMctfTsDict lets what a Warp movie xml lacks fall through a
# defaultdict(lambda: 0), and older emwrap versions wrote the motion columns
# that way too.  None of these can physically be zero, so a zero is "not
# reported": a tilt with one is not judged on it, and a series of zeros
# shows no value rather than a perfect score.
PLACEHOLDER_ZERO_COLS = {
    'rlnAccumMotionTotal', 'rlnAccumMotionEarly', 'rlnAccumMotionLate',
    'rlnCtfMaxResolution', 'rlnCtfFigureOfMerit', 'rlnCtfIceRingDensity',
}

# The triage thresholds and the curation rule's limits: their defaults, the
# reject limits being the rule's (TiltQualityCuration.DEFAULT_LIMITS), and
# where each rule limit sits (RULE_KEYS) are emwrap's TiltQualityCuration.Config,
# which the tilt analysis and tilt curation jobs write to their
# tilt_qc_config.json.
# A dashboard uses the defaults, then an entry's otf_thresholds, then its
# analysis job's file, then the page's unsaved changes (see OtfSession).
# Only data quality is judged here; job failures are handled separately.
DEFAULT_THRESHOLDS = TiltQualityCuration.Config.DEFAULT_THRESHOLDS
RULE_KEYS = TiltQualityCuration.Config.RULE_KEYS

STATUS_OK = 'ok'
STATUS_SUSPECT = 'suspect'
STATUS_BAD = 'bad'
STATUS_RUNNING = 'running'
STATUS_FAILED = 'failed'
# What the dashboard counts and filters as needing a look
STATUSES_NEED_REVIEW = (STATUS_SUSPECT, STATUS_BAD, STATUS_FAILED)



rule_limits = TiltQualityCuration.Config.rule_limits


# --------------------------------------------------------------------------
# Small statistics helpers.  All of them tolerate None and empty input.
# --------------------------------------------------------------------------
def _clean(values):
    return [v for v in values if v is not None and not math.isnan(v)]


def _mean(values):
    v = _clean(values)
    return sum(v) / len(v) if v else None


def _std(values):
    v = _clean(values)
    if len(v) < 2:
        return 0.0 if v else None
    m = sum(v) / len(v)
    return math.sqrt(sum((x - m) ** 2 for x in v) / len(v))


def _median(values):
    v = sorted(_clean(values))
    if not v:
        return None
    n = len(v)
    return v[n // 2] if n % 2 else 0.5 * (v[n // 2 - 1] + v[n // 2])


def _stats(values):
    """ mean/std/median/min/max in one dict, or None values if no data. """
    v = _clean(values)
    if not v:
        return {'n': 0, 'mean': None, 'std': None,
                'median': None, 'min': None, 'max': None}
    return {'n': len(v), 'mean': _mean(v), 'std': _std(v),
            'median': _median(v), 'min': min(v), 'max': max(v)}


def _measured(value, column):
    """ The value, or None for a placeholder zero (PLACEHOLDER_ZERO_COLS). """
    return None if value == 0.0 and column in PLACEHOLDER_ZERO_COLS else value


def _stats_measured(values, column=None):
    """ As _stats, leaving out placeholder zeros; a column of nothing but
    placeholder zeros reports as not reported. """
    values = _clean(values)
    st = _stats([_measured(v, column) for v in values])
    st['notReported'] = bool(values) and not st['n']
    return st


def _early_is_total(values_early, values_total):
    """ True when early motion carries no information of its own: with a
    per-tilt dose under RELION's 4 e/Å² split every frame counts as early. """
    pairs = [(e, t) for e, t in zip(values_early, values_total)
             if e is not None and t is not None]
    return bool(pairs) and all(abs(e - t) < 1e-6 for e, t in pairs)


def _float(cells, key):
    try:
        return float(cells[key])
    except (KeyError, TypeError, ValueError):
        return None


# --------------------------------------------------------------------------
# Star files, parsed once
# --------------------------------------------------------------------------
# The dashboard refreshes every 30 s and a session has a star file per tilt
# series and stage, most of which no longer change.  They are parsed once
# and kept, shared between requests, while their modification time and size
# stay the same, so a refresh mostly costs a stat per file and does not
# contend with acquisition for I/O.
_STAR_CACHE = {}
_STAR_CACHE_MAX = 50000     # files; cleared when full
# emwrap rewrites star files in place: one modified this recently may still
# be being written, so it is read but not kept.
_STAR_SETTLE_SECONDS = 5


# CTF profile correlations per tilt series, see _read_ctf_correlations
_CORR_CACHE = {}
# The json of a tilt series where adding them failed, (path, mtime), so it
# is not tried again on every refresh
_CORR_STORE_FAILED = set()

# Absolute paths written by the pipeline, as this host reads them, see
# OtfSession.project_path
_PATH_MAP = {}
# The part of a path from its job folder on: <JobType>/job012/...
_JOB_PART = re.compile(r'(?:^|/)([^/]+/job\d+/.*)$')


def _read_json(path):
    with open(path) as f:
        return json.load(f)


def _read_analysis_row(path):
    """ The 'analysis' row of a tilt_analysis.star, as a dict. """
    with StarFile(path) as sf:
        for row in sf.iterTable('analysis', guessType=False):
            return row._asdict()
    return {}


def _rmslash(path):
    return str(path).strip().rstrip('/')


def _read_cached(path, read):
    """ read(path), or what it returned before for this unchanged file.

    A file that cannot be parsed, being written as it is read for
    instance, gives the last good version of it if there is one, else
    None, so a refresh does not fail or lose a stage for a moment.
    """
    try:
        st = os.stat(path)
    except OSError:
        return None
    stamp = (st.st_mtime_ns, st.st_size)
    cached = _STAR_CACHE.get(path)
    if cached and cached[0] == stamp:
        return cached[1]
    settled = time.time() - st.st_mtime > _STAR_SETTLE_SECONDS
    try:
        value = read(path)
    except Exception as e:
        logger.warning('Could not read %s: %s', path, e)
        return cached[1] if cached else None
    if not value and cached and not settled:
        return cached[1]        # emptied to be written again, most likely
    if settled:
        if len(_STAR_CACHE) >= _STAR_CACHE_MAX:
            _STAR_CACHE.clear()
        _STAR_CACHE[path] = (stamp, value)
    return value


# --------------------------------------------------------------------------
# Job discovery
# --------------------------------------------------------------------------
class OtfJob:
    """ One job of the OTF pipeline, with its output star files resolved
    from the pipeline nodes rather than guessed from file names. """

    def __init__(self, project, job_id, jobtype, status, alias=None):
        self.project = project
        self.id = job_id                 # e.g. 'External/job020'
        self.jobtype = jobtype           # e.g. 'emw-warp-mctf'
        self.status = status             # RELION status label
        # RELION writes 'None' for a job without an alias
        self.alias = None if alias in (None, '', 'None') else alias
        self.outputs = []                # [(nodeName, nodeType)]
        self.inputs = []                 # star files it reads, project relative
        self.star = None                 # its global star, when it is known

    def with_star(self, star):
        """ A copy of this job whose global star file is star. """
        job = OtfJob(self.project, self.id, self.jobtype, self.status, self.alias)
        job.outputs, job.inputs, job.star = self.outputs, self.inputs, star
        return job

    @property
    def path(self):
        return self.project.join(self.id)

    @property
    def failed(self):
        return (self.status or '').lower() in ('failed', 'aborted')

    @property
    def running(self):
        return (self.status or '').lower() in ('running', 'scheduled')

    def output_star(self):
        """ Return the job's main global star file, project relative.

        Failed-series nodes are skipped: they are a separate output and are
        handled by failed_star().  The filename the job type is known to
        write wins over other nodes (emw-warp-tsalign also registers a
        tilt_series.star it may never write), and is the fallback while the
        node is not registered yet.
        """
        if self.star:
            return self.star
        known = JOB_OUTPUT_STAR.get(self.jobtype)
        rel = os.path.join(self.id, known) if known else None
        stars = [name for name, ntype in self.outputs
                 if name.endswith('.star') and 'failed' not in name.lower()
                 and 'failed' not in (ntype or '').lower()]
        if rel in stars:
            return rel
        if stars:
            return stars[0]
        if rel and os.path.exists(self.project.join(rel)):
            return rel
        return None

    def failed_star(self):
        """ Return the job's failed tilt series star file, if it has one. """
        for name, ntype in self.outputs:
            if name.endswith('.star') and (
                    'failed' in name.lower() or 'failed' in (ntype or '').lower()):
                return name
        # emw-warp-mctf writes the file but does not register it as a node.
        rel = os.path.join(self.id, FAILED_STAR)
        return rel if os.path.exists(self.project.join(rel)) else None

    def __repr__(self):
        return f'OtfJob({self.id}, {self.jobtype}, {self.status})'


# --------------------------------------------------------------------------
# Per-tilt-series metrics
# --------------------------------------------------------------------------
class TiltSeriesMetrics:
    """ Metrics for one tilt series, gathered across all pipeline stages.

    `tilts` holds the raw per-tilt values so the detail view can plot them
    without re-reading the star files.  The summary attributes are what the
    overview table and the session trends use.
    """

    def __init__(self, tomo_name):
        self.tomoName = tomo_name
        self.tilts = []              # list of dicts, one per tilt image
        self.stage = None            # last stage this TS reached
        self.stagesSeen = set()      # stages whose output lists this series
        self.failedAt = None         # stage whose job could not process it
        self.pending = set()         # optional stages whose job is still on it
        self.tiltCounts = OrderedDict()   # stage -> tilts its output lists
        self.status = None
        self.quality = None          # ok/suspect/bad, also when failed after CTF
        self.reasons = []            # why it is suspect/bad
        # Paths, filled in as the stages produce them
        self.tiltSeriesStar = None
        self.alignedStack = None
        self.tomogram = None
        self.pixelSize = None
        self.tsPixelSize = None
        self.tomoBinning = None

    # -- per-tilt access ---------------------------------------------------
    def values(self, key, used_only=True):
        return [t.get(key) for t in self.tilts
                if not (used_only and t.get('excluded'))]

    @property
    def nTilts(self):
        return len(self.tilts)

    @property
    def nUsed(self):
        return sum(1 for t in self.tilts if not t.get('excluded'))

    # -- summaries ---------------------------------------------------------
    def summarize(self, thresholds=None):
        """ Compute the summary metrics and the triage status. """
        th = thresholds or DEFAULT_THRESHOLDS

        self.motion = _stats_measured(
            self.values('rlnAccumMotionTotal'), 'rlnAccumMotionTotal')
        self.motionEarly = _stats_measured(
            self.values('rlnAccumMotionEarly'), 'rlnAccumMotionEarly')
        self.defocus = _stats(self.values('rlnDefocusU'))
        self.astigmatism = _stats(self.values('rlnCtfAstigmatism'))
        self.ctfRes = _stats_measured(
            self.values('rlnCtfMaxResolution'), 'rlnCtfMaxResolution')
        self.ctfFom = _stats_measured(
            self.values('rlnCtfFigureOfMerit'), 'rlnCtfFigureOfMerit')
        self.iceThickness = _stats_measured(
            self.values('rlnCtfIceRingDensity'), 'rlnCtfIceRingDensity')

        self.notReported = sorted(
            name for name, st in (
                ('accumulated motion', self.motion),
                ('early motion', self.motionEarly),
                ('CTF fit resolution', self.ctfRes),
                ('CTF figure of merit', self.ctfFom),
                ('ice ring density', self.iceThickness))
            if st.get('notReported'))

        self._alignment_metrics()

        # Defocus handedness / eucentricity: fit defocus against tilt angle
        # and keep the residual.  The trend itself is expected physics, the
        # scatter around it is what indicates a problem.
        self.defocusTrend = self._defocus_trend()

        self.earlyIsTotal = _early_is_total(self.values('rlnAccumMotionEarly'),
                                            self.values('rlnAccumMotionTotal'))
        self._judge_tilts(th)
        self._classify(th)
        return self

    @staticmethod
    def ctf_target(angle, spec):
        """ CTF fit resolution target (Å) for a tilt at this stage angle. """
        a = abs(angle or 0.0)
        low, high = spec['lowTilt'], spec['highTilt']
        if a <= low:
            return spec['lowTarget']
        if a >= high:
            return spec['highTarget']
        f = (a - low) / (high - low)
        return spec['lowTarget'] + f * (spec['highTarget'] - spec['lowTarget'])

    def _judge_tilts(self, th):
        """ Mark each used tilt with the limits it breaks.

        t['reject'] lists why a tilt would be unusable, t['offTarget'] why it
        is usable but not optimal.  A placeholder zero is never judged: a
        zero figure of merit that was never measured must not reject the
        tilt.
        """
        motion, early = th['motionTotal'], th['motionEarly']
        ctf, corr = th['ctfMaxResolution'], th['ctfCorrelation']
        match = th.get('neighbourMatch') or {}

        def over(v, limit):
            return v is not None and limit is not None and v > limit

        # Unusable: the curation rule's flags; off target: the targets here
        rule = self._rule_tilts()
        self._limits = rule_limits(th)
        flags = TiltQualityCuration.tilt_flags(rule, self._limits)
        relative = TiltQualityCuration.relative_measures(rule)
        for t, reject, (texture, dark) in zip(self.tilts, flags, relative):
            t[COL_IMAGE_TEXTURE], t[COL_DARK_AREA] = texture, dark
            off = []
            if not t.get('excluded'):
                # Each target can be turned off (None) by an entry
                m = _measured(t.get('rlnAccumMotionTotal'), 'rlnAccumMotionTotal')
                if over(m, motion.get('target')) and 'motion' not in reject:
                    off.append('motion')
                e = _measured(t.get('rlnAccumMotionEarly'), 'rlnAccumMotionEarly')
                if over(e, early.get('flag')) and not self.earlyIsTotal:
                    off.append('early')
                r = _measured(t.get('rlnCtfMaxResolution'), 'rlnCtfMaxResolution')
                if r is not None and 'ctf' not in reject and None not in (
                        ctf.get('lowTarget'), ctf.get('highTarget'),
                        ctf.get('lowTilt'), ctf.get('highTilt')):
                    if r > self.ctf_target(t.get(COL_TILT_ANGLE), ctf):
                        off.append('ctf')
                c = t.get(COL_CTF_CORRELATION)
                if (c is not None and corr.get('target') is not None
                        and 'ctfcorr' not in reject and c < corr['target']):
                    off.append('ctfcorr')
                # A different field needs both matches low: one alone is off
                # target, so a point under its line never reads as fine
                if 'field' not in reject:
                    qc = t.get(COL_IMAGE_QC) or {}
                    for col, limit in (('matchPeak', 'peak'), ('matchNcc', 'ncc')):
                        v, lim = qc.get(col), match.get(limit)
                        if v is not None and lim is not None and v < lim:
                            off.append(col)
            t['reject'], t['offTarget'] = reject, off

        self.rejectCounts = Counter(k for t in self.tilts for k in t['reject'])
        self.offTargetCounts = Counter(k for t in self.tilts for k in t['offTarget'])

        self.nRejected = sum(1 for t in self.tilts if t['reject'])
        self.nUsable = self.nUsed - self.nRejected
        # Tilts whose CTF fit misses a target, in resolution or correlation
        self.nCtfOffTarget = sum(1 for t in self.tilts
                                 if {'ctf', 'ctfcorr'} & set(t['offTarget']))

    def _rule_tilts(self):
        """ The tilts as the curation rule (emwrap TiltQualityCuration) takes them,
        in order; placeholder zeros are not measured. """
        def measured(col):
            return lambda t: _measured(t.get(col), col)
        values = {
            'motion': measured('rlnAccumMotionTotal'),
            'ctfResolution': measured('rlnCtfMaxResolution'),
            'figureOfMerit': measured('rlnCtfFigureOfMerit'),
            'ctfCorrelation': lambda t: t.get(COL_CTF_CORRELATION),
            'astigmatism': lambda t: t.get('rlnCtfAstigmatism'),
            'defocus': lambda t: t.get('rlnDefocusU'),
        }
        return [dict(t.get(COL_IMAGE_QC) or {},
                     movie=None if t.get(COL_MOVIE_INDEX) is None else int(t[COL_MOVIE_INDEX]),
                     angle=t.get(COL_TILT_ANGLE), dropped=bool(t.get('excluded')),
                     **{k: get(t) for k, get in values.items()})
                for t in self.tilts]

    def proposed_exclusions(self):
        """ {movie index: [flags]} for the tilts to propose leaving out:
        the unusable ones, and those after a tilt that lost the field on the
        same side of the first acquired tilt ('beyond', TiltQualityCuration.beyond_field).
        Needs summarize(). """
        flags = [list(t.get('reject', [])) for t in self.tilts]
        if getattr(self, '_limits', {}).get('beyond'):
            TiltQualityCuration.beyond_field(self._rule_tilts(), flags)
        return {int(t[COL_MOVIE_INDEX]): f for t, f in zip(self.tilts, flags)
                if f and t.get(COL_MOVIE_INDEX) is not None}

    def _alignment_metrics(self):
        """ Alignment quality from the Relion 5 columns that emwrap actually
        writes.

        emw-warp-tsalign stores only rlnTomoXTilt / YTilt / ZRot and the two
        shifts; there is no residual column, and the AreTomo .aln scores are
        not carried into the Relion metadata.  So quality has to be derived:

        tiltAxis   spread of the refined tilt axis (rlnTomoZRot) across the
                   tilts.  AreTomo refines one value per tilt and they should
                   agree; scatter means the alignment is not converging.
        shift      magnitude of the in plane shift, mean and max.  Large
                   values are normal on a drifting stage, so this is context
                   rather than a verdict.
        shiftRough rms of the second difference of the shift trajectory
                   ordered by tilt angle.  Stage drift is smooth, so a rough
                   trajectory means individual tilts were mis-registered.
                   This is the closest honest stand-in for a residual.
        tiltDev    rms deviation of the refined tilt (rlnTomoYTilt) from the
                   nominal stage tilt angle.
        """
        self.tiltAxis = _stats(self.values('rlnTomoZRot'))

        tilts = [t for t in self.tilts if not t.get('excluded')]
        tilts = [t for t in tilts if t.get(COL_TILT_ANGLE) is not None]
        tilts.sort(key=lambda t: t[COL_TILT_ANGLE])

        shifts, devs, traj = [], [], []
        for t in tilts:
            sx, sy = t.get('rlnTomoXShiftAngst'), t.get('rlnTomoYShiftAngst')
            if sx is not None and sy is not None:
                shifts.append(math.hypot(sx, sy))
                traj.append((sx, sy))
            nominal, refined = t.get(COL_TILT_ANGLE), t.get('rlnTomoYTilt')
            if nominal is not None and refined is not None:
                devs.append(abs(abs(refined) - abs(nominal)))

        self.shift = _stats(shifts)
        self.tiltDeviation = _stats(devs)
        self.shiftRoughness = self._trajectory_roughness(traj)

    @staticmethod
    def _trajectory_roughness(traj):
        """ rms of the second difference of a 2D trajectory, in the same
        units as the input.  None if there are too few points. """
        if len(traj) < 3:
            return None
        total = 0.0
        for i in range(1, len(traj) - 1):
            (x0, y0), (x1, y1), (x2, y2) = traj[i - 1], traj[i], traj[i + 1]
            dx = x2 - 2 * x1 + x0
            dy = y2 - 2 * y1 + y0
            total += dx * dx + dy * dy
        return math.sqrt(total / (len(traj) - 2))

    def _defocus_trend(self):
        """ Least squares fit of defocus vs tilt angle.  Returns slope
        (Å per degree), intercept and the rms residual, or None. """
        pairs = [(t.get(COL_TILT_ANGLE), t.get('rlnDefocusU'))
                 for t in self.tilts if not t.get('excluded')]
        pairs = [(x, y) for x, y in pairs if x is not None and y is not None]
        if len(pairs) < 4:
            return None
        n = len(pairs)
        mx = sum(x for x, _ in pairs) / n
        my = sum(y for _, y in pairs) / n
        sxx = sum((x - mx) ** 2 for x, _ in pairs)
        if sxx == 0:
            return None
        sxy = sum((x - mx) * (y - my) for x, y in pairs)
        slope = sxy / sxx
        intercept = my - slope * mx
        resid = math.sqrt(
            sum((y - (slope * x + intercept)) ** 2 for x, y in pairs) / n)
        return {'slope': slope, 'intercept': intercept, 'rms': resid}

    def _classify(self, th):
        """ Assign ok / suspect / bad, keeping the reasons for the tooltip.
        Job-level problems (failed, still running) are set by the caller and
        are deliberately not mixed with data quality: a series that failed
        after motion correction and CTF (an optional stage) stays failed,
        but its data is still judged, as self.quality with the reasons. """
        self.quality = None
        if self.status == STATUS_RUNNING or (
                self.status == STATUS_FAILED and self.failedAt not in OPTIONAL_STAGES):
            return

        level = STATUS_OK
        reasons = []

        def check(value, limits, msg, higher_is_worse=True):
            nonlocal level
            if value is None:
                return
            for name in (STATUS_BAD, STATUS_SUSPECT):
                lim = limits.get(name)
                if lim is None:
                    continue
                hit = value > lim if higher_is_worse else value < lim
                if hit:
                    level_word = 'poor' if name == STATUS_BAD else 'review'
                    reasons.append(msg.format(value=value, limit=lim,
                                              level=level_word))
                    if name == STATUS_BAD:
                        level = STATUS_BAD
                    elif level != STATUS_BAD:
                        level = STATUS_SUSPECT
                    break

        if self.nTilts:
            n = self.nTilts
            # Formatted only for the flags present: a limit an entry turned
            # off (None) never flags
            labels = {
                'motion': lambda: f'motion above {th["motionTotal"]["reject"]:.0f} Å',
                'ctf': lambda: f'CTF fit worse than {th["ctfMaxResolution"]["reject"]:.0f} Å',
                'ctfcorr': lambda: f'CTF profile correlation below {th["ctfCorrelation"]["reject"]}',
                'fom': lambda: f'CTF figure of merit below {th["ctfFigureOfMerit"]["reject"]}',
                'astigmatism': lambda: f'astigmatism above {th["astigmatism"]["reject"] / 1e4:.2f} µm',
                'defocus': lambda: f'defocus overfocused or above {th["defocus"]["reject"] / 1e4:.0f} µm',
                'blank': lambda: (f'image texture under {th["imageTexture"]["reject"]:.0%} '
                                  'of the series median'),
                'blacked': lambda: (f'black area over the series median by more than '
                                    f'{th["darkArea"]["reject"]:.0%} of the field'),
                'field': lambda: 'a different field from the tilt before it',
                'shifted': lambda: (f'the field shifted over {th["fieldShift"]["reject"]:.0%} '
                                    'from the first tilt'),
            }
            # Plain strings from here are formatted by check(), not here
            why = ', '.join(f'{c} with ' + (labels[k]() if k in labels
                                             else TiltQualityCuration.REASON_LABELS.get(k, k))
                            for k, c in self.rejectCounts.most_common())
            why = f' ({why})' if why else ''
            n_dropped = n - self.nUsable
            check(self.nUsable / n, th['usableFraction'],
                  f'Only {self.nUsable} of {n} tilts are usable{why}: '
                  '{value:.0%}, below the {level} limit of {limit:.0%}',
                  higher_is_worse=False)
            if level != STATUS_BAD:
                check(n_dropped / n, th['droppedFraction'],
                      f'{n_dropped} of {n} tilts are dropped or unusable{why}: '
                      '{value:.0%}, above the {level} limit of {limit:.0%}')
            if self.nUsed and 'early' in self.offTargetCounts:
                check(self.offTargetCounts['early'] / self.nUsed,
                      th['earlyMotionFraction'],
                      f'{self.offTargetCounts["early"]} of {self.nUsed} tilts '
                      f'have early motion above {th["motionEarly"]["flag"]:.0f} Å: '
                      '{value:.0%}, above the {level} limit of {limit:.0%}; '
                      'consider re-running motion correction with a different '
                      'frame grouping')
        check(self.shiftRoughness, th['shiftRoughness'],
              'Alignment shifts are irregular across tilt angle '
              '({value:.0f} Å, {level} limit {limit:.0f} Å)')

        self.quality = level
        if self.status != STATUS_FAILED:
            self.status = level
        self.reasons = reasons

    # -- serialization -----------------------------------------------------
    def json(self, with_tilts=False):
        d = {
            'tomoName': self.tomoName,
            'stage': self.stage,
            'failedAt': self.failedAt,
            'pending': sorted(self.pending),
            'status': self.status,
            'quality': self.quality,
            'reasons': self.reasons,
            'notReported': getattr(self, 'notReported', []),
            'stagesSeen': sorted(self.stagesSeen),
            'nTilts': self.nTilts,
            'nUsed': self.nUsed,
            'tiltCounts': self.tiltCounts,
            'pixelSize': self.pixelSize,
            'tsPixelSize': self.tsPixelSize,
            'tiltSeriesStar': self.tiltSeriesStar,
            'alignedStack': self.alignedStack,
            'tomogram': self.tomogram,
        }
        for name in ('motion', 'motionEarly', 'defocus', 'astigmatism',
                     'ctfRes', 'ctfFom', 'iceThickness', 'tiltAxis',
                     'shift', 'tiltDeviation'):
            d[name] = getattr(self, name, None)
        d['defocusTrend'] = getattr(self, 'defocusTrend', None)
        d['shiftRoughness'] = getattr(self, 'shiftRoughness', None)
        for name in ('nCtfOffTarget', 'nRejected', 'nUsable',
                     'rejectCounts', 'offTargetCounts'):
            d[name] = getattr(self, name, None)
        if with_tilts:
            d['tilts'] = self.tilts
        return d


# --------------------------------------------------------------------------
# The session
# --------------------------------------------------------------------------
def _check_selection(deselected, excluded_tilts=None, proposed_tilts=None, reviewed=None):
    """ Raise ValueError unless a selection posted by a browser has the
    expected shape: lists of tilt series names, {name: [movie indices]}.
    None stands for a part not posted. """
    def names(v):
        return isinstance(v, list) and all(isinstance(n, str) for n in v)

    def tilt_map(d):
        return d is None or (isinstance(d, dict) and all(
            isinstance(k, str) and isinstance(ids, list)
            and all(type(i) is int for i in ids) for k, ids in d.items()))

    if not (names(deselected) and tilt_map(excluded_tilts) and tilt_map(proposed_tilts)
            and (reviewed is None or names(reviewed))):
        raise ValueError('Invalid selection: expected lists of tilt series names and '
                         '{name: [movie indices]}')


class OtfSession:
    """ A single on-the-fly CryoET session, backed by a RELION 5 project,
    as one of its tilt analysis jobs (emw-tilt-analyze) shows it. """

    def __init__(self, path, analysis_job=None, thresholds=None,
                 align_job=None, tomo_job=None, draft_thresholds=None):
        """ analysis_job: the id of the tilt analysis job ('EMwrap/job012'
        or 'job012'), by default the project's latest one.  align_job,
        tomo_job: the alignment and reconstruction jobs to show, among those
        derived from the tilt series the analysis is of (see downstream()),
        by default the newest ones; NO_JOB to show none.  thresholds: the
        entry's overrides of the defaults, under the analysis job's
        configuration file (see config()); draft_thresholds: changes not
        saved yet, over all of them (validated, see TiltQualityCuration.Config). """
        self.path = os.path.abspath(os.path.expanduser(path))
        self._analysisId = _rmslash(analysis_job) if analysis_job else None
        self._analysisJob = None
        self._requested = {'align': _rmslash(align_job) if align_job else None,
                           'tomogram': _rmslash(tomo_job) if tomo_job else None}
        self._downstream = None
        # An override of one limit keeps the other limits of that metric
        self._entryThresholds = TiltQualityCuration.Config.merge(DEFAULT_THRESHOLDS, thresholds)
        if draft_thresholds:
            TiltQualityCuration.Config.validate(draft_thresholds, where='unsaved thresholds')
        self._draft = draft_thresholds or None
        self._thresholds = None
        self._config = None
        self._jobs = None
        self._stages = None
        self._ts = None
        self._queued = None

        if not os.path.exists(self.pipelineStar):
            raise Exception(
                f'Not a RELION project: {self.pipelineStar} does not exist')

    def join(self, *p):
        return os.path.join(self.path, *p)

    def project_path(self, path):
        """ A path the pipeline wrote, as this host reads it: project
        relative when it is in the project.  Some jobs write absolute paths,
        as the host that ran them mounts the project (/research_jude/... on
        the cluster, the project is ~/coescb/... on a workstation): one that
        does not exist here is looked for in the project, from the project
        folder's name or else from its job folder on.  Other paths are
        returned as they are. """
        if not path or not os.path.isabs(path):
            return path
        key = (self.path, path)
        if (mapped := _PATH_MAP.get(key)) is not None:
            return mapped
        mapped, found = path, True
        if path.startswith(self.path + os.sep):
            mapped = os.path.relpath(path, self.path)
        elif not os.path.exists(path):
            found = False
            parts = path.split('/')
            name = os.path.basename(self.path)
            candidates = []
            if name in parts:
                i = len(parts) - 1 - parts[::-1].index(name)
                candidates.append('/'.join(parts[i + 1:]))
            if m := _JOB_PART.search(path):
                candidates.append(m.group(1))
            for rel in candidates:
                if rel and os.path.exists(self.join(rel)):
                    mapped, found = rel, True
                    break
        # A path not found is looked for again next time: it may be written
        if found:
            if len(_PATH_MAP) >= _STAR_CACHE_MAX:
                _PATH_MAP.clear()
            _PATH_MAP[key] = mapped
        return mapped

    # kind -> (column of the source MRC, file emwrap writes for it)
    THUMBNAIL_KINDS = {
        'image': (COL_MICROGRAPH, '{name}.jpg'),
        'medium': (COL_MICROGRAPH, '{name}_medium.jpg'),
        'ps': (COL_POWER_SPECTRUM, '{name}_ps.jpg'),
        'ctf': (COL_POWER_SPECTRUM, '{name}_ctf.json'),
    }

    def tilt_thumbnail(self, tilt, kind='image'):
        """ A file the tilt analysis job writes for a tilt, as {'path',
        'version'}, or None if it has not been written: the tilt image (and a
        larger one), the CTF fit image and the CTF fit radial profile, in
        its thumbnails folder.  path is project relative;
        version is the modification time, for the URL, so the browser does
        not keep showing a cached copy after emwrap rewrites the file. """
        col, pattern = self.THUMBNAIL_KINDS[kind]
        src = tilt.get(col)
        if not src:
            return None
        rel = os.path.join(self.analysis()['thumbnails'],
                           pattern.format(name=TiltQualityCuration.tilt_name(src)))
        try:
            mtime = os.stat(self.join(rel)).st_mtime
        except OSError:
            return None
        return {'path': rel, 'version': int(mtime)}

    # -- the thresholds ----------------------------------------------------
    @property
    def config_file(self):
        """ The tilt QC configuration of the analysis job shown (TiltQualityCuration.Config):
        written by the job when it starts, saved over from the dashboard. """
        return TiltQualityCuration.Config.path(self.join(self.analysis_job.id))

    def config(self):
        """ The configuration file of the analysis job: {'path' (project
        relative), 'exists', 'error' (if it cannot be read: the dashboard
        then uses the entry's thresholds), 'updated', 'updatedBy', 'source',
        'loadedFrom' (the file the job first loaded it from), 'saved' (its
        thresholds, over the entry's)}. """
        if self._config is None:
            path = self.config_file
            info = {'path': os.path.relpath(path, self.path), 'exists': os.path.exists(path),
                    'error': None, 'updated': None, 'updatedBy': None, 'source': None,
                    'loadedFrom': None, 'saved': self._entryThresholds}
            if info['exists']:
                try:
                    data = TiltQualityCuration.Config.read_file(path)
                    info.update({k: data.get(k) for k in ('updated', 'updatedBy', 'source',
                                                          'loadedFrom')},
                                saved=TiltQualityCuration.Config.merge(self._entryThresholds,
                                                                       data['thresholds']))
                except (OSError, ValueError) as e:
                    info['error'] = str(e)
            self._config = info
        return self._config

    @property
    def thresholds(self):
        """ The thresholds the tilt series are judged with: the saved ones
        (config()) with the unsaved changes over them. """
        if self._thresholds is None:
            self._thresholds = TiltQualityCuration.Config.merge(self.config()['saved'], self._draft)
        return self._thresholds

    def save_config(self, thresholds, user=None):
        """ Write thresholds (all or some of them, over the saved ones) to
        the analysis job's configuration file; returns config(). """
        TiltQualityCuration.Config.validate(thresholds)
        TiltQualityCuration.Config.write(
            self.config_file, TiltQualityCuration.Config.merge(self.config()['saved'], thresholds),
            user=user, source='OTF dashboard', loaded_from=self.config()['loadedFrom'])
        self._config = self._thresholds = None
        self._ts = None
        return self.config()

    def config_files(self):
        """ The other tilt QC configuration files of the project (of its
        tilt analysis and tilt curation jobs), project relative, newest
        first: what the page can load thresholds from. """
        own = os.path.abspath(self.config_file)
        files = [p for p in glob(self.join('*', 'job*', TiltQualityCuration.Config.FILENAME))
                 if os.path.abspath(p) != own]
        files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        return [os.path.relpath(p, self.path) for p in files]

    def read_config_file(self, rel_path):
        """ The thresholds of one of config_files(), over the defaults. """
        if rel_path not in self.config_files() and rel_path != self.config()['path']:
            raise Exception(f'Not a tilt QC configuration file of this project: {rel_path}')
        return TiltQualityCuration.Config.read(self.join(rel_path))

    # -- the user's selection ---------------------------------------------
    def selection(self):
        """ The session's selection (see SELECTION_FILE): 'deselected'
        tilt series names, 'excludedTilts' {name: [movie indices]},
        'proposedTilts' {name: [movie indices]} the automatic proposals
        accepted (so one ticked again is not proposed again), 'reviewed'
        {name: {'by', 'at'}} the tilt series a curator marked as reviewed,
        who changed it last and when, and the 'exports' made from it. """
        try:
            with open(self.selection_file) as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        return {
            'deselected': sorted(set(data.get('deselected', []))),
            'excludedTilts': {name: sorted({int(i) for i in ids})
                              for name, ids in data.get('excludedTilts', {}).items() if ids},
            'proposedTilts': {name: sorted({int(i) for i in ids})
                              for name, ids in data.get('proposedTilts', {}).items() if ids},
            'reviewed': {name: r for name, r in data.get('reviewed', {}).items()
                         if isinstance(r, dict)},
            'updated': data.get('updated'),
            'updatedBy': data.get('updatedBy'),
            'exports': data.get('exports', []),
        }

    def save_selection(self, deselected, excluded_tilts, user=None, export=None,
                       proposed_tilts=None, reviewed=None):
        """ Store the selection, keeping the earlier exports and adding
        export if given, the stored proposedTilts unless proposed_tilts is
        given, and the stored reviewed marks unless reviewed (the names of
        the tilt series reviewed) is given: a name newly in it is stamped
        with user and the time.  Written then renamed, so a reader never
        gets a partial file.  Returns what was stored. """
        _check_selection(deselected, excluded_tilts, proposed_tilts, reviewed)
        data = self.selection()
        data.update(
            deselected=sorted(set(deselected)),
            excludedTilts={name: sorted({int(i) for i in ids})
                           for name, ids in (excluded_tilts or {}).items() if ids},
            updated=time.strftime('%Y-%m-%dT%H:%M:%S'),
            updatedBy=user)
        if proposed_tilts is not None:
            data['proposedTilts'] = {name: sorted({int(i) for i in ids})
                                     for name, ids in proposed_tilts.items() if ids}
        if reviewed is not None:
            now = time.strftime('%Y-%m-%dT%H:%M:%S')
            data['reviewed'] = {name: data['reviewed'].get(name) or {'by': user, 'at': now}
                                for name in sorted(set(reviewed))}
        if export:
            data['exports'].append(export)
        path = self.selection_file
        os.makedirs(os.path.dirname(path), exist_ok=True)
        # A temporary file per save, so two saves at once cannot mix.  Made
        # by open(), so it gets the folder's permissions (default ACLs) as
        # the file always did; mkstemp would make it private.
        tmp = f'{path}.{os.getpid()}.{uuid.uuid4().hex}.tmp'
        with open(tmp, 'x') as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)
        return data

    # -- the labels of the tomograms -----------------------------------------
    @property
    def labels_file(self):
        return self.join(LABELS_FILE)

    def labels(self):
        """ The labels of the project's tomograms (see LABELS_FILE):
        {tomoName: {'label', 'description', 'by', 'at'}}, only those that
        have one. """
        try:
            with open(self.labels_file) as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        labels = data.get('labels') if isinstance(data, dict) else None
        return {name: {'label': v['label'], 'description': v.get('description') or '',
                       'by': v.get('by'), 'at': v.get('at')}
                for name, v in (labels or {}).items()
                if isinstance(v, dict) and isinstance(v.get('label'), str) and v['label']}

    def save_label(self, name, label, description='', user=None):
        """ Set the label of a tomogram of the session, with its
        description, or remove it (an empty label), stamped with user and
        the time.  Only that tomogram's is changed, so two people labelling
        at once keep each other's; written then renamed, as the selection.
        Returns the labels as stored. """
        label = ' '.join(label.split()) if isinstance(label, str) else None
        description = description.strip() if isinstance(description, str) else None
        if not isinstance(name, str) or label is None or description is None:
            raise ValueError('Invalid label: expected a tomogram name, a label and a description')
        if len(label) > LABEL_MAX_LENGTH or len(description) > LABEL_DESCRIPTION_MAX_LENGTH:
            raise ValueError(f'A label can have up to {LABEL_MAX_LENGTH} characters and its '
                             f'description up to {LABEL_DESCRIPTION_MAX_LENGTH}')
        if name not in {ts.tomoName for ts in self.tilt_series()}:
            raise ValueError(f'No tilt series named {name}')
        labels = self.labels()
        if label:
            labels[name] = {'label': label, 'description': description, 'by': user,
                            'at': time.strftime('%Y-%m-%dT%H:%M:%S')}
        else:
            labels.pop(name, None)
        path = self.labels_file
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f'{path}.{os.getpid()}.{uuid.uuid4().hex}.tmp'
        with open(tmp, 'x') as f:
            json.dump({'labels': labels}, f, indent=2)
        os.replace(tmp, path)
        return labels

    def proposal_inputs(self):
        """ What the page proposes exclusions from, for its selection (saved
        or not): per tilt series with tilts and not still processing, its
        'status', 'nTilts', the movie indices it 'uses' (not dropped by
        processing) and the tilts the curation rule leaves out,
        'proposed' {movie index: [flags]} (TiltSeriesMetrics.
        proposed_exclusions); and 'usableLimit', the fraction of tilts under
        which a tilt series is listed for review (never deselected). """
        series = []
        for ts in self.tilt_series():
            if ts.status == STATUS_RUNNING or not ts.nTilts:
                continue
            used = sorted({int(t[COL_MOVIE_INDEX]) for t in ts.tilts
                           if not t.get('excluded') and t.get(COL_MOVIE_INDEX) is not None})
            series.append({'name': ts.tomoName, 'status': ts.status, 'nTilts': ts.nTilts,
                           'used': used,
                           'proposed': {int(m): flags for m, flags
                                        in ts.proposed_exclusions().items()}})
        return {'series': series,
                'usableLimit': self.thresholds['usableFraction'].get(STATUS_BAD),
                'keptLimit': TiltQualityCuration.Config.tilts_kept_min(self.thresholds)}

    def few_tilts_kept(self, selection=None, inputs=None):
        """ {name: fraction} of the tilt series that would keep fewer than
        the tiltsKept limit of their tilts, once the curation leaves out
        what the rule proposes and what the selection excludes; {} when the
        limit is off.  Deselected tilt series are not listed. """
        limit = TiltQualityCuration.Config.tilts_kept_min(self.thresholds)
        if limit is None:
            return {}
        sel = selection or self.selection()
        out = {}
        for ts in (inputs or self.proposal_inputs())['series']:
            if ts['name'] in sel['deselected']:
                continue
            gone = set(ts['proposed']) | set(sel['excludedTilts'].get(ts['name'], []))
            kept = sum(1 for m in ts['used'] if m not in gone) / ts['nTilts']
            if kept < limit:
                out[ts['name']] = kept
        return out

    def subset_input(self):
        """ What a subset from the dashboard is made of: the tilt series the
        analysis is of ('star', excluding tilts only makes sense before
        alignment) and the tilt series in it ('names'); the page leaves out
        the ones not in it yet.  None while there is no such output. """
        job = self.stages().get('motioncorr')
        star = job.output_star() if job else None
        if not star:
            return None
        return {'star': star, 'names': sorted(self._read_global_star(star))}

    @property
    def pipelineStar(self):
        return self.join('default_pipeline.star')

    # -- jobs --------------------------------------------------------------
    def jobs(self, reload=False):
        """ All jobs of the project, in pipeline order. """
        if self._jobs is None or reload:
            wf = RelionStar.pipeline_to_workflow(self.pipelineStar)
            jobs = []
            for job in wf.jobs():
                j = OtfJob(self, job.id, job['jobtype'], job['status'],
                           alias=job.get('alias'))
                j.outputs = [(o.id, o.get('datatype')) for o in job.outputs]
                j.inputs = [i.id for i in job.inputs if i.id.endswith('.star')]
                jobs.append(j)
            self._jobs = jobs
        return self._jobs

    def analysis_jobs(self):
        """ The tilt analysis jobs of the project, in pipeline order. """
        return [j for j in self.jobs() if j.jobtype == ANALYSIS_JOBTYPE]

    @property
    def analysis_job(self):
        """ The tilt analysis job this dashboard shows. """
        if self._analysisJob is None:
            jobs = self.analysis_jobs()
            if self._analysisId:
                jobs = [j for j in jobs if j.id == self._analysisId
                        or os.path.basename(j.id) == self._analysisId]
                if not jobs:
                    raise Exception(f'No tilt analysis job {self._analysisId} '
                                    f'({ANALYSIS_JOBTYPE}) in this project')
            elif not jobs:
                raise Exception(f'This project has no tilt analysis job ({ANALYSIS_JOBTYPE}) '
                                'yet: the dashboard shows one, run it on the motion '
                                'corrected tilt series')
            self._analysisJob = jobs[-1]
        return self._analysisJob

    def analysis(self, job=None):
        """ Where a tilt analysis is (by default the one shown): {'job',
        'thumbnails' (its folder), 'input' (the tilt series it analyzes)},
        project relative; from its tilt_analysis.star, or its pipeline input
        before it writes it. """
        job = job or self.analysis_job
        rows = _read_cached(self.join(job.id, ANALYSIS_STAR), _read_analysis_row) or {}
        return {'job': job.id,
                'thumbnails': (self.project_path(rows.get('emwThumbnailsFolder'))
                               or os.path.join(job.id, ANALYSIS_THUMBNAILS)),
                'input': (self.project_path(rows.get('emwInputTiltSeries'))
                          or (job.inputs[0] if job.inputs else None))}

    @property
    def selection_file(self):
        return self.join(self.analysis_job.id, SELECTION_FILE)

    @staticmethod
    def _derived(jobs, nodes):
        """ The jobs that read one of nodes (star files), directly or
        through the outputs of other jobs, in pipeline order. """
        nodes, derived = set(nodes), set()
        changed = True
        while changed:
            changed = False
            for job in jobs:
                if id(job) not in derived and nodes & set(job.inputs):
                    derived.add(id(job))
                    nodes |= {name for name, _ in job.outputs}
                    changed = True
        return [j for j in jobs if id(j) in derived]

    def _pick(self, key, options):
        """ The job of a downstream stage to show: the requested one if it
        is an option (NO_JOB for none), else the newest. """
        requested = self._requested.get(key)
        if requested == NO_JOB:
            return None
        if requested:
            for job in options:
                if requested in (job.id, os.path.basename(job.id)):
                    return job
        return options[-1] if options else None

    def _own_stages(self, source):
        """ The stages after motion correction and CTF that the job of the
        analyzed tilt series does itself, {stage: the job with its star of
        that stage}: both for Warp OTF and the AreTomo3 pipeline
        (MULTI_STAGE_STARS), the alignment for an alignment job.  A stage
        such a job ended without writing (AreTomo3 without reconstruction)
        is not its: until it ends, it may still write it. """
        own = OrderedDict()
        if stars := MULTI_STAGE_STARS.get(source.jobtype):
            registered = {name for name, _ in source.outputs}
            for key, name in stars.items():
                rel = os.path.join(source.id, name)
                if (source.running or source.failed or rel in registered
                        or os.path.exists(self.join(rel))):
                    own[key] = source.with_star(rel)
        elif source.jobtype in STAGES['align']['jobtypes']:
            own['align'] = source.with_star(
                os.path.join(source.id, JOB_OUTPUT_STAR[source.jobtype]))
        return own

    def stages(self, reload=False):
        """ Map stage key -> the job that produced it, as the tilt
        analysis sees the session.

        Motion correction and CTF are the job that wrote the tilt series the
        analysis is of; the import, the one that job's input comes from.
        Alignment and reconstruction are the jobs derived from those tilt
        series (the reconstruction from the alignment shown): the requested
        ones, by default the newest, see downstream().  When that job also
        aligned them (Warp OTF, the AreTomo3 pipeline, or an alignment job
        whose aligned tilt series are analyzed), it is the alignment, and
        its tomograms are among the reconstructions when it made them, see
        _own_stages().  Returns an OrderedDict following STAGES, with None
        for stages that have no job yet.
        """
        if self._stages is None or reload:
            stages = OrderedDict((key, None) for key in STAGES)
            jobs = self.jobs(reload=reload)
            downstream = {'align': [], 'tomogram': []}
            star = self.analysis()['input']
            source = next((j for j in jobs if star and star.startswith(j.id.rstrip('/') + '/')), None)
            if source is not None:
                stages['motioncorr'] = stages['ctf'] = source.with_star(star)
                # The import the source job's input comes from (through
                # other jobs, for an alignment job), else the latest one
                imports = [j for j in jobs if j.jobtype in STAGES['import']['jobtypes']]
                stages['import'] = next(
                    (j for j in reversed(imports)
                     if any(d.id == source.id for d in
                            self._derived(jobs, [name for name, _ in j.outputs]))),
                    imports[-1] if imports else None)
                own = self._own_stages(source)
                if 'align' in own:
                    downstream['align'] = [own['align']]
                else:
                    downstream['align'] = [j for j in self._derived(jobs, [star])
                                           if j.jobtype in STAGES['align']['jobtypes']]
                stages['align'] = self._pick('align', downstream['align'])
                if 'tomogram' in own:
                    downstream['tomogram'].append(own['tomogram'])
                if stages['align'] is not None:
                    # Its star too: the outputs of a job still running may
                    # not be in the pipeline yet
                    alignOutputs = ([name for name, _ in stages['align'].outputs]
                                    + [stages['align'].output_star()])
                    downstream['tomogram'] += [
                        j for j in self._derived(jobs, alignOutputs)
                        if j.jobtype in STAGES['tomogram']['jobtypes']]
                stages['tomogram'] = self._pick('tomogram', downstream['tomogram'])
            self._downstream = downstream
            self._stages = stages
        return self._stages

    def downstream(self):
        """ The alignment and reconstruction jobs the dashboard can show:
        {stage: {'options': [{'id', 'alias', 'status', 'jobType', 'star'}],
        newest last, 'selected': the id shown or None, 'requested': what was
        asked for or None (the newest)}}.  Only jobs derived from the tilt
        series of the analysis (reconstructions, from the alignment shown). """
        stages = self.stages()
        out = {}
        for key in ('align', 'tomogram'):
            job = stages.get(key)
            out[key] = {
                'label': STAGES[key]['label'],
                'options': [{'id': j.id, 'alias': j.alias, 'status': j.status,
                             'jobType': j.jobtype, 'star': j.output_star()}
                            for j in self._downstream[key]],
                'selected': job.id if job else None,
                'requested': self._requested.get(key),
            }
        return out

    # -- reading the star files -------------------------------------------
    def _read_global(self, job):
        """ Read a job's global tilt series star file.

        Returns {tomoName: cells} keyed by rlnTomoName, or {} if the job has
        not produced its output yet.
        """
        if job is None:
            return {}
        return self._read_global_star(job.output_star())

    def _read_global_star(self, star_rel):
        """ Read a global tilt series star file, keyed by rlnTomoName. """
        if not star_rel:
            return {}
        return _read_cached(self.join(star_rel), self._parse_global) or {}

    @staticmethod
    def _parse_global(star_path):
        rows = {}
        with StarFile(star_path) as sf:
            names = sf.getTableNames()
            # Relion 5 writes the global table as 'global'; be tolerant.
            table = 'global' if 'global' in names else (names[0] if names else None)
            if table is None:
                return {}
            for row in sf.iterTable(table, guessType=False):
                cells = row._asdict()
                name = cells.get(COL_TOMO_NAME)
                if name:
                    rows[name] = cells
        return rows

    def _read_inputs(self, job):
        """ Names of the tilt series a job was given, or None when the
        pipeline does not record its input. """
        if job is None or not job.inputs:
            return None
        names = set()
        for rel in job.inputs:
            names.update(self._read_global_star(rel))
        return names or None

    def _read_failed(self, job):
        """ Read a job's failed_tilt_series.star, keyed by rlnTomoName. """
        if job is None:
            return {}
        return self._read_global_star(job.failed_star())

    def _read_tilts(self, star_rel):
        """ Read a per-tilt-series star file into a list of per-tilt dicts. """
        if not star_rel:
            return []
        tilts = _read_cached(self.join(star_rel), self._parse_tilts) or []
        # Copies: merging the stages changes them
        return [dict(t) for t in tilts]

    @staticmethod
    def _parse_tilts(star_path):
        wanted = ([COL_TILT_ANGLE, COL_PRE_EXPOSURE, COL_MICROGRAPH, COL_MOVIE_INDEX]
                  + MOTION_COLS + CTF_COLS + ALIGN_COLS)
        tilts = []
        with StarFile(star_path) as sf:
            names = sf.getTableNames()
            if not names:
                return []
            # Per-series files use the tomo name as table name.
            table = names[0]
            for i, row in enumerate(sf.iterTable(table, guessType=False)):
                cells = row._asdict()
                t = {'index': i, 'excluded': False}
                for col in (COL_MICROGRAPH, COL_POWER_SPECTRUM, COL_MOVIE_NAME):
                    if path := cells.get(col):
                        t[col] = path
                for col in wanted:
                    if col == COL_MICROGRAPH:
                        continue
                    val = _float(cells, col)
                    if val is not None:
                        t[col] = val
                tilts.append(t)
        return tilts

    @staticmethod
    def _tilt_key(tilt):
        """ What identifies a tilt across stages: its movie index, which
        is also what a subset job excludes tilts by. """
        if (movie := tilt.get(COL_MOVIE_INDEX)) is not None:
            return movie
        return os.path.basename(tilt.get(COL_MOVIE_NAME, ''))

    def _merge_tilts(self, ts, tilts, stage):
        """ Fold one stage's tilts into ts.tilts.  A RELION 5 tilt series
        star accumulates columns from stage to stage, so later values win.
        A tilt the stage no longer lists was dropped by it (deselected or
        disabled in Warp, for instance): it is kept, marked excluded with
        the stage that dropped it and the values of the last stage that had
        it, so the dashboard can show what was lost and where. """
        ts.tiltCounts[stage] = len(tilts)
        if not ts.tilts:
            ts.tilts = tilts
            return
        # In this stage's order, as before, with the dropped tilts after
        known = {self._tilt_key(t): t for t in ts.tilts}
        merged = []
        for t in tilts:
            if (old := known.pop(self._tilt_key(t), None)) is not None:
                old.update(t)
                old.pop('droppedAt', None)
                t = old
            merged.append(t)
        for t in known.values():
            if not t.get('excluded'):
                t['excluded'], t['droppedAt'] = True, stage
        ts.tilts = merged + list(known.values())

    @staticmethod
    def _set_acq_order(tilts):
        """ Acquisition order from pre-exposure when available; dose
        symmetric schemes are not sorted by tilt angle. """
        if any(COL_PRE_EXPOSURE in t for t in tilts):
            order = sorted(range(len(tilts)),
                           key=lambda i: tilts[i].get(COL_PRE_EXPOSURE, 0))
            for rank, i in enumerate(order):
                tilts[i]['acqOrder'] = rank

    # -- tilt series -------------------------------------------------------
    def tilt_series(self, reload=False):
        """ Build the metrics of every tilt series known to the project.

        Later stages overwrite the per-tilt values of earlier ones, because a
        RELION 5 tilt series star file accumulates columns as it goes through
        the pipeline; tilts a later stage dropped are kept, marked excluded
        (see _merge_tilts).

        Only series sent to processing are returned: one that was imported
        but left out of motion correction (by a subset job, for instance)
        has nothing to show and is only counted, see queued().
        """
        if self._ts is not None and not reload:
            return self._ts

        stages = self.stages(reload=reload)
        series = OrderedDict()
        tilt_stars = {}     # name -> [(stage, its tilt series star)]
        self._queued = None
        prev_key = None

        for key in STAGES:
            job = stages.get(key)
            if job is None:
                continue
            globals_ = self._read_global(job)

            for name, cells in globals_.items():
                ts = series.get(name)
                if ts is None:
                    ts = series[name] = TiltSeriesMetrics(name)

                ts.stage = key
                ts.stagesSeen.add(key)
                ts.tiltSeriesStar = self.project_path(cells.get(COL_TS_STAR)) or ts.tiltSeriesStar
                ts.pixelSize = _float(cells, COL_PIXEL_SIZE) or ts.pixelSize
                ts.tsPixelSize = _float(cells, COL_TS_PIXEL_SIZE) or ts.tsPixelSize
                ts.tomoBinning = _float(cells, COL_TOMO_BINNING) or ts.tomoBinning
                if stack := cells.get(COL_ALIGNED_STACK):
                    ts.alignedStack = self.project_path(stack)
                tomo = (cells.get(COL_TOMOGRAM)
                        or cells.get(COL_TOMOGRAM_DENOISED))
                if tomo:
                    ts.tomogram = self.project_path(tomo)
                tilt_stars.setdefault(name, []).append((key, ts.tiltSeriesStar))

            # Tilt series this stage could not process.  emwrap lists them
            # explicitly, so a failure is recorded rather than inferred, and
            # "the job broke on this one" stays distinct from "the data is
            # poor".  The file is not removed when a job continues in its
            # folder, so a series in the output after all is not failed.
            # A failure after motion correction and CTF (an optional stage)
            # marks the series failed too, but its data is still judged and
            # shown, and it can still be curated (see TiltSeriesMetrics.
            # _classify); only series with that data are concerned.
            optional = key in OPTIONAL_STAGES
            for name, cells in self._read_failed(job).items():
                if name in globals_:
                    continue
                if optional:
                    if (ts := series.get(name)) is not None and ts.status is None:
                        ts.status, ts.failedAt = STATUS_FAILED, key
                    continue
                ts = series.get(name) or series.setdefault(
                    name, TiltSeriesMetrics(name))
                ts.status = STATUS_FAILED
                ts.failedAt = key
                ts.stage = ts.stage or key

            # A job that died or is still going only concerns the series
            # waiting for it: those in its input it has not written out yet.
            # On the fly jobs run for the whole session, so marking its
            # output as running would hide every series until acquisition
            # ends.  A running optional stage is only noted per series
            # (pending), never as their status: it does not block curation.
            inputs = (self._read_inputs(job)
                      if key == 'motioncorr' or job.failed or job.running else None)
            if key == 'motioncorr':
                self._queued = inputs
            if (job.failed or job.running) and prev_key is not None:
                for ts in series.values():
                    if (ts.stage == prev_key
                            and (inputs is None or ts.tomoName in inputs)):
                        if ts.status is not None:
                            continue
                        if job.failed:
                            ts.status, ts.failedAt = STATUS_FAILED, key
                        elif optional:
                            ts.pending.add(key)
                        else:
                            ts.status, ts.stage = STATUS_RUNNING, key
            prev_key = key

        # Imported only, and not waiting for a running job: there is no
        # processed data to judge, so the series is not listed at all.
        self._ts = [ts for ts in series.values()
                    if ts.stagesSeen - {'import'}
                    or ts.status in (STATUS_RUNNING, STATUS_FAILED)]
        for ts in self._ts:
            # Processed, so imported: also when its movies came from
            # another import job, joined with the one of the import stage
            if ts.stagesSeen:
                ts.stagesSeen.add('import')
            self._read_ts_tilts(ts, tilt_stars.get(ts.tomoName, []))
            self._set_acq_order(ts.tilts)
            ts.summarize(self.thresholds)
        return self._ts

    def _read_ts_tilts(self, ts, stars):
        """ Merge the tilts of each stage, in order.  A stage that lists the
        same file as the one before (motion correction and CTF are one job,
        the tomogram stage points at the alignment files) adds nothing but
        its count. """
        last = None
        for key, star in stars:
            if last and star == last[1]:
                ts.tiltCounts[key] = ts.tiltCounts[last[0]]
                continue
            tilts = self._read_tilts(star)
            if tilts:
                self._merge_tilts(ts, tilts, key)
                last = (key, star)
        self._read_ctf_correlations(ts, [star for _, star in stars if star])
        self._read_image_qc(ts)

    def _read_image_qc(self, ts):
        """ The image content measures of each tilt, from the json the tilt
        analysis writes beside the tilt jpegs, matched by micrograph name:
        raw in t['imageQc'] for the rule, the match ones also as strip
        columns. """
        path = self.join(self._image_qc_json(ts))
        data = _read_cached(path, _read_json)
        if not isinstance(data, dict):
            return
        rows = {r['name']: r for r in data.get('tilts') or []
                if isinstance(r, dict) and r.get('name')}
        if not rows:
            return
        for t in ts.tilts:
            if (r := rows.get(self._tilt_name(t))) is None:
                continue
            t[COL_IMAGE_QC] = {k: r.get(k) for k in TiltQualityCuration.MEASURES}
            for col in (COL_MATCH_PEAK, COL_MATCH_NCC, COL_FIELD_SHIFT):
                t[col] = r.get(col)

    def _image_qc_json(self, ts):
        return TiltQualityCuration.json_path(self.analysis()['thumbnails'], ts.tomoName)

    @staticmethod
    def _tilt_name(tilt):
        """ How the json of a tilt series (TiltQualityCuration) names a
        tilt: the base name of its micrograph, with its number when it is
        an image of a stack (AreTomo3, 'N@stack'). """
        return TiltQualityCuration.tilt_name(tilt.get(COL_MICROGRAPH) or '')

    def _read_ctf_correlations(self, ts, stars):
        """ The CTF profile correlation of each tilt.

        The json of the tilt series (TiltQualityCuration.CTF_CORRELATIONS)
        has them all.  One written before it kept them lacks them: they are
        then read from the _ctf.json of each tilt, which the tilt analysis
        writes beside its CTF fit view, and stored in the series json, so
        that is done once.  Read so, they are kept until the series' star
        files or its json change, rather than checking every file on each
        refresh. """
        qc_rel = self._image_qc_json(ts)
        qc_path = self.join(qc_rel)
        qc = _read_cached(qc_path, _read_json)
        stored = qc.get(TiltQualityCuration.CTF_CORRELATIONS) if isinstance(qc, dict) else None
        if isinstance(stored, dict):
            for t in ts.tilts:
                if (c := stored.get(self._tilt_name(t))) is not None:
                    t[COL_CTF_CORRELATION] = float(c)
            return

        # The files the values depend on, None for one missing: it may be
        # written later, which changes the key
        stamps = []
        for p in dict.fromkeys([s for s in stars if s] + [qc_rel]):
            try:
                stamps.append((p, os.stat(self.join(p)).st_mtime_ns))
            except OSError:
                stamps.append((p, None))
        stamps = tuple(stamps)
        key = (self.path, self.analysis_job.id, ts.tomoName, stamps)
        values = _CORR_CACHE.get(key)
        if values is None:
            values, by_name = {}, {}
            for t in ts.tilts:
                if not t.get(COL_POWER_SPECTRUM):
                    continue
                prof = self.tilt_thumbnail(t, 'ctf')
                data = (_read_cached(self.join(prof['path']), _read_json) if prof else None) or {}
                c = data.get('correlation')
                values[self._tilt_key(t)] = None if c is None else float(c)
                if name := self._tilt_name(t):
                    by_name[name] = values[self._tilt_key(t)]
            settled = all(m is None or time.time() - m / 1e9 > _STAR_SETTLE_SECONDS
                          for _, m in stamps)
            if settled:
                if len(_CORR_CACHE) >= _STAR_CACHE_MAX:
                    _CORR_CACHE.clear()
                _CORR_CACHE[key] = values
                # The series json is written after the tilts' _ctf.json:
                # once it is there, so are they
                if isinstance(qc, dict):
                    self._store_ctf_correlations(qc_path, by_name)
        for t in ts.tilts:
            if (c := values.get(self._tilt_key(t))) is not None:
                t[COL_CTF_CORRELATION] = c

    @staticmethod
    def _store_ctf_correlations(qc_path, by_name):
        """ Add the correlations to the json of a tilt series that lacks
        them (written before it kept them), once: a failure, as a project
        the server cannot write to, is not tried again for that file. """
        try:
            stamp = (qc_path, os.stat(qc_path).st_mtime_ns)
        except OSError:
            return
        if stamp in _CORR_STORE_FAILED:
            return
        try:
            TiltQualityCuration.add_ctf_correlations(qc_path, by_name)
        except Exception as e:
            logger.warning('Could not store the CTF correlations in %s: %s', qc_path, e)
            _CORR_STORE_FAILED.add(stamp)

    def queued(self):
        """ How many tilt series were sent to processing: the input of the
        motion correction job, the whole import when no subset was made. """
        self.tilt_series()
        if self._queued is not None:
            return len(self._queued)
        return len(self._read_global(self.stages().get('import')))

    # -- session level -----------------------------------------------------
    def summary(self, reload=False):
        """ Counters, per-stage progress and the session state. """
        stages = self.stages(reload=reload)
        ts_list = self.tilt_series(reload=reload)

        # Those of the import job of the stage, and the processed ones that
        # another import job brought (several imports joined)
        imported = self._read_global(stages.get('import'))
        n_imported = len(set(imported) | {t.tomoName for t in ts_list})
        n_queued = self.queued() or n_imported

        stage_counts = []
        for key, spec in STAGES.items():
            job = stages.get(key)
            done = 0
            if job is not None:
                # Counted from the stage output listing the series, not from
                # whether a metric came back with values: emwrap writes some
                # metrics as placeholder zeros, and a stage that ran is done
                # whether or not it measured anything.
                if key == 'import':
                    done = n_imported   # including those not listed
                elif key == 'tomogram':
                    done = sum(1 for t in ts_list if t.tomogram)
                elif key == 'align':
                    done = sum(1 for t in ts_list
                               if t.alignedStack and t.alignedStack != 'None')
                else:
                    done = sum(1 for t in ts_list if key in t.stagesSeen)
            stage_counts.append({
                'key': key,
                'failed': sum(1 for t in ts_list if t.failedAt == key),
                'label': spec['label'],
                'jobId': job.id if job else None,
                'jobType': job.jobtype if job else None,
                'jobStatus': job.status if job else None,
                'done': done,
                'total': n_imported if key == 'import' else n_queued,
                # How many the stage's job was given, when the pipeline says:
                # fewer than the total when it runs on a subset
                'received': (len(inputs) if key != 'import' and job is not None
                             and (inputs := self._read_inputs(job)) is not None else None),
            })

        by_status = {}
        for t in ts_list:
            by_status[t.status] = by_status.get(t.status, 0) + 1

        not_reported = sorted(set(
            name for t in ts_list for name in getattr(t, 'notReported', [])))

        # The tilt axis should agree between tilt series; a spread points at
        # stage wear or holder calibration rather than at one sample.  Series
        # whose data is judged count, failed after CTF included (quality).
        # The tilt axis check is apart: the page may not show the tilt axis
        warnings, axis_warning = [], None
        axes = _clean([t.tiltAxis['mean'] for t in ts_list if t.quality])
        axis_std = _std(axes) if len(axes) > 1 else None
        axis_limit = self.thresholds['tiltAxisSessionStd']
        if axis_std is not None and axis_limit is not None and axis_std > axis_limit:
            axis_warning = (
                f'The refined tilt axis varies by {axis_std:.2f}° between tilt '
                f'series, above the limit of {axis_limit:.1f}°: check the stage '
                f'and the holder calibration.')

        return {
            'warnings': warnings,
            'tiltAxisWarning': axis_warning,
            'tiltAxisSessionStd': axis_std,
            'path': self.path,
            'nImported': n_imported,
            'nQueued': n_queued,
            'notReported': not_reported,
            'nProcessed': sum(1 for t in ts_list if t.tomogram),
            'byStatus': by_status,
            'nNeedALook': sum(by_status.get(s, 0) for s in STATUSES_NEED_REVIEW),
            'stages': stage_counts,
            'lastImport': self._last_import_mtime(),
        }

    def _last_import_mtime(self):
        """ mtime of the most recent import output (its star files), used
        to tell acquiring from idle from stalled. """
        job = self.stages().get('import')
        if job is None:
            return None
        mtimes = []
        for name, _ in job.outputs:
            p = self.join(name)
            if os.path.exists(p):
                mtimes.append(os.path.getmtime(p))
        for pattern in ('*.star', '*.tomostar'):
            for p in glob(os.path.join(job.path, pattern)):
                mtimes.append(os.path.getmtime(p))
        return max(mtimes) if mtimes else None

    def json(self, with_tilts=False):
        return {
            'summary': self.summary(),
            'tiltSeries': [t.json(with_tilts=with_tilts)
                           for t in self.tilt_series()],
        }


# --------------------------------------------------------------------------
# CLI, for checking a real project without the web app
# --------------------------------------------------------------------------
def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('project', help='Path to the RELION 5 project folder')
    p.add_argument('--analysis', metavar='JOB_ID',
                   help='The tilt analysis job to show (default: the latest)')
    p.add_argument('--json', action='store_true', help='Dump everything as JSON')
    p.add_argument('--tilts', metavar='TOMO_NAME',
                   help='Print the per-tilt table of one tilt series')
    args = p.parse_args()

    session = OtfSession(args.project, analysis_job=args.analysis)

    if args.json:
        print(json.dumps(session.json(with_tilts=True), indent=2))
        return

    print(f'Project: {session.path}')
    print(f'Tilt analysis: {session.analysis_job.id}\n')
    print('Jobs found:')
    for key, job in session.stages().items():
        label = STAGES[key]['label']
        if job is None:
            print(f'  {label:<30} -- not found --')
        else:
            print(f'  {label:<30} {job.id:<20} {job.jobtype:<20} {job.status}')

    s = session.summary()
    print(f'\nImported: {s["nImported"]}   reconstructed: {s["nProcessed"]}'
          f'   needs review: {s["nNeedALook"]}')
    print('\nStage progress:')
    for st in s['stages']:
        print(f'  {st["label"]:<30} {st["done"]:>5} / {st["total"]}')

    ts_list = session.tilt_series()
    if args.tilts:
        ts = next((t for t in ts_list if t.tomoName == args.tilts), None)
        if ts is None:
            print(f'\nNo tilt series named {args.tilts}')
            return
        print(f'\nPer-tilt values for {ts.tomoName}:')
        hdr = ('angle', 'dose', 'motion', 'defU', 'ctfRes')
        print('  ' + ''.join(f'{h:>10}' for h in hdr))
        for t in sorted(ts.tilts, key=lambda x: x.get(COL_TILT_ANGLE, 0)):
            vals = (
                (t.get(COL_TILT_ANGLE), False),
                (t.get(COL_PRE_EXPOSURE), False),
                (t.get('rlnAccumMotionTotal'), ts.motion.get('notReported')),
                (t.get('rlnDefocusU'), False),
                (t.get('rlnCtfMaxResolution'), ts.ctfRes.get('notReported')),
            )
            cells = []
            for v, unreported in vals:
                if unreported:
                    cells.append(f'{"n/a":>10}')
                elif isinstance(v, float):
                    cells.append(f'{v:>10.2f}')
                else:
                    cells.append(f'{"-":>10}')
            print('  ' + ''.join(cells))
        return

    if s['notReported']:
        print('\nNot measured by this pipeline (written as placeholder '
              'zeros, shown as n/a):')
        for name in s['notReported']:
            print(f'  {name}')

    print(f'\nTilt series ({len(ts_list)}):')
    print(f'  {"name":<24}{"status":<10}{"used":>8}{"motion":>10}'
          f'{"defocus":>10}{"ctfRes":>9}{"stage":>12}')
    for t in ts_list:
        def f(v, fmt='{:.2f}'):
            if isinstance(v, float):
                return fmt.format(v)
            return 'n/a' if v is None else '-'
        print(f'  {t.tomoName:<24}{str(t.status):<10}'
              f'{t.nUsed:>4}/{t.nTilts:<3}'
              f'{f(t.motion["mean"]):>10}'
              f'{f((t.defocus["median"] or 0) / 1e4 or None):>10}'
              f'{f(t.ctfRes["mean"]):>9}'
              f'{str(t.stage):>12}')
        for r in t.reasons:
            print(f'      - {r}')


if __name__ == '__main__':
    try:
        main()
    except BrokenPipeError:
        # Piping into head closes stdout early; that is not an error.
        try:
            sys.stdout.close()
        finally:
            os._exit(0)
