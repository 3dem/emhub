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
REST API: processing workflows (load, export, site workflows).
"""

import copy
import json
import os

import flask_login
from flask import current_app as app

from emhub.data import workflow_store
from emhub.data.processing import project_file_path

from .common import _handle_item, api_bp
from .proc_common import (_check_can_edit_project, get_project_manager,
                          handle_workflow)


@api_bp.route('/load_workflow', methods=['POST'])
@flask_login.login_required
def load_workflow():
    """
    This method will retrieve a run instance.
    Processing project can be loaded from a session_id
    or an entry_id
    """
    def _load_workflow(pp, pm, **attrs):
        from emwrap.base import ProcessingConfig

        workflow_id = attrs.get('workflow_id')
        category = attrs.get('category') or workflow_store.BUILTIN
        # Job ids of templates and exported files come from other projects:
        # clear their references to jobs that are not in the workflow
        external_inputs = attrs.get('external_inputs') or 'clear'
        if workflow := attrs.get('workflow'):
            # Jobs copied from a project (/api/get_workflow_jobs), pasted here
            if not isinstance(workflow, dict) or not isinstance(workflow.get('jobs'), list):
                raise Exception("Expecting a workflow with a 'jobs' list")
            workflow_file = 'clipboard'
            workflow_id = None
            # Inputs from jobs that were not copied only mean the same jobs
            # in the source project: clear them when pasting elsewhere
            if not attrs.get('external_inputs'):
                source = workflow.get('project_path') or ''
                same = bool(source) and (os.path.realpath(source) ==
                                         os.path.realpath(pp['project'].path))
                external_inputs = 'keep' if same else 'clear'
        elif project_file := attrs.get('workflow_file'):
            # A workflow JSON in the project (e.g. from /api/export_workflow)
            workflow_file = project_file_path(pp['project'].path, project_file)
            if not workflow_file.endswith('.json'):
                raise Exception(f"Expecting a .json workflow file: {project_file}")
            if not os.path.exists(workflow_file):
                raise Exception(f"Workflow file not found: {project_file}")
            with open(workflow_file) as f:
                workflow = json.load(f)
        elif workflow_id and category != workflow_store.BUILTIN:
            # A site or project workflow (see /api/list_workflows)
            folder = _workflows_dir(category, pm)
            workflow_file = workflow_store.workflow_path(folder, workflow_id)
            workflow = workflow_store.read_workflow(folder, workflow_id)
        elif workflow_id:
            # Built-in: only the ones offered to users, not the internal
            # workflows of the code (config/workflows/internal). Without a
            # category (API clients), a site copy overrides the built-in one
            workflow_id = workflow_store.check_workflow_id(workflow_id)
            site = not attrs.get('category')
            workflow_file = ProcessingConfig.get_workflow_file(
                workflow_id, internal=False, site=site)
            if not os.path.exists(workflow_file):
                raise Exception(f"Workflow file not found: {workflow_file}")
            workflow = ProcessingConfig.get_workflow(workflow_id,
                                                     internal=False, site=site)
        else:
            raise Exception("Missing 'workflow_id' or 'workflow_file'")

        expected_jobs = len(workflow.get('jobs', []))
        cleared = []
        id_map = pm.loadWorkflow(workflow=workflow,
                                 external_inputs=external_inputs,
                                 cleared=cleared)
        if len(id_map) != expected_jobs:
            raise Exception(
                f"Workflow load mismatch for {workflow_id or os.path.basename(workflow_file)}: "
                f"expected {expected_jobs} jobs from {workflow_file}, "
                f"created {len(id_map)}"
            )
        protocols = pp['project'].get_workflow(widget=True)
        return {
            'protocols': protocols,
            'workflow_id': workflow_id,
            'category': category,
            'workflow_file': os.path.basename(workflow_file),
            'loaded_jobs': len(id_map),
            'id_map': id_map,
            'external_inputs': external_inputs,
            'cleared_inputs': cleared,
        }

    return handle_workflow(_load_workflow, edit=True)


@api_bp.route('/export_workflow', methods=['POST'])
@flask_login.login_required
def export_workflow():
    """
    Export a workflow from a set of jobs ids.
    """
    def _export_workflow(pp, pm, **attrs):
        # The file is written in the project folder, with the output_path name
        output_path = attrs['output_path']
        if not output_path.endswith('.json'):
            raise Exception(f"Expecting a .json output file: {output_path}")
        cleared = []
        workflow_file = pm.exportWorkflow(attrs['run_ids'], output_path,
                                          cleared=cleared)
        return {
            'protocols': pp['project'].get_workflow(widget=True),
            'workflow_file': os.path.basename(workflow_file),
            'exported_jobs': len(attrs['run_ids']),
            # Params referencing jobs that were not exported
            'cleared_inputs': cleared,
        }

    return handle_workflow(_export_workflow, edit=True)


def _workflows_dir(category, pm=None):
    """ Folder of the workflows of a category (see data/workflow_store.py):
    builtin (emwrap), site (the 'workflows' folder of the emwrap site
    config, or <instance>/workflows when EMWRAP_CONFIG is an inline JSON)
    or the project (<project>/.emhub/workflows, pm is its ProjectManager). """
    from emwrap.base import ProcessingConfig
    category = workflow_store.check_category(category)
    if category == workflow_store.BUILTIN:
        return ProcessingConfig.get_workflows_dir()
    if category == workflow_store.SITE:
        return (ProcessingConfig.get_site_workflows_dir()
                or os.path.join(app.instance_path, 'workflows'))
    if pm is None:
        raise Exception("A project is required for the project workflows")
    return os.path.join(pm.join('.emhub'), 'workflows')


def workflow_editor_folder(**attrs):
    """ Folder of a workflow opened in the workflow editor: None for the
    built-in ones (emwrap), the site folder, or the folder of the project
    of the tomo_processing entry (entry_id) for the project ones. """
    category = workflow_store.check_category(attrs.get('category'))
    if category == workflow_store.BUILTIN:
        return None
    if category == workflow_store.SITE:
        return _workflows_dir(category)
    if not attrs.get('entry_id'):
        raise Exception("Missing 'entry_id' for a project workflow")
    entry = app.dm.get_entry_by(id=int(attrs['entry_id']))
    if not entry or entry.type != 'tomo_processing':
        raise Exception(f"Invalid tomography project entry: {attrs['entry_id']}")
    from emhub.data.workflow_widget import project_workflows_folder
    return project_workflows_folder(entry.extra.get('data', {}).get('processing_path', ''))


@api_bp.route('/list_workflows', methods=['POST'])
@flask_login.login_required
def list_workflows():
    """ Return the workflows of a category (builtin, site or project):
    id, file, title, description, category and number of jobs, and in
    'folder' the folder they are read from (and saved to). The project
    category needs the project selector (session_id, entry_id or path). """
    def _handle(**attrs):
        category = workflow_store.check_category(attrs.get('category'))
        pm = None
        if category == workflow_store.PROJECT:
            _, pm = get_project_manager(**attrs)
        folder = _workflows_dir(category, pm)
        return {'workflows': workflow_store.list_workflows(folder, category),
                'folder': folder}

    return _handle_item(_handle, None)


@api_bp.route('/delete_workflow', methods=['POST'])
@flask_login.login_required
def delete_workflow():
    """ Delete a site workflow (workflow_id), managers only. Deleting the
    site copy of a built-in workflow reverts to the built-in one. """
    def _handle(**attrs):
        if not app.user.is_manager:
            raise Exception("Only managers can delete site workflows")
        category = workflow_store.check_category(attrs.get('category'),
                                                 writable=True)
        if category != workflow_store.SITE:
            raise Exception("Only site workflows can be deleted here")
        path = workflow_store.workflow_path(_workflows_dir(category),
                                            attrs.get('workflow_id'))
        if not os.path.exists(path):
            raise Exception(f"Workflow file not found: {path}")
        os.remove(path)
        return {'workflow_id': attrs['workflow_id'], 'deleted': path}

    return _handle_item(_handle, 'workflow')


@api_bp.route('/save_workflow', methods=['POST'])
@flask_login.login_required
def save_workflow():
    """ Save the jobs run_ids of a project as a workflow of the site
    (managers only) or project category, with workflow_id as file name
    (without .json), name and description. An existing workflow is only
    replaced with overwrite=True. """
    def _save_workflow(pp, pm, **attrs):
        category = workflow_store.check_category(attrs.get('category'),
                                                 writable=True)
        if category == workflow_store.SITE and not app.user.is_manager:
            raise Exception("Only managers can save site workflows")
        workflow_id = workflow_store.check_workflow_id(attrs.get('workflow_id'))
        run_ids = attrs.get('run_ids') or []
        if not run_ids:
            raise Exception("Missing 'run_ids': select the jobs to save")

        folder = _workflows_dir(category, pm)
        path = workflow_store.workflow_path(folder, workflow_id)
        overwrite = bool(attrs.get('overwrite', False))
        if os.path.exists(path) and not overwrite:
            raise Exception(f"Workflow '{workflow_id}' already exists")

        # Let emwrap build the jobs list, then add the name and description
        os.makedirs(folder, exist_ok=True)
        cleared = []
        tmp = pm.exportWorkflow(run_ids, path + '.jobs', in_project=False,
                                cleared=cleared)
        try:
            with open(tmp) as f:
                jobs = json.load(f).get('jobs', [])
        finally:
            os.remove(tmp)

        workflow = {
            'name': (attrs.get('name') or '').strip() or workflow_id,
            'description': (attrs.get('description') or '').strip(),
            'jobs': jobs,
        }
        workflow_store.write_workflow(folder, workflow_id, workflow,
                                      overwrite=overwrite)
        return {
            'id': workflow_id,
            'file': os.path.basename(path),
            'category': category,
            'jobs': len(jobs),
            # Params referencing jobs that were not saved
            'cleared_inputs': cleared,
        }

    def _handle(**attrs):
        _check_can_edit_project(attrs)
        pp, pm = get_project_manager(**attrs)
        return _save_workflow(pp, pm, **attrs)

    return _handle_item(_handle, 'workflow')


@api_bp.route('/get_workflow_templates', methods=['POST'])
@flask_login.login_required
def get_workflow_templates():
    """ Return the workflow templates (id, file, title and description)
    that can be loaded in a project with /api/load_workflow. """
    def _handle(**attrs):
        from emwrap.base import ProcessingConfig
        return ProcessingConfig.get_workflows()

    return _handle_item(_handle, 'workflows')


@api_bp.route('/update_emwrap_workflow', methods=['POST'])
@flask_login.login_required
def update_emwrap_workflow():
    def _update_emwrap_workflow(**attrs):
        if not flask_login.current_user.is_manager:
            raise Exception("Invalid access")

        from emhub.data.workflow_widget import WorkflowEditor

        workflow_id = attrs['workflow_id']
        jobs = attrs['jobs']
        editor = WorkflowEditor(workflow_id, jobs=jobs,
                                folder=workflow_editor_folder(**attrs))
        editor.load()
        protocols = None
        duplicated = None

        action = attrs.get('action')
        if action == 'duplicate':
            protocols, duplicated = editor.duplicate_jobs(attrs['run_ids'])
            jobs = editor.jobs
        elif action == 'load_template':
            protocols = editor.load_template(attrs['template_workflow_id'])
            jobs = editor.jobs

        workflow_def = copy.deepcopy(editor.workflow_def)
        workflow_def['name'] = attrs['name']
        workflow_def['description'] = attrs.get(
            'description', workflow_def.get('description', '')
        )
        workflow_def['jobs'] = jobs
        workflow_file = editor.save(workflow_def)

        result = {
            'workflow_id': workflow_id,
            'workflow_file': workflow_file,
            'jobs': jobs,
        }
        if editor.folder is None:
            # A built-in workflow is saved as a site copy: edit that next
            result['category'] = workflow_store.SITE
            result['site_copy'] = True
        if protocols is not None:
            result['protocols'] = protocols
        if duplicated is not None:
            result['duplicated'] = duplicated
        return result

    return _handle_item(_update_emwrap_workflow, 'workflow')
