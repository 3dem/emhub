# **************************************************************************
# *
# * Authors:     J.M. de la Rosa Trevin (delarosatrevin@gmail.com)
# *
# * Helpers for editing EMwrap workflow template JSON files with the project widget.
# *
# **************************************************************************

import copy
import os
import re

from emwrap.base import ProcessingConfig
from emwrap.base import workflow_refs

from emhub.data import workflow_store
from emhub.data.processing.processing_relion.project import RelionSessionData

_JOB_ID_RE = re.compile(r'^(?P<folder>[^/]+)/job(?P<index>\d+)$', re.IGNORECASE)


def project_workflows_folder(processing_path):
    """ Folder of the workflows of a processing project (as the project
    widget saves them, <project>/.emhub/workflows), from the processing
    path of its tomo_processing entry. """
    from emhub.data.processing import resolve_processing_path
    path = resolve_processing_path(processing_path)
    # Paths mounted with a different root (see DataManager.get_processing_project)
    if path_map := os.environ.get('EMHUB_PATH_MAP', None):
        a, b = path_map.split(':')
        path = path.replace(a, b)
    return os.path.join(path, '.emhub', 'workflows')


def get_job_form_definition(job_type, job_values=None):
    """Build a dynamic form definition without a processing project on disk."""
    return RelionSessionData.get_form_definition(
        RelionSessionData.__new__(RelionSessionData),
        job_type,
        jobValues=job_values,
    )


def form_job_types(jobs):
    """ Job types whose form the widget of a workflow file needs: the ones
    emwrap offers and the ones of the jobs of the workflow. These can be
    types that are not offered any more (merged into another one), for
    which emwrap still gives a form. """
    jobtypes = list(ProcessingConfig.get_jobs())
    for entry in jobs or []:
        if entry.get('jobtype') not in jobtypes:
            jobtypes.append(entry['jobtype'])
    return jobtypes


def _jobs_dict(jobs):
    """ Return the {job_id: entry} of workflow file jobs, in their order. """
    return {workflow_refs.normalize_id(e['jobid']): e for e in jobs}


def _next_job_id(jobs, folder='External'):
    max_index = 0
    for entry in jobs:
        match = _JOB_ID_RE.match(entry.get('jobid', ''))
        if match:
            max_index = max(max_index, int(match.group('index')))
    return f'{folder}/job{max_index + 1:03d}'


def _protocol_template(job_id, job_type, parents, children, label=None):
    return {
        'id': job_id,
        'label': label or job_type,
        'parents': list(parents),
        'children': list(children),
        'inputs': [],
        'outputs': [],
        'status': 'saved',
        'type': job_type,
        'parameter': [],
        'cpuTime': '0',
        'elapsedTime': '0',
        'isInteractive': False,
        'numberOfSteps': 1,
        'stepsDone': 0,
        'tags': [],
    }


def jobs_to_protocols(jobs):
    """Convert workflow file jobs to the structure expected by the project widget."""
    job_dict = _jobs_dict(jobs)
    graph = workflow_refs.build_graph(job_dict)
    root = _protocol_template('PROJECT', 'PROJECT', [], [], label='')
    protocols = {'PROJECT': root}

    for job_id, job_info in graph.items():
        entry = job_dict[job_id]
        parents = list(job_info['parents'])
        children = list(job_info['children'])
        if not parents:
            parents = ['PROJECT']
            root['children'].append(job_id)

        protocols[job_id] = _protocol_template(
            job_id,
            entry['jobtype'],
            parents,
            children,
            label=entry['jobtype'],
        )

    return protocols


