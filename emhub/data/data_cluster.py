# **************************************************************************
# *
# * Authors:     J.M. De la Rosa Trevin (delarosatrevin@gmail.com)
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# * This program is distributed in the hope that it will be useful,
# * but WITHOUT ANY WARRANTY; without even the implied warranty of
# * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# * GNU General Public License for more details.
# *
# **************************************************************************
"""
Database with the history of the cluster usage, for statistics and reports.

It is a separate SQLite file next to the main database (as the logs one),
filled by periodic snapshots of the cluster data (cluster_snapshot.py):
 - ClusterSample: one per snapshot of a cluster, with the time of its data
   and the seconds it accounts for (core-hours = cores * seconds / 3600),
   and its 'source': 'snapshot' (cluster_snapshot.py) or 'lsb.acct'
   (rebuilt from the LSF accounting logs by cluster_backfill.py).
 - ClusterUsage: per sample, queue and account: running and pending jobs,
   cores and GPUs in use, and the lab of the account at that time.
 - ClusterCapacity: per sample and layout group: nodes (and down ones),
   cores and GPUs available and in use, jobs.
"""

import datetime as dt

from sqlalchemy import (Column, Integer, String, ForeignKey, Index, func,
                        text)
from sqlalchemy.orm import relationship
from sqlalchemy_utc import UtcDateTime

from .data_db import DbManager


def _utc_hour(text):
    """ UTC datetime of an 'YYYY-MM-DD HH' hour key. """
    return dt.datetime.strptime(text, '%Y-%m-%d %H').replace(
        tzinfo=dt.timezone.utc)


def cluster_db_path(dbPath):
    """ Path of the cluster usage database next to the main one. """
    return dbPath.replace('.sqlite', '-cluster.sqlite')


