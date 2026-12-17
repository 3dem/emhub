# **************************************************************************
# *
# * Authors:     J.M. De la Rosa Trevin (delarosatrevin@scilifelab.se) [1]
# *
# * [1] SciLifeLab, Stockholm University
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
# *  e-mail address 'delarosatrevin@gmail.com'
# *
# **************************************************************************
"""
Content function to visualize tomography results
"""
import os
import sys
import json
from uuid import uuid4
import re
import random
from datetime import datetime, timedelta
from collections import defaultdict

from emtools.utils import Path, Process, Pretty
from emtools.image import Thumbnail
from emtools.metadata import StarFile, WarpXml

from emwrap.base import ProcessingConfig
from emhub.data import workflow_store
from emhub.data.processing import resolve_processing_path, absolute_project_path
from emhub.utils.python_env import python_env_rows

# Where the workflows are stored, with the labels of the load/export dialogs
# of the project widget (emflow workflowCategories.ts)
WORKFLOW_GROUPS = [
    (workflow_store.BUILTIN, {'label': 'Built-in',
                              'hint': 'Shipped with the processing software'}),
    (workflow_store.SITE, {'label': 'Site', 'hint': 'Shared by the whole facility'}),
    (workflow_store.PROJECT, {'label': 'Projects',
                              'hint': 'Stored in the folder of each project'}),
]

DEFAULT_SESSION = {
    'path': '/Volumes/CoESCB/home/common/purified_ApoF_tomo_data2_processing',  #'/Volumes/CoESCB/home/common/Thermo_20250620-Sample7',
    'tomograms': 'tomostar',
    'reconstruction': 'warp_tiltseries/reconstruction',
    'picking': 'pytomOutput',
}


def _check_existing_tomo_project(ppath):
    """ Raise an error if the existing ppath is not a valid project: a folder
    with a readable default_pipeline.star (with a pipeline_general table). """
    hint = ("To avoid mistakes, provide the path of a valid existing project, "
            "or a new (non-existing) processing path to create the project "
            "folder from scratch.")

    if not os.path.isdir(ppath):
        raise Exception(f"Processing path '{ppath}' exists but is not a "
                        f"folder. {hint}")

    pipeline_star = os.path.join(ppath, 'default_pipeline.star')
    if not os.path.isfile(pipeline_star):
        raise Exception(f"Processing path '{ppath}' exists but is not a "
                        f"project: '{pipeline_star}' was not found. {hint}")

    try:
        with StarFile(pipeline_star) as sf:
            tables = sf.getTableNames()
    except Exception as e:
        raise Exception(f"Processing path '{ppath}' is not a valid project: "
                        f"can not read '{pipeline_star}' ({e}). {hint}")

    if 'pipeline_general' not in tables:
        raise Exception(f"Processing path '{ppath}' is not a valid project: "
                        f"'{pipeline_star}' has no 'pipeline_general' table. "
                        f"{hint}")


def _get_tomo_project_last_modified(processing_path):
    """Return latest mtime from .emhub/project.json or default_pipeline.star."""
    from emwrap.base.project_data import PROJECT_JSON
    processing_path = resolve_processing_path(processing_path)
    if not processing_path:
        return None
    mtimes = []
    for fname in (PROJECT_JSON, 'default_pipeline.star'):
        fpath = os.path.join(processing_path, fname)
        if os.path.exists(fpath):
            mtimes.append(os.path.getmtime(fpath))
    return max(mtimes) if mtimes else None


def _sort_tomo_entries_by_modified(entries):
    for entry in entries:
        data = entry.get('extra', {}).get('data', {})
        entry['last_modified'] = _get_tomo_project_last_modified(
            data.get('processing_path', ''))
    entries.sort(key=lambda e: e.get('last_modified') or 0, reverse=True)
    return entries


# Job counts of tomo projects for the list page, cached by the mtime of
# default_pipeline.star and .emhub/project.json: {path: (mtimes, counts)}
_TOMO_JOB_COUNTS_CACHE = {}
# Job status (pipeline or project.json) -> bucket shown in the project card
_TOMO_JOB_BUCKETS = {
    'Succeeded': 'finished', 'Running': 'running', 'Launched': 'running',
    'Scheduled': 'running', 'Failed': 'failed', 'Aborted': 'aborted',
    'Saved': 'saved'
}