class WorkflowEditor:
    """Read and update a single workflow template JSON file: a built-in
    one (emwrap, folder=None) or one of the site or project folders (see
    data/workflow_store.py) with its folder. Built-in workflows are never
    changed: saving one writes a site copy that overrides it. """

    def __init__(self, workflow_id, jobs=None, folder=None):
        self.workflow_id = workflow_id
        self.folder = folder
        if folder:
            self.workflow_path = workflow_store.workflow_path(folder, workflow_id)
        else:
            self.workflow_path = ProcessingConfig.get_workflow_file(workflow_id,
                                                                    site=False)
        self._workflow_def = None
        self.jobs = copy.deepcopy(jobs) if jobs is not None else None

    def load(self):
        if self.folder:
            self._workflow_def = workflow_store.read_workflow(self.folder,
                                                              self.workflow_id)
        else:
            self._workflow_def = ProcessingConfig.get_workflow(self.workflow_id,
                                                               site=False)
        if self.jobs is None:
            self.jobs = copy.deepcopy(self._workflow_def.get('jobs', []))
        return self._workflow_def

    @property
    def workflow_def(self):
        if self._workflow_def is None:
            self.load()
        return self._workflow_def

    def save(self, workflow_def):
        """ Write the workflow definition in its file, return the path.
        A built-in workflow is saved as a new site copy: it fails when
        there is one already (it is edited from the site workflows). """
        if self.folder:
            return workflow_store.write_workflow(self.folder, self.workflow_id,
                                                 workflow_def, overwrite=True)
        site_file = os.path.join(ProcessingConfig.get_site_workflows_dir() or '',
                                 f'{self.workflow_id}.json')
        if os.path.exists(site_file):
            raise Exception(f"Built-in workflows are not changed and there is "
                            f"already a site copy of '{self.workflow_id}': "
                            f"edit it from the Site workflows ({site_file}).")
        return ProcessingConfig.save_workflow(self.workflow_id, workflow_def,
                                              overwrite=False)

    def _ensure_jobs(self):
        if self.jobs is None:
            self.load()

    def _find_job(self, job_id):
        self._ensure_jobs()
        job_id = str(job_id)
        for job in self.jobs:
            if str(job['jobid']) == job_id:
                return job
        return None

    def _next_job_id(self, folder='External'):
        self._ensure_jobs()
        return _next_job_id(self.jobs, folder=folder)

    def _append_job(self, job_id, job_type, params):
        """ Append a new job entry, numbered after the existing ones of the
        same folder as job_id, and return its id. """
        match = _JOB_ID_RE.match(job_id)
        new_id = self._next_job_id(match.group('folder') if match else 'External')
        self.jobs.append({'jobid': new_id, 'jobtype': job_type, 'params': params})
        return new_id

    def _instanciate_job_entries(self, job_dict, external_inputs='keep'):
        """
        Create new job entries with incrementing ids and remapped dependencies
        (see workflow_refs.instantiate, also used by ProjectManager).
        """
        self._ensure_jobs()
        return workflow_refs.instantiate(job_dict, self._append_job,
                                         external_inputs=external_inputs)

    def duplicate_jobs(self, job_ids):
        """Duplicate jobs preserving intra-selection dependencies."""
        self._ensure_jobs()
        job_dict = {}
        for raw_id in job_ids:
            entry = self._find_job(raw_id)
            if not entry:
                continue
            job_id = workflow_refs.normalize_id(entry['jobid'])
            job_dict[job_id] = {
                'jobtype': entry['jobtype'],
                'params': copy.deepcopy(entry.get('params', {})),
            }

        id_map = {}
        if job_dict:
            id_map = self._instanciate_job_entries(job_dict)

        duplicated = [
            {'sourceId': old_id, 'newId': new_id}
            for old_id, new_id in id_map.items()
        ]
        return jobs_to_protocols(self.jobs), duplicated

    def load_template(self, template_workflow_id):
        """Append jobs from another workflow template with new ids."""
        self._ensure_jobs()
        template = ProcessingConfig.get_workflow(template_workflow_id)
        job_dict = {
            workflow_refs.normalize_id(entry['jobid']): {
                'jobtype': entry['jobtype'],
                'params': copy.deepcopy(entry.get('params', {})),
            }
            for entry in template.get('jobs', [])
        }
        # References to jobs that are not in the loaded template would
        # point at unrelated jobs of this one: clear them
        if job_dict:
            self._instanciate_job_entries(job_dict, external_inputs='clear')
        return jobs_to_protocols(self.jobs)

    def get_widget_data(self, workflow_args=None):
        """ Data of the widget page; workflow_args are the request args
        that select the workflow (workflow_id, category and entry_id). """
        workflow_def = self.load()
        workflow_id = self.workflow_id
        title = workflow_def.get('title') or workflow_def.get('name', workflow_id)
        protocols = jobs_to_protocols(self.jobs)

        forms = {}
        for jobtype in form_job_types(self.jobs):
            if ProcessingConfig.get_job_form(jobtype) is None:
                continue
            forms[jobtype] = get_job_form_definition(jobtype)

        templates = {}
        for wf in ProcessingConfig.get_workflows():
            template_id = wf['id']
            if template_id == workflow_id and not self.folder:
                continue
            template_def = ProcessingConfig.get_workflow(template_id)
            templates[template_id] = {
                'name': template_def.get('title') or template_def.get('name', template_id),
                'description': template_def.get('description', ''),
                'jobs': copy.deepcopy(template_def.get('jobs', [])),
            }

        project_details = {
            'id': workflow_id,
            'name': title,
            'shortName': os.path.basename(self.workflow_path),
            'createdAt': '',
            'status': 'template',
            'path': os.path.dirname(self.workflow_path),
            'protocols': protocols,
        }

        return {
            'workflow_id': workflow_id,
            'workflow_file': os.path.basename(self.workflow_path),
            'workflow_name': title,
            'workflow_description': workflow_def.get('description', ''),
            'workflow_jobs': copy.deepcopy(self.jobs),
            'forms': forms,
            'workflow_templates': templates,
            'project_id': workflow_id,
            'project_details': project_details,
            'project_entry_extra': {'tags': {'project': [], 'protocols': {}}},
            'get_project_args': workflow_args or {'workflow_id': workflow_id},
        }
