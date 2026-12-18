# **************************************************************************
# *
# * Authors:     J.M. De la Rosa Trevin (delarosatrevin@scilifelab.se) [1]
# *              Grigory Sharov (gsharov@mrc-lmb.cam.ac.uk) [2]
# *
# * [1] SciLifeLab, Stockholm University
# * [2] MRC Laboratory of Molecular Biology (MRC-LMB)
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
# * You should have received a copy of the GNU General Public License
# * along with this program; if not, write to the Free Software
# * Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA
# * 02111-1307  USA
# *
# *  All comments concerning this program package may be sent to the
# *  e-mail address 'delarosatrevin@scilifelab.se'
# *
# **************************************************************************

"""
REST API: sessions and their data.
"""

import os
import time

import flask_login
from flask import current_app as app, request

from emhub.utils import (datetime_from_isoformat, datetime_to_isoformat,
                         send_json_data)

from .common import (_handle_item, api_bp, filter_request, handle_session,
                     handle_session_data, manager_required)
from .proc_common import get_project_manager


@api_bp.route('/get_sessions', methods=['POST'])
@flask_login.login_required
def get_sessions():
    return filter_request(app.dm.get_sessions)


@api_bp.route('/get_sessions_range', methods=['POST'])
@flask_login.login_required
def get_sessions_range():
    """ Retrieve sessions within a given time range.

    Args:
        start (str): Starting date (format "YYYY-MM-DD").
        end (str): Ending date (format "YYYY-MM-DD").
    """
    d = dict(request.get_json(silent=True) or request.form)
    sessions = app.dm.get_sessions_range(
        datetime_from_isoformat(d['start']),
        datetime_from_isoformat(d['end'])
    )
    return send_json_data([s.json() for s in sessions])


@api_bp.route('/poll_sessions', methods=['POST'])
@flask_login.login_required
def poll_sessions():
    # FIXME: this function is very old (used in SLL) and
    # FIXME: needs to be updated
    session_folders = app.dm.get_session_folders()

    def _user(u):
        if not u:
            return {}
        else:
            return {'name': u.name,
                    'email': u.email
                    }

    while True:
        sessions = app.dm.get_sessions(condition='status=="pending"')
        if sessions:
            data = []
            for s in sessions:
                b = s.booking
                e = app.dc.booking_to_event(b)
                data.append({
                    'id': s.id,
                    'name': s.name,
                    'booking_id': s.booking_id,
                    'start': datetime_to_isoformat(s.start),
                    'user': _user(b.owner),
                    'pi': _user(b.owner.get_pi()),
                    'operator': _user(b.operator),
                    'folder': session_folders[s.name[:3]],
                    'title': e['title']
                 })
            return send_json_data(data)
        time.sleep(10)


@api_bp.route('/poll_active_sessions', methods=['POST'])
@flask_login.login_required
def poll_active_sessions():
    d = dict(request.get_json(silent=True) or request.form)
    last_id = int(d['attrs'].get('last_id', 0))
    sleep = int(d['attrs'].get('sleep', 5))
    tries = int(d['attrs'].get('tries', 5))

    def _active(s):
        return s.status == 'active' and s.id > last_id

    while tries:
        dm = app.dm  # DataManager(app.instance_path, user=app.user)
        sessions = dm.get_sessions() #condition='status=="active"')
        data = [s.json() for s in sessions if _active(s)]

        if data:
            return send_json_data(data)
        time.sleep(sleep)
        tries -= 1
        dm.commit()

    return send_json_data([])


@api_bp.route('/create_session', methods=['POST'])
@flask_login.login_required
def create_session():
    """ Managers, or users of the booking owner's lab or editors of the
    booking project (as in the Create Session form). Non-managers own the
    sessions they create; managers can set any owner. The project/sample
    must be of the owner's lab (DataManager.check_create_session). """
    def _create(**attrs):
        app.dm.check_create_session(attrs)
        return app.dm.create_session(**attrs)

    return handle_session(_create)


@api_bp.route('/update_session', methods=['POST'])
@flask_login.login_required
@manager_required
def update_session():
    return handle_session(app.dm.update_session)


