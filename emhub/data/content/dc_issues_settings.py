# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
""" Settings page of Instrument Help (managers only): the problem areas of
the 'config:issues' form, their symptoms and the checks users can try, and
the facility settings (staff phone, notification emails).

Based on the problem-area editor of 3dem/emhub#190. The page edits a copy
of the settings in the browser; on Save it sends them to
'issues_settings_check', which merges them into the current 'config:issues'
(keeping every key the page does not edit), checks them and lists the areas
and symptoms used by existing issues that would be deleted. The page then
saves the result with the 'update_form' API.

Area and symptom ids never change (saved issues refer to them): new ones
get an id from their label, unique among the current and previous ids.

    issues_settings         the settings page
    issues_settings_check   merge and check the edited settings (JSON)
"""

import copy
import json
import re

ISSUES_CONFIG = 'config:issues'
ISSUE_TYPE = 'issue_report'

# Fields of an area and of a symptom edited by the page; other keys are kept
AREA_LISTS = ['general', 'avoid', 'hold', 'record']
AREA_OPTIONAL = ['only_types', 'not_types', 'min_severity', 'suggest_severity',
                 'staff_only'] + AREA_LISTS
SYMPTOM_OPTIONAL = ['only_types', 'not_types', 'min_severity', 'steps']


def make_id(label, taken):
    """ Id for a new area or symptom from its label, not in 'taken'. """
    base = re.sub(r'[^a-z0-9]+', '_', (label or '').lower()).strip('_')
    if len(base) > 24:  # Cut at a word boundary
        base = base[:25].rsplit('_', 1)[0] if '_' in base[:25] else base[:24]
    base = base or 'item'
    new_id, n = base, 2
    while new_id in taken:
        new_id, n = f'{base}_{n}', n + 1
    return new_id


def _lines(value):
    """ A list of non-empty strings (from a list or a multi-line text). """
    if isinstance(value, str):
        value = value.splitlines()
    return [str(v).strip() for v in value or [] if str(v).strip()]


def _clean_item(item, keep, severities, types, what, errors):
    """ Clean the optional fields of an area or symptom (in place): drop
    empty values, check severities and instrument types. """
    for key in keep:
        if key not in item:
            continue
        value = item[key]
        if key in ('only_types', 'not_types'):
            value = [t for t in dict.fromkeys(value or []) if t]
            if unknown := [t for t in value if t not in types]:
                errors.append(f"{what}: unknown instrument type(s) {', '.join(unknown)}")
        elif key in ('min_severity', 'suggest_severity'):
            if value and value not in severities:
                errors.append(f"{what}: unknown urgency '{value}'")
        elif key == 'staff_only':
            value = bool(value)
        else:  # Lists of checks
            value = _lines(value)
        if value:
            item[key] = value
        else:
            del item[key]
    # 'only_types' with all types is the same as no limit
    if set(item.get('only_types', [])) >= set(types) and types:
        item.pop('only_types', None)


