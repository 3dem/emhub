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
REST API: jobs of a processing project (edit, labels, wizards, launch).
"""

import os

import flask_login
from flask import current_app as app

from emhub.data.processing import resolve_project_root
from emtools.utils import Path
from emwrap.base.job_form import JobValidationError
from emwrap.base.wizards import Wizards

from ..api_viewers import (MAP_MAX_SIZE, tomogram_pane_source,
                           volume_density_source)
from .common import _handle_item, api_bp
from .proc_common import (_check_can_edit_project, _resolve_job_type_or_id,
                          _tomo_entries_by_root, get_processing_project,
                          get_project_manager, handle_workflow)


@api_bp.route('/get_session_workflow', methods=['POST'])
@flask_login.login_required
def get_session_workflow():
    return handle_workflow()


@api_bp.route('/save_job_annotation', methods=['POST'])
@flask_login.login_required
def save_job_annotation():
    """Save run name and comment for a processing job."""
    def _handle(**attrs):
        _check_can_edit_project(attrs)
        _, pm = get_project_manager(**attrs)
        run_id = (
            attrs.get('run_id')
            or attrs.get('protocolId')
            or attrs.get('protocol_id')
        )
        if not run_id:
            raise Exception('Missing run_id / protocolId')

        run_name = attrs.get('runName') or attrs.get('run_name') or ''
        comment = attrs.get('comment') or ''
        pm.saveJobAnnotation(run_id, run_name, comment)
        annotation = pm.getJobAnnotation(run_id)
        return {
            'id': run_id,
            'runName': annotation['runName'],
            'comment': annotation['comment'],
        }

    return _handle_item(_handle, 'protocol')


@api_bp.route('/get_project_labels', methods=['POST'])
@flask_login.login_required
def get_project_labels():
    """ Return project labels and their assignment to jobs. """
    def _handle(**attrs):
        _, pm = get_project_manager(**attrs)
        return {
            'labels': pm.getLabels(),
            'jobs': pm.getJobLabels()
        }

    return _handle_item(_handle, 'labels')


@api_bp.route('/save_project_label', methods=['POST'])
@flask_login.login_required
def save_project_label():
    """ Create (no id) or update a project label. """
    def _handle(**attrs):
        _check_can_edit_project(attrs)
        _, pm = get_project_manager(**attrs)
        label = attrs.get('label')
        if not isinstance(label, dict):
            raise Exception('Missing label')
        return pm.saveLabel(label)

    return _handle_item(_handle, 'label')


@api_bp.route('/delete_project_label', methods=['POST'])
@flask_login.login_required
def delete_project_label():
    """ Delete a project label and unassign it from all jobs. """
    def _handle(**attrs):
        _check_can_edit_project(attrs)
        _, pm = get_project_manager(**attrs)
        label_id = attrs.get('label_id')
        if not label_id:
            raise Exception('Missing label_id')
        return {'id': label_id, 'deleted': pm.deleteLabel(label_id)}

    return _handle_item(_handle, 'label')


@api_bp.route('/set_job_labels', methods=['POST'])
@flask_login.login_required
def set_job_labels():
    """ Set the labels assigned to a job. """
    def _handle(**attrs):
        _check_can_edit_project(attrs)
        _, pm = get_project_manager(**attrs)
        run_id = attrs.get('run_id')
        if not run_id:
            raise Exception('Missing run_id')
        label_ids = pm.setJobLabels(run_id, attrs.get('label_ids') or [])
        return {'id': run_id, 'tagIds': label_ids}

    return _handle_item(_handle, 'labels')


@api_bp.route('/save_job', methods=['POST'])
@flask_login.login_required
def save_job():
    """
    This method will retrieve a run instance.
    Processing project can be loaded from a session_id
    or an entry_id
    """
    def _save_job(pp, pm, **attrs):
        pm.saveJob(_resolve_job_type_or_id(pp, attrs), attrs['params'])

    return handle_workflow(_save_job, edit=True)


@api_bp.route('/duplicate_jobs', methods=['POST'])
@flask_login.login_required
def duplicate_jobs():
    """ This method will duplicate one or more jobs. """
    def _duplicate_jobs(pp, pm, **attrs):
        id_map = pm.duplicateJobs(attrs['run_ids'])
        protocols = pp['project'].get_workflow(widget=True)
        duplicated = [
            {'sourceId': old_id, 'newId': new_id}
            for old_id, new_id in id_map.items()
        ]
        return {'protocols': protocols, 'duplicated': duplicated}

    return handle_workflow(_duplicate_jobs, edit=True)


def _project_link_entry(path):
    """ {'path', 'entry_id', 'title'} of a project linked to this one (the
    source of imported jobs or the target of exported ones). """
    root = resolve_project_root(path) if path else None
    entry = _tomo_entries_by_root().get(root) if root else None
    title = entry.title if entry is not None else ''
    return {
        'path': path,
        'entry_id': entry.id if entry is not None else None,
        'title': title or os.path.basename(Path.rmslash(path or '')),
    }


@api_bp.route('/get_job_links', methods=['POST'])
@flask_login.login_required
def get_job_links():
    """ Jobs of a project shared with other projects: the imported ones
    (read-only links to the jobs of another project) and the exported ones
    (used by other projects, locked here), with the entries of these
    projects. Nothing is written. """
    def _links(pp, pm, **attrs):
        links = pm.getJobLinks()
        for info in links['imported'].values():
            info['project'] = _project_link_entry(info['source'])
        for records in links['exported'].values():
            for r in records:
                r['project'] = _project_link_entry(r['target'])
        return links

    return handle_workflow(_links)


@api_bp.route('/get_workflow_jobs', methods=['POST'])
@flask_login.login_required
def get_workflow_jobs():
    """ Return the jobs run_ids of a project as a workflow
    {'jobs': [{jobid, jobtype, params}]}, e.g. to copy them and load them
    in another project with /api/load_workflow (workflow attr). Nothing
    is written. """
    def _get_workflow_jobs(pp, pm, **attrs):
        run_ids = attrs.get('run_ids') or []
        if not run_ids:
            raise Exception("Missing 'run_ids': select the jobs to copy")
        workflow = pm.getWorkflowJobs(run_ids)
        workflow['project_path'] = pp['project'].path
        return workflow

    return handle_workflow(_get_workflow_jobs)


@api_bp.route('/get_job_types', methods=['POST'])
@flask_login.login_required
def get_job_types():
    """ Return the job types registered in emwrap (id, label, output folder,
    whether it is shown in the processing menu and whether it has a form). """
    def _handle(**attrs):
        from emwrap.base import ProcessingConfig
        return [{
            'id': job_type,
            'label': conf.get('label', job_type),
            'output': conf.get('output', ''),
            'visible': ProcessingConfig.is_job_visible(job_type),
            'has_form': os.path.exists(
                ProcessingConfig.get_job_form_file(job_type))
        } for job_type, conf in ProcessingConfig.get_jobs().items()]

    return _handle_item(_handle, 'job_types')


@api_bp.route('/validate_job', methods=['POST'])
@flask_login.login_required
def validate_job():
    """ Validate job params against the job type's form, without saving or
    running anything. For an existing job (run_id) the given params are
    merged into its current ones; a new job needs job_type. With
    for_schedule, inputs produced by parent jobs may not exist yet.
    """
    def _validate_job(**attrs):
        pp, pm = get_project_manager(**attrs)
        params = attrs.get('params') or {}
        run = pp.get('run')
        job = None
        if run:
            job = pm._getJob(run.id)
            job_type = job['jobtype']
            job_params = pm._readJobParams(job, extraParams=params)
        else:
            job_type = attrs.get('job_type')
            if not job_type:
                raise Exception("Provide run_id for an existing job, "
                                "or job_type for a new one.")
            job_params = params
        try:
            pm._validateJobInputs(job_type, job_params, job=job,
                                  for_schedule=bool(attrs.get('for_schedule')))
        except JobValidationError as e:
            return {'valid': False, 'errors': list(e.errors)}
        return {'valid': True, 'errors': []}

    return _handle_item(_validate_job, 'validation')


def _wizard_job_type(pp, attrs):
    """ Job type of an existing job (run_id) or of a new one (job_type). """
    run = pp.get('run')
    job_type = run.jobtype if run else attrs.get('job_type')
    if not job_type:
        raise Exception("Provide run_id for an existing job, "
                        "or job_type for a new one.")
    return job_type


@api_bp.route('/wizard_open', methods=['POST'])
@flask_login.login_required
def wizard_open():
    """ Open a wizard of a job form (see emwrap.base.wizards). The params are
    the current (unsaved) values of the form; the wizard validates them and
    returns the values shown in its dialog. Nothing is saved.
    """
    def _wizard_open(**attrs):
        pp, pm = get_project_manager(**attrs)
        result = Wizards.open(pm, _wizard_job_type(pp, attrs),
                              attrs['wizard_id'], attrs.get('params') or {})
        # Volumes shown by the wizard: the viewer loads their density (on the
        # grid of every map of the project, see MAP_MAX_SIZE); and
        # tomograms (in lists, e.g. MaskDrawWizard): their viewer pane
        for item in result['data'].values():
            if isinstance(item, dict) and item.get('kind') == 'volume':
                item['density'] = volume_density_source(pm.path, item['path'], MAP_MAX_SIZE)
            elif isinstance(item, list):
                for t in item:
                    if isinstance(t, dict) and t.get('kind') == 'tomogram':
                        t['pane'] = tomogram_pane_source(pm.path, t['path'], t.get('mask'),
                                                         t.get('name'), t.get('coordinates'),
                                                         t.get('name'))
        return result

    return _handle_item(_wizard_open, 'wizard')


@api_bp.route('/wizard_preview', methods=['POST'])
@flask_login.login_required
def wizard_preview():
    """ New data of an open wizard for the values being selected (outputs),
    e.g. a tentative mask. Nothing is saved. """
    def _wizard_preview(**attrs):
        pp, pm = get_project_manager(**attrs)
        return Wizards.preview(pm, _wizard_job_type(pp, attrs),
                               attrs['wizard_id'], attrs.get('params') or {},
                               attrs.get('outputs') or {})

    return _handle_item(_wizard_preview, 'wizard')


@api_bp.route('/wizard_apply', methods=['POST'])
@flask_login.login_required
def wizard_apply():
    """ Validate the outputs of a wizard (OK in its dialog) and return the
    form params to update. The job is not saved: the form is only filled.
    """
    def _wizard_apply(**attrs):
        pp, pm = get_project_manager(**attrs)
        return Wizards.apply(pm, _wizard_job_type(pp, attrs),
                             attrs['wizard_id'], attrs.get('params') or {},
                             attrs.get('outputs') or {})

    return _handle_item(_wizard_apply, 'wizard')


@api_bp.route('/launch_job', methods=['POST'])
@flask_login.login_required
def launch_job():
    """
    This method will retrieve a run instance.
    Processing project can be loaded from a session_id
    or an entry_id
    """
    def _launch_job(pp, pm, **attrs):
        pm.runJob(
            _resolve_job_type_or_id(pp, attrs),
            attrs['params'],
            clean=attrs['clean'],
        )

    return handle_workflow(_launch_job, edit=True)


@api_bp.route('/schedule_job', methods=['POST'])
@flask_login.login_required
def schedule_job():
    """Schedule a saved job and start a per-job watcher process."""
    def _schedule_job(pp, pm, **attrs):
        run = pp.get('run')
        params = attrs.get('params')
        interval = int(attrs.get('interval', 5))

        if run:
            if params:
                pm.saveJob(run.id, params)
            pm.scheduleJob(run.id, interval_minutes=interval)
        elif attrs.get('job_type') or attrs.get('protocolClassName'):
            job = pm.saveJob(_resolve_job_type_or_id(pp, attrs), params)
            pm.scheduleJob(job.id, interval_minutes=interval)
        else:
            raise Exception(
                "Missing run_id for scheduling. Save the job first, or provide "
                "job_type/protocolClassName to create and schedule it.")

    return handle_workflow(_schedule_job, edit=True)


@api_bp.route('/delete_jobs', methods=['POST'])
@flask_login.login_required
def delete_jobs():
    """
    This method will retrieve a run instance.
    Processing project can be loaded from a session_id
    or an entry_id
    """
    def _delete_job(pp, pm, **attrs):
        pm.deleteJobs(attrs['run_ids'])

    return handle_workflow(_delete_job, edit=True)


@api_bp.route('/stop_jobs', methods=['POST'])
@flask_login.login_required
def stop_jobs():
    """ Stop one or more launched/running jobs. """
    def _stop_jobs(pp, pm, **attrs):
        for run_id in attrs['run_ids']:
            pm.stopJob(run_id)

    return handle_workflow(_stop_jobs, edit=True)


@api_bp.route('/set_job_status', methods=['POST'])
@flask_login.login_required
def set_job_status():
    """ Set by hand the status recorded for a job, when it does not match
    what happened (e.g. shown as running after its process died). The job
    process is not stopped. With 'force' the status is set even if it does
    not agree with the job process (alive or not). """
    def _set_job_status(pp, pm, **attrs):
        run_id = attrs.get('run_id')
        status = attrs.get('status')
        if not run_id or not status:
            raise Exception('Missing run_id or status')
        pm.setJobStatus(run_id, status, force=bool(attrs.get('force')),
                        user=app.user.name)

    return handle_workflow(_set_job_status, edit=True)


@api_bp.route('/inspect_cluster_job', methods=['POST'])
@flask_login.login_required
def inspect_cluster_job():
    """ Information about where a job (run_id) runs, shown when clicking
    its cluster job id or its pid (run locally), with the resource usage
    of its profiled runs. Only launched/running jobs whose queue has an
    'inspect' command query the queueing system, see
    RelionSessionData.inspect_cluster_job. """
    def _inspect(**attrs):
        pp = get_processing_project(**attrs)['project']
        if not hasattr(pp, 'inspect_cluster_job'):
            raise Exception("Cluster job information is only available for "
                            "Relion/emwrap projects.")
        return pp.inspect_cluster_job(attrs['run_id'])

    return _handle_item(_inspect, 'inspect')
