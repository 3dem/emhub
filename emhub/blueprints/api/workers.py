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
REST API: workers and their tasks.
"""

import datetime as dt

import flask_login
import jwt
from flask import current_app as app

from .common import _handle_item, api_bp, handle_session, manager_required


@api_bp.route('/update_session_extra', methods=['POST'])
def update_session_extra():
    """ Update only certain elements from the extra property. """
    def handle(**attrs):
        token = attrs.pop('token')
        worker = validate_worker_token(token)
        return app.dm.update_session_extra(**attrs)

    return handle_session(handle)


def get_worker_token(worker):
    return jwt.encode(
        {'worker': worker},
        app.config['SECRET_KEY'], algorithm='HS256')


def validate_worker_token(token):
    result = None
    try:
        token = jwt.decode(token, app.config['SECRET_KEY'], algorithms=['HS256'])
        result = token.get('worker', None)
    except:
        raise Exception("Invalid token for this worker")

    return result


@api_bp.post('/connect_worker')
@flask_login.login_required
@manager_required
def connect_worker():
    def _connect_worker(**attrs):
        worker = attrs['worker']
        specs = attrs['specs']
        app.dm.connect_worker(worker, specs, python=attrs.get('python'))
        return get_worker_token(worker)

    return _handle_item(_connect_worker, 'token')


@api_bp.post('/create_task')
@flask_login.login_required
@manager_required
def create_task():
    def _create_task(**attrs):
        worker = attrs['worker']
        task = attrs['task']
        app.logger.debug(f"attrs: {attrs}")
        task_id = app.dm.get_worker_stream(worker).create_task(task)
        return {'id': task_id}

    return _handle_item(_create_task, 'task')


@api_bp.post('/delete_task')
@flask_login.login_required
@manager_required
def delete_task():
    def _delete_task(**attrs):
        worker = attrs['worker']
        dm = app.dm
        wstream = dm.get_worker_stream(worker)
        result = 0
        task_id = attrs['task_id']
        if task_id == 'all_done':
            done_days = attrs.get('days', 3)
            td = dt.timedelta(days=done_days)
            now = dm.now()
            for t in wstream.get_all_tasks():
                if t['status'] == 'done' or now - dm.get_task_lastupdate(t['id']) >= td:
                    result += wstream.delete_task(t['id'])

        elif task_id.startswith('<'):
            task_id = task_id.replace('<', '')
            for t in wstream.get_all_tasks():
                if t['id'] < task_id:
                    result += wstream.delete_task(t['id'])
        else:
            result = wstream.delete_task(task_id)
        return {'result': result}

    return _handle_item(_delete_task, 'task')


@api_bp.post('/update_task')
def update_task():
    def _update_task(**attrs):
        worker = validate_worker_token(attrs['token'])
        task_id = attrs['task_id']
        event = attrs['event']
        app.dm.get_worker_stream(worker, update=True).update_task(task_id, event)
        return {'result': 'OK'}

    return _handle_item(_update_task, 'task')


@api_bp.post('/get_new_tasks')
def get_new_tasks():
    """ This function will return tasks for a given worker when they
    are available. If not, it will be sleeping waiting for it.
    """
    def _get_new_tasks(**attrs):
        worker = validate_worker_token(attrs['token'])
        # Blocking time (ms) waiting for new tasks, it should be shorter than
        # the worker's requests timeout, otherwise tasks read after the worker
        # gave up are claimed (pending) but never received
        block = int(attrs.get('block', 30000))
        tasks = app.dm.get_worker_stream(worker, update=True).get_new_tasks(block=block)
        return tasks

    return _handle_item(_get_new_tasks, 'tasks')


@api_bp.post('/get_pending_tasks')
def get_pending_tasks():
    """ This function will return pending tasks for a given worker.
    A task is pending if it was claimed by the worker, but it has not been
    acknowledged as completed.
    """
    def _get_pending_tasks(**attrs):
        pending_statuses = ['pending', '']
        worker = validate_worker_token(attrs['token'])
        ws = app.dm.get_worker_stream(worker, update=True)
        all_tasks = ws.get_all_tasks()
        tasks = [t for t in all_tasks if t['status'] in pending_statuses]
        return tasks

    return _handle_item(_get_pending_tasks, 'tasks')


@api_bp.post('/get_all_tasks')
def get_all_tasks():
    """ This function will return pending tasks for a given worker.
    A task is pending if it was claimed by the worker, but it has not been
    acknowledged as completed.
    """
    def _get_all_tasks(**attrs):
        worker = validate_worker_token(attrs['token'])
        all_tasks = []
        for w, tasks in app.dm.get_all_tasks():
            for t in tasks:
                # Add worker info
                t['worker'] = w
                all_tasks.append(t)

        return all_tasks

    return _handle_item(_get_all_tasks, 'tasks')


@api_bp.post('/update_log')
def update_log():
    """ Add a new event for a given log. """
    def _update_log(**attrs):
        worker = validate_worker_token(attrs['token'])
        app.dm.worker_seen(worker)
        log_id = attrs['log_id']
        event = attrs['event']
        app.dm.update_log(log_id, event)
        return {'result': 'OK'}

    return _handle_item(_update_log, 'log')


@api_bp.route('/get_workers', methods=['POST'])
@flask_login.login_required
def get_workers():
    def _workers(**attrs):
        return app.dm.get_workers()

    return _handle_item(_workers, 'workers')
