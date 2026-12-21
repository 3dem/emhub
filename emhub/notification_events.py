# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
"""
Notification events of EMhub core (see notifications.py): accounts and
instrument issues. Extensions register their own in extra/app_setup.py.
"""

import flask

from .notifications import Event, _user_ns


def _url(endpoint, **kwargs):
    """ Full URL of a link in an email. With the config EMHUB_URL (e.g.
    'https://emhub.example.org') the links use it, not the host of the
    request, which a client can set (e.g. to put another site into a
    password reset email). """
    try:
        if base := flask.current_app.config.get('EMHUB_URL'):
            return base.rstrip('/') + flask.url_for(endpoint, **kwargs)
        return flask.url_for(endpoint, _external=True, **kwargs)
    except RuntimeError:  # no request context
        return ''


def _content_url(content_id, **kwargs):
    return _url('main', content_id=content_id, **kwargs)


# ------------------------------- Accounts ----------------------------------
def _account_context(nm, user=None, token=None, password_set=False, **kwargs):
    app = flask.current_app
    use_ldap = getattr(app, 'use_ldap', False)
    ctx = {'user': _user_ns(user),
           'username': getattr(user, 'username', ''),
           # LDAP users sign in with the institutional account, not an
           # EMhub password (see register_user and User.auth_local)
           'ldap_login': bool(use_ldap and user is not None
                              and not user.auth_local),
           'password_set': password_set,
           'emhub_url': _url('index'),
           'docs_url': _url('pages.index', page_id='index'),
           'login_url': _url('login'),
           'reset_url': _url('reset_password'),
           'ldap_label': app.config.get('LDAP_ACCOUNT_LABEL', 'institutional account'),
           'ldap_password_help': app.config.get('LDAP_PASSWORD_HELP', ''),
           # How long a password reset link is valid
           'reset_minutes': int(app.config.get('RESET_PASSWORD_EXPIRES', 1200)) // 60}
    if token:
        ctx['reset_url'] = _url('do_reset_password', token=token)
    return ctx


def _sample_user(nm):
    user = nm._current_user()
    return {'user': user, 'token': 'sample-token'} if user else None


# ------------------------------ Registration -------------------------------
def _registration_context(nm, entry=None, **kwargs):
    """ Variables of 'registration.requested', from a 'registration' entry. """
    data = (entry.extra or {}).get('data', {}) if entry is not None else {}
    return {'name': data.get('name', ''),
            'email': data.get('email', ''),
            'requests_url': _content_url('registration_requests')}


def _registration_sample(nm):
    requests = nm.app.dm.get_registration_requests()
    return {'entry': requests[0]} if requests else None


# -------------------------------- Issues -----------------------------------
def issue_context(nm, entry=None, old_data=None, rows=None, **kwargs):
    """ Variables of the issue events, from an 'issue_report' entry. """
    from .data.content.dc_issues import issue_status, is_staff_issue, resource_type
    dm = nm.app.dm
    config = dm.get_config('issues', default={}) or {}
    data = (entry.extra or {}).get('data') or {}
    rid = int((entry.project.extra or {}).get('resource_id', 0) or 0)
    resource = dm.get_resource_by(id=rid) if rid else None
    sev = next((s for s in config.get('severities', [])
                if s['id'] == data.get('severity')), {})
    area = next((a for a in config.get('problem_areas', [])
                 if a['id'] == data.get('problem_area')), {})
    symptom_ids = [s.strip() for s in str(data.get('symptoms') or '').split(',') if s.strip()]
    symptoms = {s['id']: s.get('label', s['id']) for s in area.get('symptoms', [])}
    date = dm.dt_as_local(entry.date) if entry.date else None
    reporter = entry.creation_user
    rname = resource.name if resource else ''
    ctx = {
        'entry': {'id': entry.id, 'title': entry.title or '',
                  'description': entry.description or ''},
        'issue': {
            'severity': {'id': sev.get('id', ''), 'label': sev.get('label', ''),
                         'desc': sev.get('desc', ''), 'rank': sev.get('rank', 0)},
            'urgency': sev.get('label', ''),
            'urgency_level': sev.get('rank', 0),
            'area': area.get('id', ''),
            'area_label': area.get('label', ''),
            'symptoms': symptom_ids,
            'symptom_labels': [symptoms.get(s, s) for s in symptom_ids],
            'status': issue_status(data),
            'staff_logged': is_staff_issue(data),
            'date': date.strftime('%Y/%m/%d %H:%M') if date else '',
        },
        'area': {'id': area.get('id', ''), 'label': area.get('label', '')},
        'data': {'contact': data.get('contact', ''),
                 'session_id': data.get('session_id', ''),
                 'tried': data.get('tried', '')},
        'resource': {'name': rname,
                     'type': resource_type(config, resource) if resource else '',
                     'tags': (resource.tags or '').split() if resource else []},
        'resource_name': rname,
        'reporter': _user_ns(reporter),
        'staff_url': _content_url('logbook_content', logbook=entry.project_id),
        'report_url': _content_url('issue_report'),
    }
    if rows is not None:
        ctx['rows'] = rows
    if old_data is not None:
        ctx['old'] = {'issue': {'status': issue_status(old_data)}}
    return ctx


def _issue_choices(nm):
    dm = nm.app.dm
    config = dm.get_config('issues', default={}) or {}
    areas = config.get('problem_areas', [])
    return {
        'issue.area': [a['id'] for a in areas],
        'issue.symptoms': sorted({s['id'] for a in areas for s in a.get('symptoms', [])}),
        'issue.severity.id': [s['id'] for s in config.get('severities', [])],
        'issue.urgency_level': sorted({s.get('rank', 0) for s in config.get('severities', [])}),
        'issue.status': ['critical', 'high', 'medium', 'low', 'solved'],
        'resource.name': sorted(r.name for r in dm.get_resources() if r.is_active),
        'resource.type': sorted(set((config.get('instrument_types') or {}).keys())),
    }


def _issue_sample(nm, staff_row=False):
    from .data.content.dc_issues import is_staff_issue
    dm = nm.app.dm
    entries = [e for e in dm.get_entries(condition='type="issue_report"', orderBy='date')
               if not is_staff_issue((e.extra or {}).get('data') or {})]
    if not entries:
        return None
    e = entries[-1]
    objs = {'entry': e, 'user': e.creation_user}
    if staff_row:
        user = nm._current_user()
        objs['rows'] = [{'date': dm.now().strftime('%Y/%m/%d'), 'status': 'solved',
                         'user_name': user.name if user else 'Staff',
                         'action': 'Sample update: the problem was fixed.'}]
        objs['old_data'] = (e.extra or {}).get('data') or {}
    return objs


# ------------------------------- Register ----------------------------------
def register_core_events(nm):
    nm.register(Event(
        'account.password_reset', group='Accounts', label='Password reset',
        description='A user asked to reset the password from the login page.',
        context=_account_context, recipients={'user': 'to'}, allowed=['user'],
        subject='Reset your password', template='email/reset_password.txt',
        sample=_sample_user, locked=True, secret=['token']))

    nm.register(Event(
        'account.password_changed', group='Accounts', label='Password changed',
        description='A user set a new password with a reset link.',
        context=_account_context, recipients={'user': 'to'}, allowed=['user'],
        subject='Your password was changed', template='email/password_changed.txt',
        sample=_sample_user, locked=True))

    nm.register(Event(
        'account.registered', group='Accounts', label='Account registered',
        description='A manager registered a new user.',
        context=_account_context, recipients={'user': 'to'},
        allowed=['user', 'pi', 'staff'],
        subject='New account registered', template='email/account_registered.txt',
        sample=_sample_user))

    nm.register(Event(
        'registration.requested', group='Accounts', label='Account requested',
        description='Someone requested an account on the public registration '
                    'page (only when config:registration exists).',
        context=_registration_context, recipients={'staff': 'to'},
        allowed=['staff'], subject='New registration request',
        template='email/registration_request.txt',
        sample=_registration_sample))

    nm.register(Event(
        'issue.created', group='Instrument issues', label='New issue report',
        description='A user reported an instrument problem (not for issues '
                    'logged by staff).',
        context=issue_context, choices=_issue_choices,
        recipients={'extra': 'to'}, allowed=['staff', 'user', 'extra'],
        subject='[{{ issue.severity.label or "Issue" }}] {{ resource_name }}: {{ entry.title }}',
        template='email/issue_report_created.txt',
        sample=_issue_sample))

    nm.register(Event(
        'issue.updated', group='Instrument issues', label='Update for the reporter',
        description='Staff added rows to the history of an issue reported by a user.',
        context=issue_context, choices=_issue_choices,
        recipients={'user': 'to'}, allowed=['user', 'staff', 'extra'],
        skip_actor=True,
        subject='Update on your report #{{ entry.id }} ({{ resource_name }}): {{ entry.title }}',
        template='email/issue_report_updated.txt',
        sample=lambda nm: _issue_sample(nm, staff_row=True)))