@api_bp.route('/delete_session', methods=['POST'])
@flask_login.login_required
@manager_required
def delete_session():
    return handle_session(app.dm.delete_session)


@api_bp.route('/load_session', methods=['POST'])
@flask_login.login_required
@manager_required
def load_session():
    return handle_session(app.dm.load_session)


@api_bp.route('/clear_session_data', methods=['POST'])
@flask_login.login_required
@manager_required
def clear_session_data():
    return handle_session(app.dm.clear_session_data)


@api_bp.route('/get_session_data', methods=['POST'])
@flask_login.login_required
def get_session_data():
    """ Return some information related to session (e.g CTF values, etc). """
    def handle(session, **attrs):
        return app.dc.get_session_data(session, **attrs)

    return handle_session_data(handle, mode="r")


@api_bp.route('/get_session_users', methods=['POST'])
@flask_login.login_required
def get_session_users():

    def _user(u):
        return {'id': u.id, 'name': u.name, 'email': u.email} if u else {}

    def _session_users(**attrs):
        session = app.dm.get_session_by(id=attrs['id'])
        b = session.booking
        # Session owner (may differ from the booking owner), its lab
        # group is used for the data folders
        owner = session.owner
        users = {
            'owner': _user(owner),
            'operator': _user(b.operator),
            'creator': _user(b.creator),
            'group': app.dm.get_user_group(owner)
        }
        if owner and owner.get_pi():
            users['pi'] = _user(owner.get_pi())

        return users

    return _handle_item(_session_users, 'session_users')


@api_bp.route('/set_frames', methods=['POST'])
@flask_login.login_required
def set_frames():
    """ Update only certain elements from the extra property. """
    d = dict(request.get_json(silent=True) or request.form)

    microscope = d['microscope']
    frames = d['frames']

    return send_json_data({'OK': True})


@api_bp.route('/get_frames', methods=['POST'])
@flask_login.login_required
def get_frames():
    """ Update only certain elements from the extra property. """
    d = dict(request.get_json(silent=True) or request.form)

    frames = app.dm.get_frames(d['microscope'])
    return send_json_data({'frames': frames})


def _loadFileLines(fn):
    result = ''
    if os.path.exists(fn):
        with open(fn) as f:
            lines = f.readlines()
            o = len(lines) - 2000
            if o > 0:
                result = ''.join(lines[:1000])
                result += f'\n=============== OMITTED {o} LINES ============\n\n'
                result += ''.join(lines[-1000:])
            else:
                result = ''.join(lines)

    return result


@api_bp.route('/get_session_run', methods=['POST'])
@flask_login.login_required
def get_session_run():
    """
    This method will retrieve a run instance.
    Processing project can be loaded from a session_id
    or an entry_id
    """
    def _get_run(**attrs):
        pp, pm = get_project_manager(**attrs)
        # No 'run' without run_id, e.g. the form of a job type (job_type)
        run = pp.get('run')
        if run is None and not attrs.get('job_type'):
            raise Exception(f"Job not found: {attrs.get('run_id')}")
        jobtype = run.jobtype if run else attrs['job_type']
        outputs = attrs.get('output', ['json'])
        results = {}

        if 'json' in outputs:
            results['json'] = {'values': run.getValues(),
                               'info': run.getInfo()}
            results['json'].update(run.getInputsOutputs())

        if 'stdout' in outputs:
            results['stdout'] = _loadFileLines(run.getStdOut())

        if 'stderr' in outputs:
            results['stderr'] = _loadFileLines(run.getStdError())

        if 'joblog' in outputs:  # scheduling and cluster submission
            results['joblog'] = _loadFileLines(run.join('job.log'))

        if 'form' in outputs:
            values = run.values if run else None
            # Pass runId so get_form_definition can read job.star when there
            # is no JSON form and jobValues was not provided (params are
            # per-run, keyed by folder id, not by job type alone).
            run_id = run.id if run else attrs.get('run_id')
            results['form'] = pp['project'].get_form_definition(
                jobtype,
                jobValues=values,
                runId=run_id,
            )

        return results

    return _handle_item(_get_run, 'run')
