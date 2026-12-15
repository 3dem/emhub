# **************************************************************************
# *
# * Authors:     J.M. De la Rosa Trevin (delarosatrevin@gmail.com)
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
""" Labs settings (admin only): the settings of each PI lab, spread over
several configs, in a single list.

    config:sessions  'groups'   PI email -> Linux group (raw data folders,
                                cluster accounts, report colours)
    config:sessions  'centers'  PI email -> center (PIs shown as one lab)
    config:sessions  'raw'      'root' + group: GSCEM raw folder;
                                'jude_group_mapping' group -> data path,
                                else 'jude_group_folder' with {group}
    config:reports   'groups_colors'  group -> colour of the reports
    config:computing 'accounts' HPC account -> PI email (accounts that are
                                not a lab member username nor the group)
"""

import copy
import os
import re

from .dc_cluster import SPARC_SUFFIX
from .report_data import LabColors, LAB_COLORS


def labs_settings(dm):
    """ Rows of the labs settings and the config entries not matched to a
    lab (e.g. a group without PI). """
    sessions = dm.get_config('sessions')
    raw = sessions.get('raw') or {}
    groups = {k.lower(): v for k, v in (sessions.get('groups') or {}).items()}
    centers = {k.lower(): v for k, v in (sessions.get('centers') or {}).items()}
    groupsColors = dm.get_config('reports').get('groups_colors') or {}
    accounts = dm.get_config('computing').get('accounts') or {}
    mapping = raw.get('jude_group_mapping') or {}
    folderPattern = raw.get('jude_group_folder', '')
    rawRoot = raw.get('root', '')
    colors = LabColors(groupsColors, groups, centers)

    users = dm.get_users()
    members = {}
    for u in users:
        if not u.is_pi and u.pi is not None:
            members.setdefault(u.pi.id, []).append(u)

    pis = [u for u in users if u.is_pi and (
        u.is_active or u.email.lower() in groups or u.email.lower() in centers)]
    rows = []
    for pi in sorted(pis, key=lambda u: u.name):
        email = pi.email.lower()
        group = groups.get(email, '')
        labMembers = members.get(pi.id, [])
        rows.append({
            'id': pi.id,
            'name': pi.name,
            'email': pi.email,
            'status': pi.status,
            'group': group,
            'center': centers.get(email, ''),
            'color': groupsColors.get(group, '') if group else '',
            'color_auto': colors.pi(email),
            'data_path': mapping.get(group, '') if group else '',
            'data_path_default': (folderPattern.format(group=group)
                                  if group and folderPattern else ''),
            'raw_path': os.path.join(rawRoot, group) if group else '',
            'accounts': sorted(a for a, e in accounts.items()
                               if (e or '').lower() == email),
            # Accounts mapped without config (see dc_cluster lab_resolver)
            'accounts_auto': ([group, group + SPARC_SUFFIX] if group else []) +
                             sorted(u.username for u in [pi] + labMembers
                                    if u.username and '@' not in u.username),
            'n_members': len(labMembers),
        })

    labGroups = {r['group'] for r in rows if r['group']}
    emails = {r['email'].lower() for r in rows}
    unmatched = (
        [('config:reports groups_colors', k, v) for k, v in groupsColors.items()
         if k not in labGroups] +
        [('config:sessions raw.jude_group_mapping', k, v)
         for k, v in mapping.items() if k not in labGroups] +
        [('config:sessions groups', k, v) for k, v in groups.items()
         if k not in emails] +
        [('config:computing accounts', k, v) for k, v in accounts.items()
         if (v or '').lower() not in emails])

    return {
        'labs': rows,
        'centers': sorted(set(centers.values())),
        'unmatched': [{'config': c, 'key': k, 'value': v}
                      for c, k, v in unmatched],
        'folder_pattern': folderPattern,
        'raw_root': rawRoot,
        'palette': LAB_COLORS,
    }


# ---------------------------- SAVE ---------------------------------------
GROUP_RE = re.compile(r'^[a-z_][a-z0-9_.-]*$')
COLOR_RE = re.compile(r'^#[0-9a-f]{6}$')
ACCOUNT_RE = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_.-]*$')
LAB_FIELDS = ('group', 'center', 'color', 'data_path', 'accounts')


def _find_key(d, key):
    """ Key of d equal to key ignoring case (PI emails), or None. """
    key = key.lower()
    return next((k for k in d if k.lower() == key), None)


def _clean_lab(lab):
    """ Normalized and validated edited values of a lab. """
    group = (lab.get('group') or '').strip()
    color = (lab.get('color') or '').strip().lower()
    path = (lab.get('data_path') or '').strip()
    accounts = lab.get('accounts') or []
    if isinstance(accounts, str):
        accounts = re.split(r'[\s,]+', accounts)
    accounts = sorted({a.strip() for a in accounts if a and a.strip()})
    errors = []
    if group and not GROUP_RE.match(group):
        errors.append(f"invalid Linux group '{group}'")
    if color and not COLOR_RE.match(color):
        errors.append(f"invalid color '{color}' (expected #rrggbb)")
    if color and not group:
        errors.append("a color needs a Linux group")
    if path and not group:
        errors.append("a data path needs a Linux group")
    if path and not path.startswith('/'):
        errors.append(f"the data path must be absolute: '{path}'")
    for a in accounts:
        if not ACCOUNT_RE.match(a):
            errors.append(f"invalid HPC account '{a}'")
    return dict(group=group, center=(lab.get('center') or '').strip(),
                color=color, data_path=path, accounts=accounts), errors