def merge_issues_config(current, edited, usage=None):
    """ The new config:issues: 'current' with the problem areas, staff phone
    and notification emails of 'edited' (only the keys present in it).
    Returns (config, errors). Existing ids are kept; new areas and symptoms
    (without id) get one from their label, never an id of the current
    config or of existing issues (usage, see issue_usage). """
    config = copy.deepcopy(current or {})
    errors = []
    severities = {s['id'] for s in config.get('severities', [])}
    types = list((config.get('instrument_types') or {}).keys())

    if 'staff_phone' in edited:
        config['staff_phone'] = str(edited['staff_phone'] or '').strip()
    if 'notify_email' in edited:
        emails = [e.strip() for e in re.split(r'[\s,;]+', ' '.join(_lines(edited['notify_email'])))
                  if e.strip()]
        if bad := [e for e in emails if not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', e)]:
            errors.append(f"Invalid email(s): {', '.join(bad)}")
        notify = dict(config.get('notify') or {})
        notify['email'] = list(dict.fromkeys(emails))
        config['notify'] = notify

    if 'problem_areas' not in edited:
        return config, errors

    old_areas = {a['id']: a for a in current.get('problem_areas', [])}
    usage = usage or {}
    area_ids = set(old_areas) | set(usage)
    areas, seen = [], set()
    for n, a in enumerate(edited['problem_areas'] or []):
        a = copy.deepcopy(a)
        a['label'] = str(a.get('label') or '').strip()
        what = f"Area '{a['label'] or n + 1}'"
        if not a['label']:
            errors.append(f"Area {n + 1}: the name can not be empty")
        if not a.get('id'):
            a['id'] = make_id(a['label'], area_ids | seen)
        if a['id'] in seen:
            errors.append(f"{what}: duplicated id '{a['id']}'")
        seen.add(a['id'])
        _clean_item(a, AREA_OPTIONAL, severities, types, what, errors)

        old_sym = ({s['id'] for s in old_areas.get(a['id'], {}).get('symptoms', [])}
                   | set(usage.get(a['id'], {}).get('symptoms', {})))
        symptoms, sym_seen = [], set()
        for m, s in enumerate(a.get('symptoms') or []):
            s = dict(s)
            s['label'] = str(s.get('label') or '').strip()
            swhat = f"{what}, symptom '{s['label'] or m + 1}'"
            if not s['label']:
                errors.append(f"{what}, symptom {m + 1}: the text can not be empty")
            if not s.get('id'):
                s['id'] = make_id(s['label'], old_sym | sym_seen)
            if s['id'] in sym_seen:
                errors.append(f"{swhat}: duplicated id '{s['id']}'")
            sym_seen.add(s['id'])
            _clean_item(s, SYMPTOM_OPTIONAL, severities, types, swhat, errors)
            symptoms.append(s)
        a['symptoms'] = symptoms
        areas.append(a)

    config['problem_areas'] = areas
    return config, errors


def issue_usage(entries):
    """ How many issues use each area and symptom:
    {area_id: {'count': n, 'symptoms': {symptom_id: n}}}. """
    usage = {}
    for e in entries:
        data = (e.extra or {}).get('data') or {}
        if not (area := data.get('problem_area')):
            continue
        u = usage.setdefault(area, {'count': 0, 'symptoms': {}})
        u['count'] += 1
        symptoms = data.get('symptoms') or ''
        if isinstance(symptoms, str):
            symptoms = symptoms.split(',')
        for s in {str(s).strip() for s in symptoms if str(s).strip()}:
            u['symptoms'][s] = u['symptoms'].get(s, 0) + 1
    return usage


def removed_in_use(current, config, usage):
    """ Areas and symptoms of 'current' that are not in 'config' but are
    used by issues, with how many. """
    new_areas = {a['id']: a for a in config.get('problem_areas', [])}
    removed = []
    for a in current.get('problem_areas', []):
        u = usage.get(a['id'])
        if not u:
            continue
        if a['id'] not in new_areas:
            removed.append({'kind': 'area', 'id': a['id'], 'label': a.get('label', a['id']),
                            'count': u['count']})
            continue
        new_sym = {s['id'] for s in new_areas[a['id']].get('symptoms', [])}
        for s in a.get('symptoms', []):
            if s['id'] not in new_sym and u['symptoms'].get(s['id']):
                removed.append({'kind': 'symptom', 'id': s['id'], 'area_id': a['id'],
                                'label': f"{a.get('label', a['id'])}: {s.get('label', s['id'])}",
                                'count': u['symptoms'][s['id']]})
    return removed


def register_content(dc):

    def _dm():
        return dc.app.dm

    def _check_manager():
        if not dc.app.user.is_manager:
            raise Exception("Only managers can edit the Instrument Help settings.")

    def _form():
        form = _dm().get_form_by(name=ISSUES_CONFIG)
        if form is None:
            raise Exception(f"Instrument Help is not set up yet: there is no "
                            f"'{ISSUES_CONFIG}' form (see the 20261204 release script).")
        return form

    def _usage():
        return issue_usage(_dm().get_entries(condition=f"type='{ISSUE_TYPE}'"))

    @dc.content
    def issues_settings(**kwargs):
        """ Settings page of Instrument Help. """
        _check_manager()
        form = _form()
        config = form.definition or {}
        # How many active instruments of each type (shown next to the types)
        resource_types = config.get('resource_types') or {}
        exclude = set(config.get('exclude_resources') or [])
        type_instruments = {}
        for r in _dm().get_resources():
            if r.is_active and r.name not in exclude:
                t = resource_types.get(r.name) or ('tem' if r.is_microscope else 'other')
                type_instruments.setdefault(t, []).append(r.name)
        notify = config.get('notify') or {}
        return {
            'form_id': form.id,
            'settings': {
                'problem_areas': config.get('problem_areas', []),
                'staff_phone': config.get('staff_phone', ''),
                'notify_email': notify.get('email') or [],
            },
            'severities': sorted(config.get('severities', []),
                                 key=lambda s: -s.get('rank', 0)),
            'instrument_types': config.get('instrument_types') or {},
            'type_instruments': type_instruments,
            'usage': _usage(),
            'selected_area': kwargs.get('area', ''),
        }

    @dc.content
    def issues_settings_check(**kwargs):
        """ Merge the settings edited in the page (JSON 'settings') into the
        current config:issues and check them. Returns (as JSON) the form id,
        the new 'definition', 'errors' and 'removed': the deleted areas and
        symptoms that existing issues use. """
        _check_manager()
        form = _form()
        try:
            edited = json.loads(kwargs.get('settings') or '{}')
        except ValueError as e:
            return {'result': {'errors': [f"Invalid settings: {e}"]}}
        current = form.definition or {}
        usage = _usage()
        config, errors = merge_issues_config(current, edited, usage)
        return {'result': {
            'form_id': form.id,
            'definition': config,
            'errors': errors,
            'removed': removed_in_use(current, config, usage),
        }}
