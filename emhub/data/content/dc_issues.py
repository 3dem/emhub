# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
""" Content functions for instrument issue reports (Instrument Help).

Issues are entries of type 'issue_report' in the logbook of an instrument
(a project with status 'special:logbook' and extra.resource_id). Any user
can report (the form has 'user_create'); managers follow them up in the
Logbooks page, adding rows to the 'actions' table. The status of an issue is
the status of its last action (critical, high, medium, low or solved). An
issue reported by a user is 'new' until staff add a row. Staff also log
issues themselves (data 'origin' is 'staff'): they have no report fields
(problem area, symptoms...), only a title, notes, tags and the history.

In the Logbooks page issues open in their own dialog (form config 'dialog':
'issue_report_entry', see entry_dialog in dc_projects.py), with the report
on the left and the history on the right, where staff add updates with a
status, a comment and a picture.

The problem areas, severities and notification settings come from the
'config:issues' form (see client/scripts/20261204_release.py).

    issue_report                the report page for users
    issue_report_validate       validate_func of entry_form:issue_report
    issue_report_form_content   content of entry_form:issue_report (users)
    issue_report_view           report of an issue (entry_report)
    issue_report_entry          dialog of an issue (form config 'dialog')
    issue_report_notify         notify_func: emails after create/update
"""

import datetime as dt
import os

import flask
from emtools.utils import Path
from emtools.image import Thumbnail

ISSUE_TYPE = 'issue_report'
LOGBOOK_STATUS = 'special:logbook'
SOLVED = 'solved'
STATUSES = ['critical', 'high', 'medium', 'low', SOLVED]
DATE_FORMAT = '%Y/%m/%d'  # date of the 'actions' rows, as in logbooks
PHOTO_KEYS = ['photo1_file', 'photo2_file', 'photo3_file']
ORIGIN_STAFF = 'staff'  # data 'origin' of the issues logged by staff
# Form key of the picture uploaded with a history row (see
# issue_report_body.html); the row keeps its name in 'image_file'
UPLOAD_KEY = 'upload_file'
# Tags of staff logged issues (previous 'logbook_microscope' entries),
# 'tags' in config:issues overrides them
DEFAULT_TAGS = ['k3', 'krios', 'DMP', 'filesystem', 'pipeline', 'LN2']


def _applies(item, itype):
    """ True if a problem area or symptom applies to an instrument type. """
    only, skip = item.get('only_types'), item.get('not_types')
    return (not only or itype in only) and (not skip or itype not in skip)


def _split_ids(value):
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [v.strip() for v in str(value or '').split(',') if v.strip()]


def issue_status(data):
    """ Status of an issue: the status of its last action. """
    actions = data.get('actions') or []
    return actions[-1].get('status', '') if actions else ''


def is_staff_issue(data):
    """ True for issues logged by staff (not reported by a user). """
    return data.get('origin') == ORIGIN_STAFF


def issue_pending(data):
    """ An issue reported by a user is new (pending validation by staff)
    until someone adds a row after the report. """
    return (not is_staff_issue(data) and issue_status(data) != SOLVED
            and len(data.get('actions') or []) <= 1)


def resource_type(config, resource):
    """ Instrument type of a resource (a dict or a Resource): from
    'resource_types' of config:issues, else 'tem' for microscopes. """
    types = config.get('resource_types') or {}
    name = resource['name'] if isinstance(resource, dict) else resource.name
    is_mic = (resource['is_microscope'] if isinstance(resource, dict)
              else resource.is_microscope)
    return types.get(name) or ('tem' if is_mic else 'other')


def group_instruments(config, items, default_label='Instruments'):
    """ Group items (dicts with a 'type') as the 'instrument_groups' of
    config:issues, in that order. Items of no group go to a last group
    ('Other', or default_label when there are no groups). Returns a list of
    {'label', 'items'} without empty groups. """
    groups, used = [], set()
    for g in config.get('instrument_groups') or []:
        types = g.get('types')
        idx = [n for n, i in enumerate(items)
               if n not in used and (not types or i['type'] in types)]
        used.update(idx)
        if idx:
            groups.append({'label': g.get('label', ''),
                           'items': [items[n] for n in idx]})
    rest = [i for n, i in enumerate(items) if n not in used]
    if rest:
        groups.append({'label': 'Other' if groups else default_label,
                       'items': rest})
    return groups


