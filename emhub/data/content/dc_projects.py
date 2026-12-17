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
Register content functions related to Sessions
"""
import json
import os
import flask
import datetime as dt

from emtools.utils import Path
from emtools.image import Thumbnail


from .dc_issues import issue_pending, resource_type
from emhub.data.resource_categories import get_categories, group_by_category
from . import issue_insights


def register_content(dc):

    @dc.content
    def projects_list(**kwargs):
        if 'stats' not in kwargs:
            kwargs['stats'] = True
        return dc.get_user_projects(dc.app.user, **kwargs)

    @dc.content
    def projects_list_table(**kwargs):
        return projects_list(**kwargs)

    @dc.content
    def project_form(**kwargs):
        dm = dc.app.dm
        project_id = kwargs['project_id']
        if project_id:
            project = dm.get_project_by(id=project_id)
        else:
            user = dc.app.user
            now = dm.now()
            project = dm.Project(status='active',
                                 date=now,
                                 last_update_date=now,
                                 last_update_user_id=user.id,
                                 title='',
                                 description='',
                                 extra={'user_can_edit': True})
            if not user.is_manager:
                project.creation_user = project.user = user

        return {
            'project': project,
            'pi_labs': dc.get_pi_labs(all=True),
            'statuses': _project_statuses(project),
            # Color of the status badge, e.g. in config:projects
            # "status_colors": {"in_preparation": "warning"}
            'status_color': {'active': 'success',
                             **(dm.get_config('projects').get('status_colors', None) or {})
                             }.get(project.status, ''),
            'summary': _project_form_summary(project)
        }

    def _project_statuses(project):
        """ Status choices of the project dialog: the known ones plus the
        current status (e.g. 'special:logbook') if it is not one of them. """
        statuses = list(dc.app.dm.Project.STATUS)
        if project.status and project.status not in statuses:
            statuses.append(project.status)
        return statuses

    def _project_form_summary(project):
        """ Counts shown in the Status panel of the project dialog (None for
        a new project). 'samples' is None if samples are not shown (see
        dc.samples_config). """
        if not project.id:
            return None
        entries = list(project.entries)
        samples_config = dc.samples_config()
        return {
            'entries': len(entries),
            'samples': (len([e for e in entries if e.type == 'sample'])
                        if samples_config is not None else None),
            'samples_required': dc.samples_required(samples_config),
            'bookings': len(list(project.bookings)),
        }

    @dc.content
    def project_details(**kwargs):
        user = dc.app.user  # shortchut
        dm = dc.app.dm  # shortcut

        project = dm.get_project_by(id=kwargs['project_id'])

        if project is None:
            raise Exception("Invalid Project Id %s" % kwargs['project_id'])

        if not (user.can_edit_project(project) or user.same_pi(project.user)):
            raise Exception("You do not have permissions to see this project")

        config = dm.get_config('projects')
        project_perms = dm.get_config('permissions')['projects']

        # Keep resources and projects loaded (one query each), so lookups
        # by id below and in the template (s.project, b.resource) are free
        resources = dm.get_resources()
        projects = dm.get_projects()

        def ekey(e):
            if isinstance(e, dm.Booking):  # e.type == 'booking':
                return e.start, e.start
            else:
                return e.date, e.creation_date

        def _update(e):
            """ Format entries depending on their type.
            Hardcoded for now :(
            """
            if e.type == 'access_microscopes':
                t = 'Incomplete Request (select microscope)'
                data = e.extra['data']
                if micid := data.get('microscope_id', None):
                    mic = dm.get_resource_by(id=int(micid))
                    if mic:
                        t = f"Request for {mic.name}"
                        if sample := data.get('sample_name', None):
                            t += f": {sample}"
                e.title = t
            return e

        entries = [_update(e) for e in project.entries]

        # Entries locked by their form config (e.g. a Sample Description
        # with status 'Ready'), only managers can modify or delete them
        locks = {t: dm.get_entry_lock(t) for t in {e.type for e in entries}}
        locked_entries = {e.id for e in entries
                          if locks[e.type] and dm.is_entry_locked(e, locks[e.type])}

        # Find all sessions related to this project and their bookings
        bookings = set()

        def _new_booking(b):
            return b.type == 'booking' and b.id not in bookings

        # Compare project ids instead of loading s.project per session
        project_bookings = list(project.bookings)
        project_bookings_by_id = {b.id: b for b in project_bookings}
        sessions = dm.get_sessions()
        session_projects = dm.get_session_project_ids(sessions)

        project_sessions = [s for s in sessions
                            if session_projects[s.id] == project.id]

        for s in project_sessions:
            # Booking may be from another project if the session
            # project_id was set explicitly
            b = project_bookings_by_id.get(s.booking_id) or s.booking
            if b is not None and _new_booking(b):
                entries.append(b)
                bookings.add(b.id)

        entries.extend([b for b in project_bookings if _new_booking(b)])
        entries.sort(key=ekey, reverse=True)

        # Fill b.session of the listed bookings from the sessions already
        # loaded (instead of a query per booking in the template)
        dm.preload_bookings_sessions(
            [e for e in entries if isinstance(e, dm.Booking)], sessions)

        return {
            'project': project,
            'entries': entries,
            'config': config,
            'user_can_edit_entry': project_perms.get('user_can_edit_entry', False),
            'locked_entries': locked_entries,
            'summary': _project_summary(project_sessions, entries)
        }

    def _project_summary(sessions, entries):
        """ Summary of the project: sample entries (None if samples are
        not shown, see dc.samples_config) and, per instrument, the number
        of sessions, images and data size. """
        instruments = {}
        total = {'sessions': 0, 'images': 0, 'size': 0}

        for s in sessions:
            r = s.resource
            name = r.name if r else 'Unknown'
            if name not in instruments:
                instruments[name] = {
                    'resource': r, 'sessions': 0, 'images': 0, 'size': 0}
            values = {'sessions': 1, 'images': s.images or 0,
                      'size': s.total_size or 0}
            for row in (instruments[name], total):
                for k, v in values.items():
                    row[k] += v

        samples_config = dc.samples_config()
        samples = None
        if samples_config is not None:
            samples = [dc.sample_info(e, samples_config) for e in entries
                       if getattr(e, 'type', None) == 'sample']

        return {
            'instruments': [instruments[k] for k in sorted(instruments)],
            'total': total,
            'samples': samples,
            'samples_required': dc.samples_required(samples_config)
        }

    @dc.content
    def entry_form(**kwargs):
        dm = dc.app.dm
        user_id = dc.app.user.id
        now = dm.now()
        entry_id = kwargs['entry_id']
        read_only = bool(int(kwargs.pop('read_only', 0)))

        if entry_id:
            entry = dm.get_entry_by(id=entry_id)
            if kwargs.get('copy_entry', False):
                entry.id = None
                entry.title = "Copy of " + entry.title
                entry.creation_date = now
                entry.creation_user_id = user_id
                entry.last_update_date = now
                entry.last_update_user_id = user_id
        else:
            project_id = kwargs['entry_project_id']
            project = dm.get_project_by(id=project_id)

            entry = dm.Entry(date=now,
                             creation_date=now,
                             creation_user_id=user_id,
                             last_update_date=now,
                             last_update_user_id=user_id,
                             type=kwargs['entry_type'],
                             project=project,
                             title='',
                             description='',
                             extra={})

        project = entry.project

        # Locked entries (e.g. Sample Description 'Ready') are read-only
        # for non-managers
        if (entry.id and not dc.app.user.is_manager
                and dm.is_entry_locked(entry)):
            read_only = True

        entry_config = dm.get_entry_config(entry.type)
        form_id = "entry_form:%s" % entry.type
        form = dm.get_form_by(name=form_id)
        # Default config for the form
        form_config = {
            'show_title': True,
            'show_desc': True,
            'show_date': True,
        }
        entry_label = entry_config['label']

        data = {}

        if form:
            form_data = entry.extra.get('data', {})
            if preload := kwargs.get('data'):
                if isinstance(preload, str):
                    preload = json.loads(preload)
                form_data = {**form_data, **preload}
            dc.set_form_values(form, form_data)
            if 'config' in form.definition:
                form_config = {**form_config, **form.definition['config']}
            dc.load_form_content(form, data)
            if project.status == dc.INVENTORY_STATUS:
                data['inventory_items'] = dc.get_inventory_items_with_operations(
                    project)
            entry_label = entry_label or form.definition['title']

        definition = None if form is None else form.definition
        if (definition is not None and entry.type == 'inventory_item'
                and project.status == dc.INVENTORY_STATUS):
            definition = dc.inventory_item_form_definition(
                project, definition, entry.extra.get('data', {}))

        data.update({
            'entry': entry,
            'entry_type_label': entry_label,
            'definition': definition,
            'form_config': form_config,
            'read_only': read_only
        })

        return data

    @dc.content
    def entry_report(**kwargs):
        dm = dc.app.dm
        entry_id = kwargs['entry_id']
        entry = dm.get_entry_by(id=entry_id) if entry_id else None

        if entry is None:
            raise Exception("Please provide a valid Entry id. ")

        formDef = dm.get_form_definition(entry.type)
        entry_config = formDef.get('config', {})

        if dialog := _entry_dialog_of(entry.type, entry_config):
            # Entry types with their own dialog (e.g. issues) show it,
            # with the close button in its title header
            data = dc.get(content_id=dialog, entry_id=entry.id)
            data['report_dialog'] = f'{dialog}.html'
        elif report := entry_config.get('report', None):
            # Name of the report content (some forms have it with .html)
            report = report.removesuffix('.html')
            kwargs['content_id'] = report
            data = dc.get(**kwargs)
            data['template'] = f'{report}.html'
        else:
            raise Exception("There is no Report associated with this Entry. ")

        return data

    def _entry_dialog_of(entry_type, form_config):
        """ Content of the dialog of an entry type: 'dialog' in its form
        config, or the one registered in dc.entry_dialogs (e.g. issues). """
        return (form_config.get('dialog')
                or getattr(dc, 'entry_dialogs', {}).get(entry_type))

    @dc.content
    def entry_dialog(**kwargs):
        """ Dialog of an entry (see showEntryDialog in emhub_forms.js): the
        content in 'dialog' of the entry form config (or dc.entry_dialogs),
        with its template, if the entry type has one (e.g.
        'issue_report_entry' for issues),
        otherwise the generic entry form, or the report to view an entry
        (mode 'view') when the form config has one.
        The template to include is returned in 'dialog_template'. """
        dm = dc.app.dm
        entry = None
        if entry_id := int(kwargs.get('entry_id') or 0):
            entry = dm.get_entry_by(id=entry_id)
            if entry is None:
                raise Exception(f"Invalid entry id: {entry_id}")
        entry_type = entry.type if entry else kwargs.get('entry_type')
        config = dm.get_form_definition(entry_type).get('config', {})
        args = {'entry_id': entry_id or None,
                'entry_project_id': kwargs.get('entry_project_id'),
                'entry_type': entry_type}

        if dialog := _entry_dialog_of(entry_type, config):
            content_id = dialog
        elif entry and kwargs.get('mode') == 'view' and config.get('report'):
            content_id = 'entry_report'
        else:
            content_id = 'entry_form'
            args['read_only'] = kwargs.get('read_only', 0)
        data = dc.get(content_id=content_id, **args)
        data['dialog_template'] = f'{content_id}.html'
        return data

    @dc.content
    def file_preview(**kwargs):
        filepath = kwargs['file_path']
        filename = os.path.basename(filepath)

        if not os.path.exists(filepath):
            raise Exception("File does not exist. Make you have uploaded it before displaying.")

        thumb = Thumbnail(output_format='base64', max_size=(1024, 1024))

        filetype = 'unknown'
        filedata = ''

        if Path.isImage(filename):
            filetype = 'image'
            filedata = 'data:image/%s;base64, ' + thumb.from_path(filepath)
        elif Path.isText(filename):
            filetype = 'text'
            with open(filepath) as f:
                filedata = f.read()

        data = {
            'file_title': kwargs.get('title', ''),
            'file_data': filedata,
            'file_download': '',  # FIXME: Add download url for non-entry files
            'filename': filename,
            'filetype': filetype
        }
        if entry_id := int(kwargs.get('entry', 0)):
            data['file_download'] = flask.url_for('images.entry', entry=entry_id,
                                                  file=filename, attachment=1)

        return data

    @dc.content
    def entry_file_preview(**kwargs):
        dm = dc.app.dm
        entry_id = int(kwargs['entry'])
        entry = dm.get_entry_by(id=entry_id)
        filename = kwargs['file']
        filepath = dm.get_entry_path(entry, filename)
        kwargs['file_path'] = filepath
        return file_preview(**kwargs)

    @dc.content
    def applications(**kwargs):
        dataDict = dc.get(content_id='raw_applications_list')
        dataDict['template_statuses'] = ['preparation', 'active', 'closed']
        dataDict['template_selected_status'] = kwargs.get('template_selected_status', 'active')
        dataDict['templates'] = [{'id': t.id,
                                  'title': t.title,
                                  'description': t.description,
                                  'status': t.status,
                                  'iuid': t.extra.get('portal_iuid', 'no'),
                                  'code_prefix': t.code_prefix
                                  }
                                 for t in dc.app.dm.get_templates()]

        return dataDict

    @dc.content
    def application_form(**kwargs):
        dm = dc.app.dm  # shortcut

        if 'application_id' in kwargs:
            app = dm.get_application_by(id=kwargs['application_id'])
        else:  # New Application
            template = dm.get_template_by(id=kwargs['template_id'])
            appCode = ''
            if template.code_prefix:
                code_prefix = template.code_prefix.upper()
                # Try to figure out an autonumbering based on the template
                # code prefix and existing applications
                max_code = 0
                for a in dm.get_applications():
                    code = a.code
                    if code.startswith(code_prefix):
                        try:
                            max_code = max(max_code, int(code[3:]))
                        except:
                            pass
                appCode = '%s%05d' % (code_prefix, max_code + 1)

            app = dm.Application(code=appCode,
                                 title='', alias='', description='',
                                 creator=dc.app.user,
                                 resource_allocation=dm.Application.DEFAULT_ALLOCATION,
                                 extra={})

        # Microscopes info to set up some permissions on the Application form
        mics = [{'id': r.id,
                 'name': r.name,
                 'noslot': app.no_slot(r.id),
                 } for r in dm.get_resources() if r.is_microscope]

        # Check which PIs are in the application
        in_app = set(pi.id for pi in app.pi_list)

        return {'application': app,
                'application_statuses': dm.Application.STATUSES,
                'template_id': kwargs.get('template_id', None),
                'microscopes': mics,
                'pi_list': [{'id': u.id,
                             'name': u.name,
                             'email': u.email,
                             'in_app': u.id in in_app,
                             'status': 'representative' if u.id == app.representative_id else ''
                             }
                            for u in dm.get_users() if u.is_pi],
                'users': [u for u in dm.get_users() if u.is_manager]
                }

    def _logbooks():
        for p in dc.app.dm.get_projects():
            if p.status == 'special:logbook':
                r = p.extra.get('resource_id', 0)
                yield r, p

    def _resources():
        return dc.get_resources(all=True, image=True)['resources']

    @dc.content
    def logbooks(**kwargs):
        if not dc.app.user.is_manager:
            raise Exception("You are not authorized to access this page")
        return _logbooks_overview()

    def _logbooks_overview():
        """ All logbooks as items to display (name, image, type, entry
        counts): 'general_logbooks' and the 'instrument_groups' of the
        instrument logbooks, as in the Instrument Help page. """
        dm = dc.app.dm
        logbooks = []
        rlogbooks = []

        data = _logbook_entries(logbook='0')

        for logbook in data['logbooks']:
            if r := logbook.extra.get('resource_id', 0):
                rlogbooks.append(logbook)
            else:
                logbooks.append(logbook)

        def _count_dict():
            return {'total': 0, 'critical': 0, 'high': 0, 'medium': 0, 'low': 0, 'solved': 0,
                    'new': 0, 'open': 0}
        
        logbook_count = {}

        for e in data['logentries']:
            for lb_id in [0, e['logbook_id']]:
                if lb_id not in logbook_count:
                    logbook_count[lb_id] = _count_dict()
                c = logbook_count[lb_id]
                c['total'] += 1
                if e.get('status') in c:
                    c[e['status']] += 1
                if e.get('pending'):
                    c['new'] += 1
                if e.get('date') and (not c.get('last') or e['date'] > c['last']):
                    c['last'] = e['date']

        for c in logbook_count.values():
            c['open'] = sum(c[s] for s in ['critical', 'high', 'medium', 'low'])

        def _item(lb_id, name, menu=None, image=None, itype='', type_label='',
                  resource_id=None):
            return {'id': lb_id, 'name': name, 'image': image,
                    'type': itype, 'type_label': type_label,
                    'resource_id': resource_id,
                    'entries_menu': menu or [],
                    'count': logbook_count.get(lb_id) or _count_dict()}

        # Instruments are shown with their image and type, grouped by the
        # categories of config:resources, in the resources order
        config = dm.get_config('issues', default={}) or {}
        type_labels = config.get('instrument_types') or {}
        resources = dc.get_resources(image=True, all=True)['resources']
        order = {r['id']: i for i, r in enumerate(resources)}
        resources = {r['id']: r for r in resources}
        instruments = []
        for lb in sorted(rlogbooks, key=lambda lb: order.get(
                int(lb.extra['resource_id']), len(order))):
            r = resources.get(int(lb.extra['resource_id']))
            itype = resource_type(config, r) if r else 'other'
            instruments.append(_item(
                lb.id, r['name'] if r else lb.title,
                lb.extra.get('entries_menu'), r['image'] if r else None,
                itype, type_labels.get(itype, ''), int(lb.extra['resource_id'])))

        data.update({
            'logbooks': logbooks,
            'rlogbooks': rlogbooks,
            'logbook_count': logbook_count,
            'general_logbooks': [_item(0, 'All entries')] + [
                _item(lb.id, lb.title, lb.extra.get('entries_menu'))
                for lb in logbooks],
            'instrument_groups': group_by_category(
                get_categories(dm, list(resources.values())), instruments,
                key='resource_id')
        })

        return data

    def _parse_day(value):
        """ Local date from 'YYYY/MM/DD' (or YYYY-MM-DD), None if empty. """
        value = (value or '').strip().replace('-', '/')
        return dt.datetime.strptime(value, '%Y/%m/%d').date() if value else None

    def _logbook_entries(**kwargs):
        """ Entries of the logbooks in 'logbook' (comma separated ids, '0'
        for all), within the 'start' - 'end' days (YYYY/MM/DD, optional). """
        dm = dc.app.dm
        logbooks = []
        logentries = []
        start, end = _parse_day(kwargs.get('start')), _parse_day(kwargs.get('end'))

        def _in_range(date):
            if not (start or end) or date is None:
                return True
            day = dm.dt_as_local(date).date()
            return (not start or day >= start) and (not end or day <= end)

        logbook_ids = kwargs.get('logbook', '0')
        all_logbooks = {lb.id: lb for lb in dm.get_projects(condition='status="special:logbook"')}
        # Add some metadata to each logbook
        for logbook in all_logbooks.values():
            rid = int(logbook.extra.get('resource_id', 0))
            resource = dm.get_resource_by(id=rid)
            logbook_title = resource.name if resource else logbook.title
            logbook.title = logbook_title
            logbook.resource = resource

        if logbook_ids == '0':
            logbooks.extend(list(all_logbooks.values()))
        else:            
            for logbook_id in logbook_ids.split(','):
                logbook = all_logbooks.get(int(logbook_id), None)

                if logbook is None:
                    raise Exception(f"There is no logbook with id: {logbook_id}")

                logbooks.append(logbook)

        # No logbooks yet is fine: the Logbooks page is where they are created
        title = 'Logbooks'

        show = kwargs.get('show', '')
        show_bookings = 'b' in show
        show_sessions = 's' in show

        def _entry_status(e):
            actions = e.extra.get('data', {}).get('actions', [])
            return actions[-1].get('status', '') if actions else ''

        for logbook in logbooks:
            rid = int(logbook.extra.get('resource_id', 0))
            logentries.extend([{
                'logbook_id': logbook.id,
                'logbook_title': logbook.title,
                'resource_id': rid,
                'status': _entry_status(e),
                # Issue reports that staff have not followed up yet
                'pending': e.type == 'issue_report' and issue_pending((e.extra or {}).get('data') or {}),
                'id': e.id,
                'date': e.date,
                'type': e.type,
                'title': e.title,
                'desc': e.description,
                'user': e.creation_user,
                'last_update_date': e.last_update_date
                } for e in logbook.entries if _in_range(e.date)
            ])

            resource = logbook.resource
            if show_bookings and resource:
                for b in dm.get_bookings(condition=f"resource_id={resource.id}", orderBy='start'):
                    if not _in_range(b.start):
                        continue
                    e = {
                        'logbook_id': logbook.id,
                        'logbook_title': logbook.title,
                        'resource_id': rid,
                        'id': b.id,
                        'date': b.start,
                        'type': 'booking',
                        'title': f"Booking: {b.title}",
                        'user': b.creator,
                        'last_update_date': b.end
                    }
                    logentries.append(e)
                    if show_sessions:
                        for s in b.session:
                            se = dict(e)
                            se.update(session_id=s.id, type='session', title=f"Session: {s.shortname}")
                            logentries.append(se)

        if len(logbooks) == 1:
            entries_menu = logbooks[0].extra.get('entries_menu') or []
        else:
            entries_menu = []

        return {
            'title': title,
            'logtitle': title,
            'logbooks': logbooks,
            'all_logbooks': all_logbooks,
            'logentries': logentries,
            'entries_menu': entries_menu,
            'resources_dict': {r['id']: r for r in _resources()},
            'show': show,
            'start': start.strftime('%Y/%m/%d') if start else '',
            'end': end.strftime('%Y/%m/%d') if end else '',
        }

    def _issue_insights(logbooks, items, start, end):
        """ Insights of the issues of the logbooks (see issue_insights.py)
        in the period [start, end] (local dates). """
        dm = dc.app.dm
        config = dm.get_config('issues', default={}) or {}
        areas = {a['id']: a for a in config.get('problem_areas', [])}
        names = [(lb.id, (items.get(lb.id) or {}).get('name') or lb.title) for lb in logbooks]
        lb_names = dict(names)
        rows = []
        for lb in logbooks:
            for e in lb.entries:
                if e.type != 'issue_report':
                    continue
                data = (e.extra or {}).get('data') or {}
                actions = [a for a in data.get('actions') or [] if isinstance(a, dict)]
                user = e.creation_user
                pi = user.get_pi() if user else None
                area = areas.get(data.get('problem_area')) or {}
                symptoms = {x['id']: x['label'] for x in area.get('symptoms', [])}
                rows.append({
                    'id': e.id, 'title': e.title or '', 'logbook_id': lb.id,
                    'logbook': lb_names.get(lb.id, ''),
                    'date': dm.dt_as_local(e.date).date() if e.date else None,
                    'staff': data.get('origin') == 'staff',
                    'status': (actions[-1].get('status', '') if actions else ''),
                    'area': area.get('label') or data.get('problem_area') or '',
                    'symptoms': [symptoms.get(x, x) for x in str(data.get('symptoms') or '').split(',') if x],
                    'reporter': user.name if user else '',
                    'lab': pi.name if pi else '',
                    'actions': [(a.get('date', ''), a.get('status', '')) for a in actions],
                })

        # Hours booked in EMhub on the instruments of the logbooks
        lo = dt.datetime.combine(start, dt.time.min)
        hi = dt.datetime.combine(end + dt.timedelta(days=1), dt.time.min)
        booked = {}
        for lb in logbooks:
            if rid := int((lb.extra or {}).get('resource_id', 0) or 0):
                hours = 0
                for b in dm.get_bookings(condition=f"resource_id={rid}"):
                    if b.type != 'booking':
                        continue
                    bs = dm.dt_as_local(b.start).replace(tzinfo=None)
                    be = dm.dt_as_local(b.end).replace(tzinfo=None)
                    s_, e_ = max(bs, lo), min(be, hi)
                    if e_ > s_:
                        hours += (e_ - s_).total_seconds() / 3600
                booked[lb.id] = hours
        return issue_insights.compute(rows, start, end, dm.now().date(),
                                      booked_hours=booked, logbooks=names)

    def _entries_panel(kwargs):
        """ Data of the entries panel: the entries and, with one logbook
        selected, its item (image, type, counts) for the header card.
        With view='insights', the insights of the issues instead of the
        entries table, for the dates on the left (last 90 days by
        default). """
        if not dc.app.user.is_manager:
            raise Exception("You are not authorized to access this page")
        view = 'insights' if kwargs.get('view') == 'insights' else 'entries'
        if view == 'insights' and not (kwargs.get('start') and kwargs.get('end')):
            today = dc.app.dm.now().date()
            kwargs = dict(kwargs, start=(today - dt.timedelta(days=89)).strftime('%Y/%m/%d'),
                          end=today.strftime('%Y/%m/%d'))
        data = _logbook_entries(**kwargs)
        overview = _logbooks_overview()
        items = {i['id']: i for i in overview['general_logbooks']}
        for g in overview['instrument_groups']:
            items.update({i['id']: i for i in g['items']})
        ids = [lb.id for lb in data['logbooks']]
        all_ids = [i for i in items if i]
        data.update({
            'logbook_items': items,
            'logbook_param': ','.join(str(i) for i in ids) if len(ids) < len(all_ids) else '0',
            'one_logbook': items.get(ids[0]) if len(ids) == 1 else None,
            'overview': overview,
            'view': view,
        })
        if view == 'insights':
            start, end = _parse_day(data['start']), _parse_day(data['end'])
            data['insights'] = _issue_insights(data['logbooks'], items, start, end)
        return data

    @dc.content
    def logbook_content(**kwargs):
        """ Logbook entries page: logbooks and date range on the left, the
        entries panel (logbooks_entries_content) on the right. """
        return _entries_panel(kwargs)

    @dc.content
    def logbooks_entries_content(**kwargs):
        return _entries_panel(kwargs)

    @dc.content
    def logbook_form(**kwargs):
        dm = dc.app.dm
        logbook_id = int(kwargs['logbook_id'])
        entry_forms = [f for f in dm.get_forms()
                       if f.name.startswith('entry_form:')]
        resources = None

        if logbook_id:
            logbook = dm.get_project_by(id=logbook_id)
            selected_entries = [e[0] for e in logbook.extra['entries_menu']]
        else:
            user = dc.app.user
            now = dm.now()
            logbook = dm.Project(status='special:logbook',
                                 date=now,
                                 last_update_date=now,
                                 last_update_user_id=user.id,
                                 title='',
                                 description='',
                                 extra={'user_can_edit': True})
            logbook.creation_user = logbook.user = user
            selected_entries = []
            rlogbooks = {r: p for r, p in _logbooks() if r}
            # Instruments without a logbook, so the dialog can switch
            # between an instrument and a general logbook
            resources = [r for r in _resources() if r['id'] not in rlogbooks]
            if int(kwargs.get('resources', 0)):
                # Entry types of instrument logbooks, when their forms exist
                names = {f.name for f in entry_forms}
                selected_entries = [e for e in ('issue_report',)
                                    if f'entry_form:{e}' in names]

        def _formToEntry(f):
            return [f.name.replace('entry_form:', ''),
                    f.definition['title']]

        # Instrument of an existing instrument logbook, shown read-only
        logbook_resource = None
        if logbook_id and (rid := logbook.extra.get('resource_id', 0)):
            logbook_resource = next((r for r in _resources() if r['id'] == rid), None)

        return {
            'logbook': logbook,
            'entries': [_formToEntry(f) for f in entry_forms],
            'selected_entries': selected_entries,
            'logbook_resources': resources,
            'logbook_resource': logbook_resource,
            # Type selected when the dialog opens: 'resource' or 'general'
            'logbook_kind': ('resource' if logbook_resource or
                             (not logbook_id and int(kwargs.get('resources', 0)))
                             else 'general'),
        }