def plan_lab_changes(configs, pis, labs):
    """ Apply the edited labs to copies of the configs.

    Args:
        configs: {'sessions', 'reports', 'computing'} current definitions.
        pis: {pi_id: email} of the PIs that can be edited.
        labs: edited labs, dicts with 'id' and the LAB_FIELDS values
            ('' or missing color / data_path: automatic / default).
    Returns:
        (new configs, changes) where changes is a list of
        {'config', 'key', 'old', 'new'} (new None: the entry is removed).
    Raises:
        ValueError with all the validation errors.
    """
    new = {k: copy.deepcopy(configs.get(k) or {}) for k in
           ('sessions', 'reports', 'computing')}
    sessions = new['sessions']
    groups = sessions.setdefault('groups', {})
    centers = sessions.setdefault('centers', {})
    raw = sessions.setdefault('raw', {})
    mapping = raw.setdefault('jude_group_mapping', {})
    colors = new['reports'].setdefault('groups_colors', {})
    accounts = new['computing'].setdefault('accounts', {})
    changes, errors = [], []

    def change(config, d, key, value):
        old = d.get(key)
        if old == (value or None):
            return
        if value:
            d[key] = value
        else:
            d.pop(key, None)
        changes.append(dict(config=config, key=key, old=old,
                            new=value or None))

    def set_email_key(config, d, email, value):
        k = _find_key(d, email)
        if k is not None and d.get(k) == (value or None):
            return  # unchanged (keep the key as it is)
        if k is not None and k != email:  # normalize the key to lowercase
            changes.append(dict(config=config, key=k, old=d.pop(k), new=None))
        change(config, d, email, value)

    edits = []
    for lab in labs:
        email = pis.get(lab.get('id'))
        if email is None:
            errors.append(f"unknown PI id {lab.get('id')}")
            continue
        values, labErrors = _clean_lab(lab)
        errors.extend(f"{email}: {e}" for e in labErrors)
        edits.append((email.lower(), values))

    # Accounts: each one maps to a single PI
    newOwner = {}
    for email, v in edits:
        for a in v['accounts']:
            if newOwner.setdefault(a, email) != email:
                errors.append(f"HPC account '{a}' given to {newOwner[a]} and {email}")
    edited = {email for email, _ in edits}
    for a, owner in newOwner.items():
        cur = (accounts.get(a) or '').lower()
        if cur and cur != owner and cur not in edited:
            errors.append(f"HPC account '{a}' is already mapped to {cur}")
    if errors:
        raise ValueError('; '.join(errors))

    oldGroups = {}
    for email, v in edits:
        k = _find_key(groups, email)
        old = groups.get(k, '') if k else ''
        oldGroups[email] = old
        set_email_key('config:sessions groups', groups, email, v['group'])
        set_email_key('config:sessions centers', centers, email, v['center'])

    usedGroups = {g for g in groups.values() if g}
    for email, v in edits:
        old, group = oldGroups[email], v['group']
        moved = old != group
        # Entries of a group no PI has anymore are removed
        if moved and old and old not in usedGroups:
            change('config:reports groups_colors', colors, old, None)
            change('config:sessions raw.jude_group_mapping', mapping, old, None)
        if group:
            oldColor = colors.get(old, '') if old else ''
            oldPath = mapping.get(old, '') if old else ''
            if v['color'] != oldColor or (moved and v['color']):
                change('config:reports groups_colors', colors, group, v['color'])
            if v['data_path'] != oldPath or (moved and v['data_path']):
                change('config:sessions raw.jude_group_mapping', mapping,
                       group, v['data_path'])

    for email, v in edits:
        for a in [a for a, e in accounts.items()
                  if (e or '').lower() == email and a not in v['accounts']]:
            if newOwner.get(a) is None:
                change('config:computing accounts', accounts, a, None)
        for a in v['accounts']:
            change('config:computing accounts', accounts, a, email)

    return new, changes


def save_labs(dm, labs, dry_run=False):
    """ Validate the edited labs and store the changed configs (with
    dm.update_form, that also updates the Redis cache). Returns the
    changes. """
    configs = {k: dm.get_config(k, cache=False) for k in
               ('sessions', 'reports', 'computing')}
    pis = {u.id: u.email for u in dm.get_users() if u.is_pi}
    new, changes = plan_lab_changes(configs, pis, labs)
    if not dry_run:
        touched = {c['config'].split()[0] for c in changes}
        for name in sorted(touched):
            key = name.replace('config:', '')
            form = dm.get_form_by_name(name)
            if form is None:
                dm.create_form(name=name, definition=new[key])
            else:
                dm.update_form(id=form.id, definition=new[key])
    return changes


def register_content(dc):

    @dc.content
    def labs_settings_list(**kwargs):
        """ Labs settings page (admin only). """
        if not dc.app.user.is_admin:
            raise Exception('Only admins can see the labs settings')
        return labs_settings(dc.app.dm)