def in_report_window(dm, booking):
    """ Problems can be reported from a booking from its first day until one
    day after its last day (local dates). """
    today = dm.now().date()
    start = dm.dt_as_local(booking.start).date()
    end = dm.dt_as_local(booking.end).date() + dt.timedelta(days=1)
    return start <= today <= end


def register_content(dc):

    def _dm():
        return dc.app.dm

    def _config():
        return _dm().get_config('issues', default={}) or {}

    def _severities(config):
        return {s['id']: s for s in config.get('severities', [])}

    _resource_type = resource_type

    def _areas(config, itype):
        """ Problem areas (with their symptoms) for an instrument type. """
        areas = []
        for a in config.get('problem_areas', []):
            if _applies(a, itype):
                a = dict(a, symptoms=[s for s in a.get('symptoms', [])
                                      if _applies(s, itype)])
                areas.append(a)
        return areas

    def _logbooks():
        """ {resource_id: logbook project} of the instrument logbooks. """
        logbooks = {}
        for p in _dm().get_projects(condition=f'status="{LOGBOOK_STATUS}"'):
            if rid := int((p.extra or {}).get('resource_id', 0) or 0):
                logbooks[rid] = p
        return logbooks

    def _instruments(config):
        """ Active resources that accept reports: they have a logbook and are
        not excluded in config:issues. Also returns the names of the other
        active, not excluded resources (no logbook yet). """
        logbooks = _logbooks()
        exclude = set(config.get('exclude_resources') or [])
        types = config.get('instrument_types') or {}
        instruments, no_logbook = [], []
        for r in dc.get_resources(image=True)['resources']:
            if r['name'] in exclude:
                continue
            if r['id'] not in logbooks:
                no_logbook.append(r['name'])
                continue
            itype = _resource_type(config, r)
            instruments.append({
                'id': r['id'], 'name': r['name'], 'color': r['color'],
                'image': r['image'], 'type': itype,
                'type_label': types.get(itype, itype),
                'logbook_id': logbooks[r['id']].id,
            })
        return instruments, no_logbook

    def _report_resource_ids():
        """ Ids of the resources that accept reports, computed once per
        request (the dashboard checks many bookings). """
        try:
            cache = flask.g
        except RuntimeError:  # Outside of a request
            cache = None
        if cache is not None and 'issue_report_rids' in cache:
            return cache.issue_report_rids
        config = _config()
        rids = set()
        if config.get('problem_areas'):
            exclude = set(config.get('exclude_resources') or [])
            logbooks = _logbooks()
            rids = {r.id for r in _dm().get_resources()
                    if r.id in logbooks and r.is_active and r.name not in exclude}
        if cache is not None:
            cache.issue_report_rids = rids
        return rids

    def can_report_issue(booking):
        """ True if the current user can report a problem from this booking,
        on instruments that accept reports: managers at any time (also to
        record past problems), the owner of the booking or its PI from the
        first day of the booking until one day after it. Used by the
        dashboard and the session pages. """
        user = dc.app.user
        if (booking is None or booking.type != 'booking'
                or not getattr(user, 'is_authenticated', False)):
            return False
        if not user.is_manager:
            owner = booking.owner
            pi = owner.get_pi() if owner else None
            if user.id not in {owner.id if owner else None, pi.id if pi else None}:
                return False
            if not _dm().check_user_access('issue_report'):
                return False
            if not in_report_window(_dm(), booking):
                return False
        return booking.resource_id in _report_resource_ids()

    # Template filter (see emhub/__init__.py): {% if booking|can_report_issue %}
    dc.can_report_issue = can_report_issue

    # Issues open in their own dialog (see entry_dialog in dc_projects.py),
    # also when the form config has no 'dialog' (before the release script)
    dc.entry_dialogs = getattr(dc, 'entry_dialogs', {})
    dc.entry_dialogs[ISSUE_TYPE] = 'issue_report_entry'

    def _session_item(booking, session):
        """ Booking or session to choose in the report page. """
        return {'booking_id': booking.id if booking else None,
                'session_id': session.id if session else None,
                'name': session.name if session else booking.title,
                'resource_id': (session or booking).resource_id,
                'start': (booking or session).start}

    def _issues(condition=None):
        """ All issue entries, newest first. """
        cond = f"type='{ISSUE_TYPE}'" + (f" AND {condition}" if condition else '')
        return sorted(_dm().get_entries(condition=cond), key=lambda e: e.date, reverse=True)

    def _resource_of(entry):
        rid = int((entry.project.extra or {}).get('resource_id', 0) or 0)
        return _dm().get_resource_by(id=rid) if rid else None

    def _local(date):
        return _dm().dt_as_local(date) if date else None

    def _issue_summary(entry, config):
        data = (entry.extra or {}).get('data') or {}
        sev = _severities(config).get(data.get('severity'), {})
        return {'id': entry.id, 'title': entry.title,
                'date': _local(entry.date),
                'staff': is_staff_issue(data),
                'resource_id': int((entry.project.extra or {}).get('resource_id', 0) or 0),
                'severity': sev, 'status': issue_status(data),
                'pending': issue_pending(data)}

    # ------------------------- Report dialog ---------------------------------
    @dc.content
    def issue_report(**kwargs):
        """ Instrument Help page: opens the report dialog (old links and the
        emails point here), with the booking/session it was opened for. """
        dc.check_user_access('issue_report')
        return {'report_args': {k: str(kwargs[k]) for k in ('session_id', 'booking_id', 'resource_id')
                                if kwargs.get(k)}}

    @dc.content
    def issue_report_dialog(**kwargs):
        """ Report dialog (see showIssueReport in emhub_forms.js). Opened for a
        booking or session (booking_id/session_id), its instrument is fixed. """
        dm = _dm()
        user = dc.app.user
        dc.check_user_access('issue_report')
        config = _config()
        if not config.get('problem_areas'):
            raise Exception("Instrument Help is not set up yet in this EMhub "
                            "(missing 'config:issues'), please contact the staff.")

        instruments, no_logbook = _instruments(config)
        by_id = {i['id']: i for i in instruments}

        # The booking/session it was opened for, also past ones (if allowed)
        booking = session = None
        if sid := int(kwargs.get('session_id', 0) or 0):
            session = dm.get_session_by(id=sid)
            booking = session.booking if session else None
        elif bid := int(kwargs.get('booking_id', 0) or 0):
            booking = dm.get_booking_by(id=bid)
        report_for = None
        if booking is not None and can_report_issue(booking) and booking.resource_id in by_id:
            if session is None and booking.session:
                session = sorted(booking.session, key=lambda s: s.id)[-1]
            report_for = _session_item(booking, session)
            report_for.update({
                'booking_title': booking.title,
                'start': dm.dt_as_local(booking.start).strftime('%Y/%m/%d %H:%M'),
                'end': dm.dt_as_local(booking.end).strftime('%Y/%m/%d %H:%M'),
                'owner': booking.owner.name if booking.owner else '',
                'session_name': session.name if session else '',
                'instrument': by_id[booking.resource_id]['name'],
            })

        selected = report_for['resource_id'] if report_for else int(kwargs.get('resource_id', 0) or 0)
        if selected not in by_id:
            selected = None

        # Open issues per instrument, and the user's own recent reports
        open_issues, my_reports = {}, []
        for e in _issues():
            rid = int((e.project.extra or {}).get('resource_id', 0) or 0)
            data = (e.extra or {}).get('data') or {}
            if rid in by_id and issue_status(data) != SOLVED:
                open_issues.setdefault(rid, []).append(_issue_summary(e, config))
            if e.creation_user_id == user.id and len(my_reports) < 5:
                my_reports.append(_issue_summary(e, config))

        return {
            'instruments': instruments,
            'selected_instrument_id': selected,
            'report_for': report_for,
            'report_args': {k: str(kwargs[k]) for k in ('session_id', 'booking_id', 'resource_id')
                            if kwargs.get(k)},
            'reporter': {'name': user.name},
            'open_issues': {rid: [dict(i, date=i['date'].isoformat()) for i in issues]
                            for rid, issues in open_issues.items()},
            'my_reports': my_reports,
            # Only staff can fix it: create the logbooks in the Logbooks page
            'no_logbook': no_logbook if user.is_manager else [],
            'staff_phone': config.get('staff_phone', ''),
            'issues_config': {
                'severities': config.get('severities', []),
                'problem_areas': config.get('problem_areas', []),
                'instrument_groups': config.get('instrument_groups', []),
            },
            'severities': _severities(config),
        }

    # ------------------------- Entry form ------------------------------------
    @dc.content
    def issue_report_form_content(**kwargs):
        """ Users for the 'By' column of the actions table: everybody, so the
        reporter of the first row is kept when staff edit the entry. And the
        tags of the issues logged by staff. """
        return {'users': [{'id': u.id, 'name': u.name}
                          for u in sorted(_dm().get_users(), key=lambda u: u.name)],
                'tags': _config().get('tags') or DEFAULT_TAGS}

    def _validate_actions(actions):
        """ Check the history rows: valid statuses, dates in order. """
        if not actions:
            raise Exception("The issue history (actions) can not be empty.")
        last = None
        for a in actions:
            if a.get('status') not in STATUSES:
                raise Exception("Please select a valid status for all actions.")
            try:
                d = dt.datetime.strptime(a.get('date', ''), DATE_FORMAT)
            except ValueError:
                raise Exception("Please provide a valid date for all actions.")
            if last and d < last:
                raise Exception("All actions must be in chronological order.")
            last = d

    @dc.content
    def issue_report_validate(entry):
        dm = _dm()
        user = dc.app.user
        config = _config()
        is_new = not entry.id
        if not is_new and not user.is_manager:
            raise Exception("Only staff can update issue reports.")

        project = dm.get_project_by(id=int(entry.project_id))
        if project is None or project.status != LOGBOOK_STATUS:
            raise Exception("Issues must be added to a logbook.")
        rid = int((project.extra or {}).get('resource_id', 0) or 0)
        resource = dm.get_resource_by(id=rid) if rid else None

        # Modify the dict in place: it is also the one saved (see api.update_entry)
        if entry.extra is None:
            entry.extra = {}
        data = entry.extra.setdefault('data', {})
        # Name of the uploaded picture, already kept by its history row
        data.pop(UPLOAD_KEY, None)

        if is_staff_issue(data):
            # Logged by staff, in any logbook (e.g. Computing): title, notes,
            # tags and the history
            if not user.is_manager:
                raise Exception("Only staff can log issues.")
            if is_new and not (entry.title or '').strip():
                raise Exception("Please write a title for the issue.")
            tags = data.get('tags') or []
            data['tags'] = _split_ids(tags)
            _validate_actions(data.get('actions') or [])
            data['status'] = issue_status(data)
            return

        # Reported by users: in the logbook of an instrument
        if resource is None:
            raise Exception("Issue reports must be added to the logbook of an instrument.")
        if is_new and (not resource.is_active
                       or resource.name in (config.get('exclude_resources') or [])):
            raise Exception(f"{resource.name} does not accept issue reports.")

        if bid := str(data.get('booking_id') or '').strip():
            booking = dm.get_booking_by(id=int(bid)) if bid.isdigit() else None
            if booking is None or booking.resource_id != resource.id:
                raise Exception(f"Invalid booking {bid} for {resource.name}.")
            data['booking_id'] = booking.id

        itype = _resource_type(config, resource)
        area = next((a for a in _areas(config, itype)
                     if a['id'] == data.get('problem_area')), None)
        if area is None:
            raise Exception(f"Please choose a problem area for {resource.name}.")

        known = {s['id']: s for s in area['symptoms']}
        symptom_ids = list(dict.fromkeys(_split_ids(data.get('symptoms'))))
        if unknown := [s for s in symptom_ids if s not in known]:
            raise Exception(f"Unknown symptom(s) for '{area['label']}': {', '.join(unknown)}")
        data['symptoms'] = ','.join(symptom_ids)

        severities = _severities(config)
        severity = data.get('severity')
        if severity not in severities:
            raise Exception("Please choose how urgent the problem is.")

        if is_new:
            # Some problems are always urgent: raise to the minimum required
            # by the area or any selected symptom
            rank = {k: s.get('rank', 0) for k, s in severities.items()}
            bumped_from = None
            for m in [area.get('min_severity')] + [known[s].get('min_severity')
                                                   for s in symptom_ids]:
                if m in rank and rank[m] > rank[severity]:
                    bumped_from = bumped_from or severity
                    severity = m
            data['severity'] = severity

            if not (entry.title or '').strip():
                labels = [known[s]['label'] for s in symptom_ids]
                entry.title = (area['label'] + (': ' + ', '.join(labels) if labels else ''))[:256]

            action = 'Reported'
            if bumped_from:
                action += (f" (urgency raised from '{severities[bumped_from]['label']}' "
                           f"to '{severities[severity]['label']}' for this problem)")
            data['actions'] = [{'date': dm.now().strftime(DATE_FORMAT),
                                'status': severities[severity].get('status', 'medium'),
                                'user': int(entry.creation_user_id or user.id),
                                'action': action}]
        else:
            _validate_actions(data.get('actions') or [])

        # Kept at the top of the data for the entry lock (config.lock)
        data['status'] = issue_status(data)

    # ------------------------- Issue view ------------------------------------
    def _attachment(dm, entry, fn, thumb):
        """ A file of the entry for the issue views: a thumbnail for images,
        its extension for other files (PDF...), None if it is missing. """
        path = dm.get_entry_path(entry, fn) if fn else None
        if not path or not os.path.exists(path):
            return None
        url = flask.url_for('images.entry', entry=entry.id, file=fn)
        ext = os.path.splitext(fn)[1].lower().lstrip('.')
        if Path.isImage(os.path.basename(path)):
            try:
                return {'name': fn, 'url': url, 'ext': ext,
                        'thumb': 'data:image/%s;base64, ' + thumb.from_path(path)}
            except Exception:
                pass
        return {'name': fn, 'url': url, 'ext': ext, 'thumb': None}

    def _issue_view(entry):
        """ Data of the issue views (issue_report_body.html). """
        dm = _dm()
        user = dc.app.user
        if not (user.is_manager or entry.creation_user_id == user.id):
            raise Exception("You can only see your own issue reports.")

        config = _config()
        data = (entry.extra or {}).get('data') or {}
        resource = _resource_of(entry)
        itype = _resource_type(config, resource) if resource else 'other'
        area = next((a for a in config.get('problem_areas', [])
                     if a['id'] == data.get('problem_area')), {})
        symptoms = {s['id']: s for s in area.get('symptoms', [])}
        users = {u.id: u for u in dm.get_users()}
        thumb = Thumbnail(output_format='base64', max_size=(256, 256))

        actions = []
        for a in data.get('actions') or []:
            uid = str(a.get('user') or '0')
            u = users.get(int(uid)) if uid.isdigit() else None
            actions.append(dict(a, user_name=u.name if u else '',
                                file=_attachment(dm, entry, a.get('image_file'), thumb)))

        session = booking = None
        if (sid := str(data.get('session_id') or '').strip()).isdigit():
            session = dm.get_session_by(id=int(sid))
        if (bid := str(data.get('booking_id') or '').strip()).isdigit():
            booking = dm.get_booking_by(id=int(bid))

        return {
            'booking': booking,
            'entry': entry,
            'issue': _issue_summary(entry, config),
            'data': data,
            'resource': resource,
            'type_label': (config.get('instrument_types') or {}).get(itype, itype),
            'area': area,
            'symptoms': [symptoms.get(s, {'label': s})['label']
                         for s in _split_ids(data.get('symptoms'))],
            'tried': [t for t in (data.get('tried') or '').splitlines() if t.strip()],
            'session': session,
            'reporter': entry.creation_user,
            'photos': [p for p in (_attachment(dm, entry, data.get(k), thumb)
                                   for k in PHOTO_KEYS) if p],
            'actions': actions,
            'statuses': STATUSES,
            'severities': _severities(config),
            'tags': config.get('tags') or DEFAULT_TAGS,
            'is_manager': user.is_manager,
            'today': dm.now().strftime(DATE_FORMAT),
        }

    @dc.content
    def issue_report_view(**kwargs):
        """ Report of an issue (form config 'report', see entry_report). """
        entry = _dm().get_entry_by(id=int(kwargs['entry_id']))
        if entry is None or entry.type != ISSUE_TYPE:
            raise Exception(f"There is no issue report with id {kwargs['entry_id']}")
        return _issue_view(entry)

    @dc.content
    def issue_report_entry(**kwargs):
        """ Dialog of an issue in the Logbooks page (form config 'dialog',
        see entry_dialog in dc_projects.py): an existing issue (entry_id) or
        a new one logged by staff in a logbook (entry_project_id). """
        dm = _dm()
        if entry_id := int(kwargs.get('entry_id') or 0):
            return issue_report_view(entry_id=entry_id)

        if not dc.app.user.is_manager:
            raise Exception("Only staff can log issues.")
        project = dm.get_project_by(id=int(kwargs.get('entry_project_id') or 0))
        if project is None or project.status != LOGBOOK_STATUS:
            raise Exception("Issues must be added to a logbook.")
        config = _config()
        rid = int((project.extra or {}).get('resource_id', 0) or 0)
        return {
            'entry': None,
            'logbook': project,
            'resource': dm.get_resource_by(id=rid) if rid else None,
            'statuses': STATUSES,
            'tags': config.get('tags') or DEFAULT_TAGS,
            'is_manager': True,
            'today': dm.now().strftime(DATE_FORMAT),
        }

    # ------------------------- Notifications ---------------------------------
    @dc.content
    def issue_report_notify(entry, old_data=None):
        """ Email the staff about a new issue, and the reporter when staff
        add rows to its history (not for issues logged by staff). Called after the entry is saved
        (form config 'notify_func'); errors are logged by the caller. """
        app = dc.app
        data = (entry.extra or {}).get('data') or {}
        if app.mm is None or is_staff_issue(data):
            return
        config = _config()
        notify = config.get('notify') or {}
        resource = _resource_of(entry)
        name = resource.name if resource else ''
        issue = _issue_summary(entry, config)
        area = next((a for a in config.get('problem_areas', [])
                     if a['id'] == data.get('problem_area')), {})
        args = {'entry': entry, 'issue': issue, 'data': data, 'resource_name': name,
                'area': area, 'reporter': entry.creation_user,
                'staff_url': flask.url_for('main', content_id='logbook_content',
                                           logbook=entry.project_id, _external=True),
                'report_url': flask.url_for('main', content_id='issue_report',
                                            _external=True)}

        if old_data is None:
            to = list(notify.get('email') or []) + list(
                (notify.get('resources') or {}).get(name, []))
            if to:
                subject = f"[{issue['severity'].get('label', 'Issue')}] {name}: {entry.title}"
                body = flask.render_template('email/issue_report_created.txt', **args)
                app.mm.send_mail(sorted(set(to)), subject, body)
            return

        new_rows = (data.get('actions') or [])[len(old_data.get('actions') or []):]
        reporter = entry.creation_user
        if (new_rows and notify.get('reporter_updates', True) and reporter
                and reporter.email and reporter.id != app.user.id):
            users = {u.id: u.name for u in _dm().get_users()}
            rows = [dict(r, user_name=users.get(int(r.get('user') or 0), ''))
                    for r in new_rows]
            subject = f"Update on your report #{entry.id} ({name}): {entry.title}"
            body = flask.render_template('email/issue_report_updated.txt',
                                         rows=rows, **args)
            app.mm.send_mail([reporter.email], subject, body)