def _get_tomo_project_job_counts(processing_path):
    """ Return the number of jobs of a project per bucket (finished, running,
    failed, aborted, saved) plus the total, from the pipeline processes and
    the statuses that emwrap keeps in .emhub/project.json (saved/launched).
    Only active jobs are checked for the RELION exit marker files: a cheap
    estimate for the projects list, the workflow page has the exact status. """
    from emwrap.base.project_data import PROJECT_JSON
    counts = {k: 0 for k in ('total', 'finished', 'running', 'failed',
                             'aborted', 'saved')}
    ppath = resolve_processing_path(processing_path)
    if not ppath:
        return counts
    files = [os.path.join(ppath, f)
             for f in ('default_pipeline.star', PROJECT_JSON)]
    mtimes = tuple(os.path.getmtime(f) if os.path.exists(f) else None
                   for f in files)
    cached = _TOMO_JOB_COUNTS_CACHE.get(ppath)
    if cached and cached[0] == mtimes:
        return dict(cached[1])

    statuses = {}
    try:
        if mtimes[0] is not None:
            with StarFile(files[0]) as sf:
                if 'pipeline_processes' in sf.getTableNames():
                    for row in sf.getTable('pipeline_processes'):
                        jobId = row.rlnPipeLineProcessName.rstrip('/')
                        statuses[jobId] = row.rlnPipeLineProcessStatusLabel
        if mtimes[1] is not None:
            with open(files[1]) as f:
                jobs = json.load(f).get('jobs', {})
            for jobId, status in statuses.items():
                cached_status = jobs.get(jobId, {}).get('status')
                # RELION stores saved/launched jobs as Scheduled
                if status == 'Scheduled' and cached_status in ('Saved', 'Launched'):
                    statuses[jobId] = cached_status
        # An active job may have ended: check only those (few) for the
        # RELION exit marker files
        markers = (('RELION_JOB_EXIT_SUCCESS', 'Succeeded'),
                   ('RELION_JOB_EXIT_FAILURE', 'Failed'),
                   ('RELION_JOB_EXIT_ABORTED', 'Aborted'))
        for jobId, status in statuses.items():
            if status in ('Running', 'Launched', 'Scheduled'):
                for marker, final in markers:
                    if os.path.exists(os.path.join(ppath, jobId, marker)):
                        statuses[jobId] = final
                        break
    except Exception as e:
        print(f"Error reading job counts of {ppath}: {e}", file=sys.stderr)

    for status in statuses.values():
        bucket = _TOMO_JOB_BUCKETS.get(status)
        if bucket:
            counts[bucket] += 1
        counts['total'] += 1
    _TOMO_JOB_COUNTS_CACHE[ppath] = (mtimes, dict(counts))
    return counts


