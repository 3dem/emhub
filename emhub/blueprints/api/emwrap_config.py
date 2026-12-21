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
REST API: EMwrap configuration page (site config and its files).
"""

import flask
import flask_login
from flask import current_app as app

from .common import _handle_item, api_bp


@api_bp.route('/get_emwrap_config_file', methods=['POST'])
@flask_login.login_required
def get_emwrap_config_file():
    """ Text of a form or workflow file of the emwrap config (kind,
    category: builtin or site, and name), for the Configuration > EMwrap
    page. Managers only. """
    def _handle(**attrs):
        if not app.user.is_manager:
            raise Exception("Only managers can read the config files")
        from emwrap.base.config_view import read_layer_file
        return read_layer_file(attrs.get('kind'), attrs.get('category'),
                               attrs.get('name'))

    return _handle_item(_handle, 'file')


@api_bp.route('/dry_run_emwrap_queue', methods=['POST'])
@flask_login.login_required
def dry_run_emwrap_queue():
    """ Dry run of a queue (emwrap.base.queue_test.dry_run): the job script
    and the submit command of a test job, checked with 'bash -n'. Nothing
    is written or submitted. The queue is 'name' in the site config 'text'
    (not saved yet) or, without text, in the loaded config; with 'cpus',
    'gpus' and the queue 'params' ({name: value}). Managers only. """
    def _handle(**attrs):
        if not app.user.is_manager:
            raise Exception("Only managers can test the queues")
        from emwrap.base.queue_test import dry_run, find_queue
        queue = find_queue(attrs.get('name'), attrs.get('text'))
        return dry_run(queue, cpus=int(attrs.get('cpus') or 0),
                       gpus=int(attrs.get('gpus') or 0),
                       qparams=attrs.get('params') or {})

    return _handle_item(_handle, 'result')


@api_bp.route('/submit_emwrap_queue_test', methods=['POST'])
@flask_login.login_required
def submit_emwrap_queue_test():
    """ Submit the test job of a queue (emwrap.base.queue_test.submit_test)
    to the cluster, in the queue tests folder of the site: 'name', 'text'
    (the site config, saved or not), 'cpus', 'gpus' and the queue 'params'.
    Admins only. Returns its status. """
    def _handle(**attrs):
        if not app.user.is_admin:
            raise Exception("Only admins can submit queue test jobs")
        from emwrap.base.queue_test import find_queue, submit_test
        queue = find_queue(attrs.get('name'), attrs.get('text'))
        status = submit_test(queue, cpus=int(attrs.get('cpus') or 0),
                             gpus=int(attrs.get('gpus') or 0),
                             qparams=attrs.get('params') or {})
        app.logger.info(f"Queue test job {status['id']} submitted by {app.user.email}")
        return status

    return _handle_item(_handle, 'result')


@api_bp.route('/get_emwrap_queue_tests', methods=['POST'])
@flask_login.login_required
def get_emwrap_queue_tests():
    """ The test runs of a queue ('name', or all): {tests: [...]}, and with
    'test_id' its status (asking the scheduler with the queue 'inspect'
    command). Managers only. """
    def _handle(**attrs):
        if not app.user.is_manager:
            raise Exception("Only managers can see the queue tests")
        from emwrap.base.queue_test import list_tests, test_status
        result = {'tests': list_tests(attrs.get('name') or None)}
        if attrs.get('test_id'):
            result['status'] = test_status(attrs['test_id'])
        return result

    return _handle_item(_handle, 'result')


@api_bp.route('/delete_emwrap_queue_tests', methods=['POST'])
@flask_login.login_required
def delete_emwrap_queue_tests():
    """ Delete a test run ('test_id') or all of a queue ('name'), cancelling
    their jobs that did not run. Admins only. """
    def _handle(**attrs):
        if not app.user.is_admin:
            raise Exception("Only admins can delete queue test runs")
        from emwrap.base.queue_test import delete_tests
        return {'deleted': delete_tests(queue=attrs.get('name') or None,
                                        test_id=attrs.get('test_id') or None)}

    return _handle_item(_handle, 'result')


def _emwrap_config_edit(edit_func):
    """ Run an edit of the site emwrap config (SiteConfigEditor), admins
    only: the site config and its scripts run on the cluster. """
    def _handle(**attrs):
        if not app.user.is_admin:
            raise Exception("Only admins can change the site configuration")
        from emwrap.base.config_edit import SiteConfigEditor
        result = edit_func(SiteConfigEditor, **attrs)
        app.logger.info(f"emwrap config edit by {app.user.email}: "
                        f"{flask.request.path} {result.get('path', '')}")
        return result

    return _handle_item(_handle, 'result')


@api_bp.route('/validate_emwrap_site_config', methods=['POST'])
@flask_login.login_required
def validate_emwrap_site_config():
    """ Check a site config text (errors, warnings, changed entries)
    without saving it. """
    return _emwrap_config_edit(lambda E, **a: E.validate_text(a.get('text', '')))


@api_bp.route('/save_emwrap_site_config', methods=['POST'])
@flask_login.login_required
def save_emwrap_site_config():
    """ Save the whole site config file (text, signature of the loaded
    file), refused if it is not valid or changed since it was loaded. """
    return _emwrap_config_edit(
        lambda E, **a: E.save_text(a.get('text', ''), a.get('signature')))


@api_bp.route('/update_emwrap_site_entry', methods=['POST'])
@flask_login.login_required
def update_emwrap_site_entry():
    """ Set or delete (delete=True) one entry of the site config: section,
    name, value (as written in the file) and signature. """
    return _emwrap_config_edit(
        lambda E, **a: E.update_entry(a.get('section'), a.get('name'),
                                      a.get('value'), a.get('signature'),
                                      delete=bool(a.get('delete'))))


@api_bp.route('/create_emwrap_site_config', methods=['POST'])
@flask_login.login_required
def create_emwrap_site_config():
    """ Create the site config file from the legacy inline JSON (or the
    template) in the installation folder. """
    return _emwrap_config_edit(lambda E, **a: E.create_site_config())


@api_bp.route('/save_emwrap_config_file', methods=['POST'])
@flask_login.login_required
def save_emwrap_config_file():
    """ Save (or create, without signature) a site form, workflow or
    script: kind, name, text and signature. """
    return _emwrap_config_edit(
        lambda E, **a: E.save_file(a.get('kind'), a.get('name'),
                                   a.get('text', ''), a.get('signature')))


@api_bp.route('/copy_emwrap_config_file', methods=['POST'])
@flask_login.login_required
def copy_emwrap_config_file():
    """ Copy a built-in file (script template, form, workflow) to the site
    folder: kind, name, overwrite. """
    return _emwrap_config_edit(
        lambda E, **a: E.copy_to_site(a.get('kind'), a.get('name'),
                                      overwrite=bool(a.get('overwrite'))))


@api_bp.route('/delete_emwrap_config_file', methods=['POST'])
@flask_login.login_required
def delete_emwrap_config_file():
    """ Delete a site file (kept in the history): kind, name, signature. """
    return _emwrap_config_edit(
        lambda E, **a: E.delete_file(a.get('kind'), a.get('name'),
                                     a.get('signature')))


@api_bp.route('/undo_emwrap_config_save', methods=['POST'])
@flask_login.login_required
def undo_emwrap_config_save():
    """ Restore the previous version of the site config (kind 'config') or
    of a site file (kind, name). """
    return _emwrap_config_edit(
        lambda E, **a: E.undo_last_save(a.get('kind'), a.get('name')))