class DataCluster(DbManager):
    """ Store and query the snapshots of the cluster usage. """

    def __init__(self, dbPath, cleanDb=False):
        self.init_db(dbPath, cleanDb=cleanDb)
        self._migrate()

    def _migrate(self):
        """ Add the columns missing in files created by older versions. """
        conn = self._db_session.connection()
        cols = [r[1] for r in conn.execute(
            text("PRAGMA table_info(cluster_samples)"))]
        if cols and 'source' not in cols:
            conn.execute(text("ALTER TABLE cluster_samples ADD COLUMN "
                              "source VARCHAR(16) DEFAULT 'snapshot'"))
            conn.execute(text("UPDATE cluster_samples SET source = 'snapshot' "
                              "WHERE source IS NULL"))
        self.commit()

    def _create_models(self):
        """ Function called from the init_db method. """
        Base = self.Base

        class ClusterSample(Base):
            __tablename__ = 'cluster_samples'

            id = Column(Integer, primary_key=True)
            # Name of the cluster in config:queues (e.g. cryoem_LSF)
            cluster = Column(String(64), nullable=False)
            # When the snapshot was taken
            timestamp = Column(UtcDateTime, nullable=False)
            # Modification time of the newest data file
            data_time = Column(UtcDateTime, nullable=False)
            # Seconds of usage this sample accounts for
            seconds = Column(Integer, nullable=False)
            # Where the data comes from: 'snapshot' (the live collector)
            # or 'lsb.acct' (rebuilt from the LSF accounting logs)
            source = Column(String(16), default='snapshot')

            usage = relationship('ClusterUsage', back_populates='sample',
                                 cascade='all, delete-orphan')
            capacity = relationship('ClusterCapacity', back_populates='sample',
                                    cascade='all, delete-orphan')

            __table_args__ = (Index('ix_cluster_samples_time',
                                    'cluster', 'data_time'),)

        class ClusterUsage(Base):
            __tablename__ = 'cluster_usage'

            id = Column(Integer, primary_key=True)
            sample_id = Column(Integer, ForeignKey('cluster_samples.id'),
                               nullable=False, index=True)
            group = Column(String(64), nullable=False)
            queue = Column(String(64), nullable=False)
            account = Column(String(64), nullable=False)
            lab = Column(String(128), nullable=False)
            jobs = Column(Integer, default=0)
            # None when the cluster data does not report pending jobs
            pending = Column(Integer, nullable=True)
            cores = Column(Integer, default=0)
            gpus = Column(Integer, default=0)

            sample = relationship('ClusterSample', back_populates='usage')

        class ClusterCapacity(Base):
            __tablename__ = 'cluster_capacity'

            id = Column(Integer, primary_key=True)
            sample_id = Column(Integer, ForeignKey('cluster_samples.id'),
                               nullable=False, index=True)
            group = Column(String(64), nullable=False)
            nodes = Column(Integer, default=0)
            nodes_down = Column(Integer, default=0)
            cores_total = Column(Integer, default=0)
            cores_used = Column(Integer, default=0)
            gpus_total = Column(Integer, default=0)
            gpus_used = Column(Integer, default=0)
            jobs = Column(Integer, default=0)
            pending = Column(Integer, nullable=True)

            sample = relationship('ClusterSample', back_populates='capacity')

        self.ClusterSample = ClusterSample
        self.ClusterUsage = ClusterUsage
        self.ClusterCapacity = ClusterCapacity

    # ------------------------------ Samples ----------------------------------
    def last_sample(self, cluster):
        S = self.ClusterSample
        return (self._db_session.query(S).filter(S.cluster == cluster)
                .order_by(S.data_time.desc()).first())

    def add_sample(self, cluster, data_time, seconds, usage, capacity,
                   timestamp=None, source='snapshot', commit=True):
        """ Store one snapshot. 'usage' and 'capacity' are lists of dicts
        with the columns of ClusterUsage and ClusterCapacity.
        With commit=False, call commit() after adding many samples. """
        sample = self.ClusterSample(
            cluster=cluster, timestamp=timestamp or self.now(),
            data_time=data_time, seconds=int(seconds), source=source)
        sample.usage = [self.ClusterUsage(**u) for u in usage]
        sample.capacity = [self.ClusterCapacity(**c) for c in capacity]
        self._db_session.add(sample)
        if commit:
            self.commit()
        return sample

    def get_samples(self, cluster=None, start=None, end=None, source=None):
        """ Samples (oldest first) whose data time is in [start, end). """
        S = self.ClusterSample
        query = self._db_session.query(S)
        if cluster:
            query = query.filter(S.cluster == cluster)
        if source:
            query = query.filter(S.source == source)
        if start:
            query = query.filter(S.data_time >= start)
        if end:
            query = query.filter(S.data_time < end)
        return query.order_by(S.data_time).all()

    def clusters(self):
        """ Names of the clusters with samples. """
        S = self.ClusterSample
        return [r[0] for r in self._db_session.query(S.cluster).distinct()
                .order_by(S.cluster)]

    def sample_range(self, cluster):
        """ (first data time, last data time, number of samples). """
        S = self.ClusterSample
        return self._db_session.query(
            func.min(S.data_time), func.max(S.data_time), func.count(S.id)
        ).filter(S.cluster == cluster).one()

    # ---------------------------- Per hour -----------------------------------
    # Hour (UTC, 'YYYY-MM-DD HH') of the data of the samples, to group them
    # in the local days, months or years of the reports
    def _hour(self):
        return func.strftime('%Y-%m-%d %H', self.ClusterSample.data_time)

    def usage_by_hour(self, cluster=None, start=None, end=None,
                      by=('lab', 'group')):
        """ Usage per UTC hour and 'by' columns of ClusterUsage.

        Returns: list of dicts with 'hour' (UTC datetime), the 'by' columns
            and 'cores', 'gpus', 'jobs', 'pending' in seconds (e.g.
            core-seconds) of the samples of that hour.
        """
        S, U = self.ClusterSample, self.ClusterUsage
        keys = (by,) if isinstance(by, str) else tuple(by)
        cols = [getattr(U, k) for k in keys]
        hour = self._hour()
        query = self._db_session.query(
            hour, *cols,
            func.sum(U.cores * S.seconds), func.sum(U.gpus * S.seconds),
            func.sum(U.jobs * S.seconds),
            func.sum(func.coalesce(U.pending, 0) * S.seconds)
        ).join(S, U.sample_id == S.id)
        query = self._filter(query, cluster, start, end).group_by(hour, *cols)
        n = len(keys)
        rows = []
        for r in query.all():
            row = {'hour': _utc_hour(r[0])}
            row.update(zip(keys, r[1:n + 1]))
            row.update(zip(['cores', 'gpus', 'jobs', 'pending'],
                           [v or 0 for v in r[n + 1:]]))
            rows.append(row)
        return rows

    def capacity_by_hour(self, cluster=None, start=None, end=None):
        """ Capacity per UTC hour and group, in seconds (e.g. available
        core-seconds in 'cores_total'), with 'seconds' of the samples. """
        S, C = self.ClusterSample, self.ClusterCapacity
        names = ['cores_total', 'cores_used', 'gpus_total', 'gpus_used',
                 'nodes', 'nodes_down', 'pending']
        hour = self._hour()
        query = self._db_session.query(
            hour, C.group, func.sum(S.seconds),
            *[func.sum(func.coalesce(getattr(C, k), 0) * S.seconds)
              for k in names]
        ).join(S, C.sample_id == S.id)
        query = self._filter(query, cluster, start, end).group_by(hour, C.group)
        rows = []
        for r in query.all():
            row = {'hour': _utc_hour(r[0]), 'group': r[1], 'seconds': r[2] or 0}
            row.update(zip(names, [v or 0 for v in r[3:]]))
            rows.append(row)
        return rows

    def seconds_by_hour(self, cluster=None, start=None, end=None):
        """ Seconds accounted by the samples per UTC hour: {hour: seconds} """
        S = self.ClusterSample
        hour = self._hour()
        query = self._filter(
            self._db_session.query(hour, func.sum(S.seconds)),
            cluster, start, end).group_by(hour)
        return {_utc_hour(h): s or 0 for h, s in query.all()}

    # ------------------------------ Totals -----------------------------------
    def _filter(self, query, cluster, start, end):
        S = self.ClusterSample
        if cluster:
            query = query.filter(S.cluster == cluster)
        if start:
            query = query.filter(S.data_time >= start)
        if end:
            query = query.filter(S.data_time < end)
        return query

    def total_hours(self, cluster=None, start=None, end=None):
        """ Hours accounted by the samples in the period. """
        S = self.ClusterSample
        query = self._filter(self._db_session.query(func.sum(S.seconds)),
                             cluster, start, end)
        return (query.scalar() or 0) / 3600

    def usage_totals(self, cluster=None, start=None, end=None, by='lab'):
        """ Core-hours and GPU-hours in a period, by 'lab', 'account',
        'group', 'queue' or a tuple of them, e.g. ('lab', 'group').
        Also the average running and pending jobs at a time.

        Returns: list of dicts sorted by GPU-hours, then core-hours.
        """
        S, U = self.ClusterSample, self.ClusterUsage
        keys = (by,) if isinstance(by, str) else tuple(by)
        cols = [getattr(U, k) for k in keys]
        query = self._db_session.query(
            *cols,
            func.sum(U.cores * S.seconds), func.sum(U.gpus * S.seconds),
            func.sum(U.jobs * S.seconds),
            func.sum(func.coalesce(U.pending, 0) * S.seconds)
        ).join(S, U.sample_id == S.id)
        query = self._filter(query, cluster, start, end).group_by(*cols)

        allHours = self.total_hours(cluster, start, end)
        rows = []
        for r in query.all():
            n = len(keys)
            cores, gpus, jobs, pending = [(v or 0) / 3600 for v in r[n:]]
            row = dict(zip(keys, r[:n]))
            row.update({
                'core_hours': round(cores, 2),
                'gpu_hours': round(gpus, 2),
                # Average jobs running / pending at a time in the period
                'jobs_avg': round(jobs / allHours, 2) if allHours else 0,
                'pending_avg': round(pending / allHours, 2) if allHours else 0
            })
            rows.append(row)
        rows.sort(key=lambda r: (r['gpu_hours'], r['core_hours']),
                  reverse=True)
        return rows

    def capacity_totals(self, cluster=None, start=None, end=None):
        """ Available and used core-hours and GPU-hours per group, and the
        percentage used. """
        S, C = self.ClusterSample, self.ClusterCapacity
        names = ['cores_total', 'cores_used', 'gpus_total', 'gpus_used']
        query = self._db_session.query(
            C.group, *[func.sum(getattr(C, k) * S.seconds) for k in names]
        ).join(S, C.sample_id == S.id)
        query = self._filter(query, cluster, start, end).group_by(C.group)

        rows = []
        for r in query.all():
            row = {'group': r[0]}
            values = dict(zip(names, [(v or 0) / 3600 for v in r[1:]]))
            for k, v in values.items():
                row[k.replace('_total', '_hours_total')
                     .replace('_used', '_hours_used')] = round(v, 2)
            for res in ['cores', 'gpus']:
                total = values[f'{res}_total']
                row[f'{res}_pct'] = (round(100 * values[f'{res}_used'] / total, 1)
                                     if total else 0)
            rows.append(row)
        return rows