def _group_tomo_projects_by_week(entries):
    """ Time sections of the tomo projects list (by last modification):
    This Week, This Month (earlier in the calendar month) and Older.
    """
    now = datetime.now()
    this_week_start = (now - timedelta(days=now.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0)
    this_month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    this_week = []
    this_month = []
    others = []

    for entry in entries:
        ts = entry.get('last_modified')
        if ts is None:
            others.append(entry)
            continue
        mtime = datetime.fromtimestamp(ts)
        if mtime >= this_week_start:
            this_week.append(entry)
        elif mtime >= this_month_start:
            this_month.append(entry)
        else:
            others.append(entry)

    return [
        ('This Week', this_week),
        ('This Month', this_month),
        ('Older', others),
    ]


# ---------------------- Tomo project workspaces ---------------------------
# Per-user groups of tomo_processing entries, kept in the user's extra:
#   user.extra['tomo_workspaces'] = [{'id': 1, 'name': 'X', 'entries': [12]}]
# An entry can be in none, one or several workspaces; they also hold
# projects shared with the user.  Removing a workspace never touches entries.
TOMO_WORKSPACES_KEY = 'tomo_workspaces'


def get_tomo_workspaces(user):
    return [dict(w) for w in (user.extra or {}).get(TOMO_WORKSPACES_KEY, [])]


def update_tomo_workspaces(workspaces, action, **attrs):
    """ Return a new workspaces list after applying the action:
    create (name, optional entries and color), rename (id, name, optional
    color), delete (id) or
    set_entry (entry_id, workspace_ids: the entry's full membership). """
    workspaces = [dict(w, entries=list(w.get('entries', [])))
                  for w in workspaces]

    def _name():
        name = (attrs.get('name') or '').strip()
        if not name:
            raise Exception("Workspace name can not be empty")
        if any(w['name'].lower() == name.lower() and w['id'] != attrs.get('id')
               for w in workspaces):
            raise Exception(f"There is already a workspace named '{name}'")
        return name

    def _get(wid):
        for w in workspaces:
            if w['id'] == wid:
                return w
        raise Exception(f"Workspace {wid} does not exist")

    def _color(w):
        # Optional color of the workspace (shown as a tag), e.g. '#3b82f6'
        color = (attrs.get('color') or '').strip()
        if color:
            if not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
                raise Exception(f"Invalid color '{color}', expected #rrggbb")
            w['color'] = color.lower()

    if action == 'create':
        wid = max((w['id'] for w in workspaces), default=0) + 1
        entries = list(dict.fromkeys(int(i) for i in attrs.get('entries', [])))
        w = {'id': wid, 'name': _name(), 'entries': entries}
        _color(w)
        workspaces.append(w)
    elif action == 'rename':
        attrs['id'] = int(attrs['id'])
        w = _get(attrs['id'])
        w['name'] = _name()
        _color(w)
    elif action == 'delete':
        w = _get(int(attrs['id']))
        workspaces.remove(w)
    elif action == 'set_entry':
        entry_id = int(attrs['entry_id'])
        wids = set(int(i) for i in attrs.get('workspace_ids', []))
        for i in wids:
            _get(i)
        for w in workspaces:
            if w['id'] in wids and entry_id not in w['entries']:
                w['entries'].append(entry_id)
            elif w['id'] not in wids and entry_id in w['entries']:
                w['entries'].remove(entry_id)
    else:
        raise Exception(f"Unknown workspace action '{action}'")

    return workspaces



# ---------------------- Benchmarks (DB-backed) ---------------------------
# A benchmark is stored as a Project with status BENCHMARK_STATUS.
#   project.extra['steps'] = [{'id': 's1', 'name': 'Motion correction'}, ...]
# Each run (processing project) is an Entry of type BENCHMARK_RUN_TYPE:
#   entry.title = run label
#   entry.extra['data'] = {'processing_path': ..., 'tomo_entry_id': ...,
#                          'steps': {step_id: [job_id, ...]}}
BENCHMARK_STATUS = 'special:benchmark'
BENCHMARK_RUN_TYPE = 'benchmark_run'


def _job_run_seconds(runInfo):
    """ Return elapsed seconds (and running flag) from a job's info.json run. """
    if not runInfo:
        return 0, False
    if elapsed := runInfo.get('elapsed'):
        try:
            return Pretty.parse_timedelta(elapsed.split('.')[0]).total_seconds(), False
        except Exception:
            pass
    start, end = runInfo.get('start'), runInfo.get('end')
    try:
        if start:
            startDt = Pretty.parse_datetime(start.split('.')[0])
            endDt = Pretty.parse_datetime(end.split('.')[0]) if end else datetime.now()
            return max((endDt - startDt).total_seconds(), 0), not end
    except Exception:
        pass
    return 0, False


def load_benchmark_run_jobs(processing_path):
    """ Load the jobs of a processing project with the timing of
    their last run (from each job's info.json). """
    from emwrap.base import ProjectManager

    path = resolve_processing_path(processing_path)
    if not path or not os.path.exists(path):
        raise Exception(f"Processing path '{processing_path}' does not exist")

    pm = ProjectManager(path, verbose=0)
    jobs = []
    for job in pm.get_workflow().jobs():
        runs = pm.getJobRuns(job)
        last = runs[-1] if runs else {}
        seconds, running = _job_run_seconds(last)
        alias = job['alias']
        jobs.append({
            'id': job.id,
            'type': job['jobtype'],
            'alias': alias if alias and alias != 'None' else '',
            'status': job['status'],
            'start': last.get('start') or '',
            'end': last.get('end') or '',
            'seconds': seconds,
            'running': running,
        })
    return jobs


def register_content(dc):

    def _workflow_editor(**kwargs):
        """ WorkflowEditor of the workflow selected by the request args:
        workflow_id, category (builtin, site or project) and entry_id (the
        tomo_processing entry of a project workflow). Return the editor
        and the args to send back when saving. """
        from emhub.blueprints.api import workflow_editor_folder
        from emhub.data.workflow_widget import WorkflowEditor

        args = {'workflow_id': kwargs['workflow_id'],
                'category': workflow_store.check_category(kwargs.get('category'))}
        if args['category'] == workflow_store.PROJECT:
            args['entry_id'] = kwargs.get('entry_id')
        editor = WorkflowEditor(args['workflow_id'],
                                folder=workflow_editor_folder(**args))
        return editor, args

    def _workflow_source(args):
        """ Label of where a workflow is stored, for the editor pages. """
        info = dict(WORKFLOW_GROUPS)[args['category']]
        source = {'category': args['category'], 'label': info['label'], 'title': ''}
        if args['category'] == workflow_store.BUILTIN:
            # Its site copy is used instead (and is the one to edit)
            site_dir = ProcessingConfig.get_site_workflows_dir()
            if site_dir and os.path.exists(
                    os.path.join(site_dir, f"{args['workflow_id']}.json")):
                source['label'] += ' (overridden by site)'
        if entry_id := args.get('entry_id'):
            if entry := dc.app.dm.get_entry_by(id=entry_id):
                data = entry.extra.get('data', {})
                source['title'] = entry.title or os.path.basename(
                    data.get('processing_path', '').rstrip('/'))
                source['entry_id'] = entry_id
        return source

    def _get_workflow_widget_data(**kwargs):
        editor, args = _workflow_editor(**kwargs)
        data = editor.get_widget_data(workflow_args=args)

        from emhub.data.widget_menu import get_widget_menu, fix_widget_menu_icons

        pmenu = get_widget_menu()
        fix_widget_menu_icons(pmenu)

        data['menu'] = pmenu
        data['workflow_args'] = args
        data['workflow_source'] = _workflow_source(args)
        return data

    def _project_workflow_entries():
        """ The tomo_processing entries of the projects listed in the
        Workflows page: all for managers, the visible ones for others. """
        if dc.app.user.is_manager:
            return dc.app.dm.get_entries(condition="type='tomo_processing'")
        data = dc.get_data('pseudo_projects', entry_type='tomo_processing',
                           project_type='processing_tomo')
        ids = {e['id'] for entries in data['pseudo_projects'].values() for e in entries}
        ids.update(e['id'] for e in data['shared_projects'])
        return [e for e in (dc.app.dm.get_entry_by(id=i) for i in ids) if e]

    @dc.content
    def processing_tomo_workflows(**kwargs):
        """ Workflows page: the workflows by where they are stored, as in the
        load/export dialogs of the project widget (built-in, site and the
        projects with workflows), or the editor of one with workflow_id. """
        if kwargs.get('workflow_id'):
            return _get_workflow_widget_data(**kwargs)

        from emhub.blueprints.api import workflow_editor_folder
        from emhub.data.workflow_widget import project_workflows_folder
        groups = []
        for category, info in WORKFLOW_GROUPS:
            if category == workflow_store.PROJECT:
                continue
            folder = (ProcessingConfig.get_workflows_dir()
                      if category == workflow_store.BUILTIN
                      else workflow_editor_folder(category=category))
            groups.append(dict(info, id=category, folder=folder,
                               workflows=workflow_store.list_workflows(folder, category)))
        # A site workflow with the id of a built-in one overrides it (only
        # with a site config folder: the inline EMWRAP_CONFIG has none)
        if ProcessingConfig.get_site_workflows_dir():
            builtin, site = groups[0]['workflows'], groups[1]['workflows']
            site_ids = {wf['id'] for wf in site}
            builtin_ids = {wf['id'] for wf in builtin}
            for wf in builtin:
                wf['overridden'] = wf['id'] in site_ids
            for wf in site:
                wf['overrides'] = wf['id'] in builtin_ids

        projects = []
        for e in _project_workflow_entries():
            path = e.extra.get('data', {}).get('processing_path', '')
            if not path:
                continue
            folder = project_workflows_folder(path)
            if workflows := workflow_store.list_workflows(folder, workflow_store.PROJECT):
                projects.append({
                    'entry_id': e.id,
                    'title': e.title or os.path.basename(path.rstrip('/')),
                    'path': path,
                    'folder': folder,
                    'workflows': workflows,
                })
        projects.sort(key=lambda p: p['title'].lower())
        groups.append(dict(dict(WORKFLOW_GROUPS)[workflow_store.PROJECT],
                           id=workflow_store.PROJECT, projects=projects,
                           workflows=[w for p in projects for w in p['workflows']]))

        return {'workflow_groups': groups}

    @dc.content
    def emhub_environment(**kwargs):
        """ Configuration > Environment: the Python environment and the
        variables read when EMhub starts (changing them needs a restart). """
        if not dc.app.user.is_manager:
            raise Exception("Invalid access")

        from emwrap.base.config_view import get_environment_rows

        python_rows = python_env_rows(dc.app.instance_path)
        try:
            config_rows = get_environment_rows()
        except Exception as e:
            config_rows = [{'label': 'EMWRAP_CONFIG', 'value': '', 'status': 'error',
                            'status_label': 'Error', 'details': str(e)}]
        return {'environment_rows': config_rows + python_rows,
                'python_env_rows': python_rows}

    @dc.content
    def emwrap_config(**kwargs):
        """ Configuration > EMwrap: the config by layers (effective =
        built-in + site, see emwrap.base.config_view), with the
        files of each layer (forms, workflows, scripts). Admins can edit
        the site layer (see emwrap.base.config_edit). """
        if not dc.app.user.is_manager:
            raise Exception("Invalid access")

        from emhub.data.widget_menu import _find_package_for_job
        from emwrap.base.config_check import get_queue_presets
        from emwrap.base.config_view import get_config_view

        view = get_config_view()
        effective = view['layers'][0]
        if not effective['error']:
            # The section of the processing menu of each job
            packages = ProcessingConfig.get_packages()
            for row in effective['sections']['jobs']:
                row['package'] = _find_package_for_job(row['name'], packages)

        emh_home = os.environ.get('EMH_HOME', '')
        return {'config_view': view,
                # Editing the site config and its files: admins only
                'can_edit': dc.app.user.is_admin,
                'queue_presets': get_queue_presets(),
                'emh_home': emh_home if os.path.isdir(emh_home) else ''}

    @dc.content
    def emwrap_workflow_overview(**kwargs):
        if not dc.app.user.is_manager:
            raise Exception("Invalid access")

        editor, args = _workflow_editor(**kwargs)
        workflow_def = editor.load()

        return {
            'workflow_id': args['workflow_id'],
            'workflow_args': args,
            'workflow_file': os.path.basename(editor.workflow_path),
            'workflow_name': workflow_def.get('name', args['workflow_id']),
            'workflow_description': workflow_def.get('description', ''),
            'workflow_jobs': workflow_def.get('jobs', [])
        }

    @dc.content
    def project_widget_workflow(**kwargs):
        if not dc.app.user.is_manager:
            raise Exception("Invalid access")

        return _get_workflow_widget_data(**kwargs)

    @dc.content
    def tomo_session(**kwargs):
        """ Page of a tomography processing project: the emflow widget. """
        if tsId := kwargs.get('tomo_session_id', None):
            if tp := dc.app.dm.get_entry_by(id=tsId):
                data = tp.extra['data']
                path = resolve_processing_path(data['processing_path'])
                title = tp.title or data.get('title') or os.path.basename(path.rstrip('/'))
                # Header of the emflow project page (mountProjectPage header):
                # the user's workspaces with this project are its tags
                tags = [{'name': w['name'], 'color': w.get('color', '')}
                        for w in get_tomo_workspaces(dc.app.user)
                        if int(tsId) in w.get('entries', [])]
                info = ''
                if mtime := _get_tomo_project_last_modified(data['processing_path']):
                    dt = datetime.fromtimestamp(mtime)
                    fmt = '%b %d' if dt.year == datetime.now().year else '%b %d, %Y'
                    info = f"last activity {dt.strftime(fmt)}"
                data = {
                    'tomo_session': {
                        'path': path,
                        'title': title,
                    },
                    'tomo_session_id': tsId,
                    'tomo_header': {
                        'entry_id': tp.id,
                        'project_id': tp.project_id,
                        'title': title,
                        'path': data['processing_path'],
                        'tags': tags,
                        'info': info,
                    },
                }
                data.update(dc.get_data('project_widget', entry_id=tsId, **kwargs))
                return data
            else:
                raise Exception(f"Can load tomography session: {tsId}")
        else:
            raise Exception("Expecting tomo_session_id as argument.")

    @dc.content
    def tomo_picking(**kwargs):
        return projects_list(**kwargs)

    @dc.content
    def entry_tomo_processing_validate(entry):
        e = entry.json()
        data = e['extra']['data']
        # Absolute or ~ (expanded) paths only: relative ones would be taken
        # from the folder where the server runs
        ppath = absolute_project_path(data.get('processing_path'),
                                      'Processing path')
        dpath = absolute_project_path(data.get('data_path'), 'Data path')

        if not ppath:
            raise Exception(f"Processing path can not be empty.")

        if os.path.exists(ppath):
            # Registering an existing project: its data is already linked,
            # a data path here would be ignored and could be misleading.
            # Only on creation (no id yet): entries created with a new
            # project folder keep their data_path and must stay editable.
            if dpath and entry.id is None:
                raise Exception(
                    f"Processing path '{ppath}' already exists, so it is "
                    f"registered as an existing project and the data path "
                    f"must be empty. Remove the data path, or use a new "
                    f"(non-existing) processing path to create a project "
                    f"linked to that data.")

            _check_existing_tomo_project(ppath)

        else:
            # Only require the data path if the project path does not exist
            if not dpath:
                raise Exception(f"Data path is required to create a new project.")

            if not os.path.exists(dpath):
                raise Exception(f"Data path '{dpath}' does not exist!")

            parent_path = os.path.dirname(ppath)
            if not os.path.exists(parent_path):
                raise Exception(f"Parent path '{parent_path}' does not exist!")
            # Create a new project in the parent path
            os.makedirs(ppath)
            from emwrap.base import ProjectManager
            pm = ProjectManager(ppath, create=True)            
            os.symlink(dpath, os.path.join(ppath, 'data'))


    @dc.content
    def entry_tomo_processing_content(**kwargs):
        return {}

    @dc.content
    def pseudo_projects(**kwargs):
        entry_type = kwargs['entry_type']
        project_type = f"special:{kwargs.get('project_type', entry_type)}"

        dm = dc.app.dm  # shortcut
        uid = dc.app.user.id
        user_projects = dm.get_projects(condition=f"user_id={uid}")
        projects = set(p.id for p in user_projects)
        entries = dm.get_entries(condition=f"type='{entry_type}'", asJson=True)
        # Group entries by project
        pseudo_projects = defaultdict(lambda: [])
        shared_projects = []
        default_project_id = None

        def _title(e):
            data = e['extra']['data']
            e['title'] = e['title'] or os.path.basename(data.get('processing_path', ''))
            return e


        for e in entries:
            pid = e['project_id']
            if pid in projects:
                pseudo_projects[pid].append(_title(e))
                default_project_id = pid
            else:
                data = e['extra'].get('data', {})
                shared = data.get('share_table', [])
                if any(r['user_email'] == dc.app.user.email for r in shared):
                    shared_projects.append(_title(e))

        # If there are no current tomography entries,
        # let's create a default project
        if default_project_id is None:
            for p in user_projects:
                if p.status == project_type:
                    default_project_id = p.id
                    break

            if default_project_id is None:
                defaultTomoProject = dm.create_project(
                    user_id=uid,
                    status=project_type,
                    user_can_edit=True,
                    is_confidential=False,
                    title=f"Default Project for {entry_type} entries",
                    description=""
                )
                default_project_id = defaultTomoProject.id

            pseudo_projects[default_project_id] = []

        return {
            'pseudo_projects': pseudo_projects, 
            'shared_projects': shared_projects,
            'default_project_id': default_project_id
        }

    @dc.content
    def processing_tomo_list(**kwargs):
        kwargs['entry_type'] = 'tomo_processing'
        kwargs['project_type'] = 'processing_tomo'
        data = dc.get_data('pseudo_projects', **kwargs)

        my_entries = []
        for project_entries in data['pseudo_projects'].values():
            my_entries.extend(project_entries)

        _sort_tomo_entries_by_modified(my_entries)
        data['my_project_sections'] = _group_tomo_projects_by_week(my_entries)

        shared_projects = data['shared_projects']
        _sort_tomo_entries_by_modified(shared_projects)
        data['shared_projects'] = shared_projects

        # Workspaces of the user, with only the entries visible in this page
        visible = {e['id'] for e in my_entries + shared_projects}
        workspaces = get_tomo_workspaces(dc.app.user)
        entry_ws = defaultdict(list)
        for w in workspaces:
            w['entries'] = [i for i in w.get('entries', []) if i in visible]
            for i in w['entries']:
                entry_ws[i].append(w['id'])
        for e in my_entries + shared_projects:
            e['workspace_ids'] = entry_ws.get(e['id'], [])
            e['jobs'] = _get_tomo_project_job_counts(
                e['extra'].get('data', {}).get('processing_path', ''))
        data['workspaces'] = workspaces
        data['num_projects'] = len(visible)

        # All the projects of the page once (mine first, then shared with
        # me), most recent first, with their week section and a short date
        now = datetime.now()
        tomo_entries, seen = [], set()
        for shared, entries in ((False, my_entries), (True, shared_projects)):
            for e in entries:
                if e['id'] not in seen:
                    seen.add(e['id'])
                    e['shared'] = shared
                    tomo_entries.append(e)
        tomo_entries.sort(key=lambda e: e.get('last_modified') or 0, reverse=True)
        for label, entries in _group_tomo_projects_by_week(tomo_entries):
            for e in entries:
                e['week'] = label
                ts = e.get('last_modified')
                if ts:
                    dt = datetime.fromtimestamp(ts)
                    fmt = '%b %d' if dt.year == now.year else '%b %d, %Y'
                    e['last_modified_str'] = dt.strftime(fmt)
                else:
                    e['last_modified_str'] = ''
        data['tomo_entries'] = tomo_entries
        data['week_labels'] = [l for l, _ in _group_tomo_projects_by_week([])]

        return data

    @dc.content
    def processing_tomo(**kwargs):
        kwargs['content_id'] = 'project_form'
        return dc.get(**kwargs)

    @dc.content
    def fsc_plot(**kwargs):
        fscStar = kwargs['path']
        table = StarFile.getTableFromFile('', fscStar, guessType=False)
        resolution = []
        fscSeries = []
        fscSeriesDict = {}
        fscLabels = ['wrpFSCUnmasked', 'wrpFSCRandomized', 'wrpFSCCorrected', 'wrpFSCMasked']
        for label in fscLabels:
            s = {"name": label, "data": []}
            fscSeriesDict[label] = s
            fscSeries.append(s)
        
        for row in table[1:]:
            r = float(row.wrpResolution)
            if r < 20:
                resolution.append(r)
                for label in fscLabels:
                    # [x, y] pairs so Highcharts can use resolution on x-axis
                    fscSeriesDict[label]['data'].append([r, float(getattr(row, label))])

        return {
            'fsc_series': fscSeries,
            'resolution': resolution
        }

    # ---------------------- Benchmarks (DB-backed) ---------------------------
    def _benchmark_runs(project):
        return sorted((e for e in project.entries if e.type == BENCHMARK_RUN_TYPE),
                      key=lambda e: e.id)

    @dc.content
    def benchmarks(**kwargs):
        """ List of benchmarks (Projects with status BENCHMARK_STATUS). """
        dm = dc.app.dm
        user = dc.app.user
        result = []
        for p in dm.get_projects(condition=f'status="{BENCHMARK_STATUS}"'):
            result.append({
                'id': p.id,
                'title': p.title,
                'description': p.description or '',
                'user': p.user.name if p.user else '',
                'date': p.date,
                'steps': [s['name'] for s in p.extra.get('steps', [])],
                'runs': [e.title for e in _benchmark_runs(p)],
                'can_edit': user.can_edit_project(p),
            })
        result.sort(key=lambda b: b['id'], reverse=True)
        return {
            'benchmarks': result,
            'can_create': dm.user_can_create_projects(user),
        }

    @dc.content
    def benchmark(**kwargs):
        """ Benchmark page: timings of each step (one or more jobs)
        for each run (processing project) of the benchmark. """
        dm = dc.app.dm
        user = dc.app.user
        project = dm.get_project_by(id=int(kwargs['benchmark_id']))
        if project is None or project.status != BENCHMARK_STATUS:
            raise Exception(f"Invalid benchmark id: {kwargs['benchmark_id']}")

        steps = [{'id': s['id'], 'name': s['name']}
                 for s in project.extra.get('steps', [])]
        runs = []
        for e in _benchmark_runs(project):
            data = e.extra.get('data', {})
            run = {
                'id': e.id,
                'label': e.title,
                'processing_path': data.get('processing_path', ''),
                'tomo_entry_id': data.get('tomo_entry_id', None),
                'steps': data.get('steps', {}),
                'jobs': [],
                'error': '',
                'step_times': [],
                'total': 0
            }
            try:
                run['jobs'] = load_benchmark_run_jobs(run['processing_path'])
            except Exception as ex:
                run['error'] = str(ex)

            jobsDict = {j['id']: j for j in run['jobs']}
            for s in steps:
                sjobs = [jobsDict.get(jid, {'id': jid, 'type': '', 'alias': '',
                                            'seconds': 0, 'missing': True})
                         for jid in run['steps'].get(s['id'], [])]
                seconds = sum(j['seconds'] for j in sjobs)
                run['step_times'].append({'seconds': seconds, 'jobs': sjobs})
                run['total'] += seconds
            runs.append(run)

        # Tomography processing projects that can be added as runs
        tomo_entries = []
        for e in dm.get_entries(condition=f"type='tomo_processing'"):
            p = e.project
            if user.is_manager or (p and user.can_edit_project(p)):
                ppath = e.extra.get('data', {}).get('processing_path', '')
                tomo_entries.append({
                    'id': e.id,
                    'title': e.title or os.path.basename(Path.rmslash(ppath)),
                    'processing_path': ppath
                })

        return {
            'benchmark': {
                'id': project.id,
                'title': project.title,
                'description': project.description or '',
                'extra': project.extra,
            },
            'steps': steps,
            'runs': runs,
            'tomo_entries': tomo_entries,
            'can_edit': user.can_edit_project(project),
            'run_entry_type': BENCHMARK_RUN_TYPE,
        }

    # FIXME: More benchmark_ functions to a separate place
    def get_benchmarks():
        return dc.app.dm.get_config('benchmarks')['benchmarks']

    def get_benchmark_by_id(benchmark_id):
        for bname, benchmark in get_benchmarks().items():
            if benchmark_id == benchmark['id']:
                return bname, benchmark

    @dc.content
    def benchmark_sessions_list(**kwargs):
        return {
            'benchmarks': get_benchmarks()
        }

    @dc.content
    def benchmark_session(**kwargs):
        data = {}
        if bid := kwargs.get('benchmark_session_id', ''):
            bname, benchmark = get_benchmark_by_id(bid)
            data = benchmark_session_content(benchmark_session=json.dumps(benchmark))
            data['title'] = bname

        return data

    def _usage_series_csv(csv_file):
        """ GPU utilization series from a ResourceMonitor CSV file
        (profile_NNN.csv). It only has the seconds since the start, which
        is taken as the file modification time (its last row) minus the
        last of them. """
        import csv
        with open(csv_file, newline='') as f:
            rows = list(csv.DictReader(f))
        gpus = [c[:-5] for c in (rows[0] if rows else {}) if c.startswith('gpu') and c.endswith('_util')]
        series = {g: {'name': g.replace('gpu', 'gpu-'), 'id': g, 'data': []} for g in gpus}
        tseries = {'name': 'total', 'id': 'total', 'data': []}
        if rows:
            start = os.path.getmtime(csv_file) - float(rows[-1]['time'])
            for row in rows:
                ts = (start + float(row['time'])) * 1000
                total = 0
                for g in gpus:
                    u = float(row[f'{g}_util'] or 0)
                    total += u
                    series[g]['data'].append([ts, u])
                tseries['data'].append([ts, total])
        return [tseries] + list(series.values())

    def _usage_series_json(json_file):
        """ GPU utilization series from the JSON file of the old
        emtools GpuMonitor (gpu_monitor_NNN.json). """
        series = None
        tseries = {'name': 'total', 'id': 'total', 'data': []}
        with open(json_file) as f:
            gpu_usage = json.load(f)
            for row in gpu_usage['rows']:
                tsStr, rowData = row
                ts = Pretty.parse_datetime(tsStr.split('.')[0]).timestamp() * 1000
                if not series:
                    series = [{
                        'name': f"gpu-{g}",
                        'id': f"gpu-{g}",
                        'data': []
                    } for g in rowData]
                t = 0
                for g, values in rowData.items():
                    try:
                        u = float(values[0])
                    except:
                        u = 0
                    t += u
                    series[int(g)]['data'].append([ts, u])
                tseries['data'].append([ts, t])
        return [tseries] + (series or [])

    @dc.content
    def benchmark_usage_plot(**kwargs):
        usage_file = kwargs['file_path']
        if usage_file.endswith('.csv'):
            series = _usage_series_csv(usage_file)
        else:
            series = _usage_series_json(usage_file)
        return {'plot': {'series': series}}

    @dc.content
    def benchmark_session_content(**kwargs):
        benchmark = json.loads(kwargs['benchmark_session'])
        series = []
        categories = None

        def _elapsed(s):
            if s['START'] and s['END']:
                start = Pretty.parse_datetime(s['START'])
                end = Pretty.parse_datetime(s['END'])
                return (end - start).seconds / 60
            else:
                return 0

        for r in benchmark['runs']:
            series.append({
                'name': r['label'],
                'data': [_elapsed(s) for s in r['steps']]})
            categories = [s['JOBNAME'] for s in r['steps']]
            for s in r['steps']:
                # Usage file of the step: ResourceMonitor CSV (profile_NNN.csv)
                # or the old GpuMonitor JSON (gpu_monitor_NNN.json)
                for usage_file in [s['JOBID'].replace('job', 'profile_') + '.csv',
                                   s['JOBID'].replace('job', 'gpu_monitor_') + '.json']:
                    if os.path.exists(os.path.join(r.get('path', ''), usage_file)):
                        s['gpu_monitor'] = usage_file
                        break

        return {
            'benchmark': benchmark,
            'plot': {
                'series': series,
                'categories': categories
            }
        }
