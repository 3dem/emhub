# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
"""
Categories of the resources (instruments), used to group them in the
Resources, Logbooks and Instrument Help pages.

They are stored in config:resources as an ordered list:

    "categories": [
        {"id": "em", "label": "Electron microscopes", "icon": "fa-search-plus",
         "resources": [1, 2, 3, 20]},
        ...
    ]

A resource belongs to one category at most; the resources of no category
are shown in the special group OTHER (last).
"""

import re

OTHER = {'id': 'other', 'label': 'Other', 'icon': 'fa-cube'}


def _slug(text):
    return re.sub(r'[^a-z0-9]+', '-', str(text).lower()).strip('-') or 'category'


def legacy_categories(issues_config, resources):
    """ Categories from the 'instrument_groups' and 'resource_types' of
    config:issues (used before config:resources had 'categories').
    'resources' are Resource objects or dicts with id, name, is_microscope. """
    def _get(r, key):
        return r[key] if isinstance(r, dict) else getattr(r, key)

    types = issues_config.get('resource_types') or {}
    rtypes = {_get(r, 'id'): (types.get(_get(r, 'name'))
                              or ('tem' if _get(r, 'is_microscope') else 'other'))
              for r in resources}
    categories, used = [], set()
    for g in issues_config.get('instrument_groups') or []:
        gtypes = g.get('types')
        if g.get('id') == OTHER['id'] or not gtypes:
            continue
        rids = [rid for rid, t in rtypes.items() if t in gtypes and rid not in used]
        used.update(rids)
        categories.append({'id': g.get('id') or _slug(g.get('label')),
                           'label': g.get('label', ''),
                           'icon': g.get('icon', ''),
                           'resources': rids})
    return categories


def clean_categories(categories, resource_ids=None):
    """ Validated copy of a list of categories: non-empty unique labels,
    unique ids (made from the label when missing, never OTHER's), and each
    resource in one category at most (the first one). Unknown resource ids
    are dropped when resource_ids is given. """
    if not isinstance(categories, list):
        raise Exception("Categories must be a list.")
    valid = set(resource_ids) if resource_ids is not None else None
    result, ids, labels, used = [], {OTHER['id']}, set(), set()
    for c in categories:
        label = str(c.get('label') or '').strip()
        if not label:
            raise Exception("Every category needs a name.")
        if label.lower() in labels or label.lower() == OTHER['label'].lower():
            raise Exception(f"Duplicated category name '{label}'.")
        labels.add(label.lower())
        cid = base = _slug(c.get('id') or label)
        n = 1
        while cid in ids:
            n += 1
            cid = f'{base}-{n}'
        ids.add(cid)
        rids = []
        for rid in c.get('resources') or []:
            rid = int(rid)
            if rid not in used and (valid is None or rid in valid):
                used.add(rid)
                rids.append(rid)
        result.append({'id': cid, 'label': label,
                       'icon': str(c.get('icon') or ''), 'resources': rids})
    return result


def get_categories(dm, resources=None):
    """ Ordered categories of config:resources, or the ones derived from
    config:issues when 'categories' was never saved. """
    config = dm.get_config('resources') or {}
    if 'categories' in config:
        return clean_categories(config['categories'])
    return legacy_categories(dm.get_config('issues', default={}) or {},
                             resources if resources is not None
                             else dm.get_resources())


def save_categories(dm, categories):
    """ Validate and store the categories in config:resources (only that
    key changes). Returns the stored list. """
    rids = [r.id for r in dm.get_resources()]
    categories = clean_categories(categories, rids)
    form = dm.get_form_by_name('config:resources')
    if form is None:
        dm.create_form(name='config:resources',
                       definition={'categories': categories})
    else:
        config = dict(form.definition or {})
        config['categories'] = categories
        dm.update_form(id=form.id, definition=config)  # also the Redis cache
    return categories


def group_by_category(categories, items, key='id'):
    """ Group items (dicts with a resource id in 'key') by category, in the
    categories order, plus OTHER for the rest. Returns a list of
    {'id', 'label', 'icon', 'items'} without empty groups. """
    where = {}
    for c in categories:
        for rid in c.get('resources') or []:
            where.setdefault(rid, c['id'])
    groups = {c['id']: dict(id=c['id'], label=c['label'],
                            icon=c.get('icon', ''), items=[])
              for c in categories}
    other = dict(OTHER, items=[])
    for i in items:
        groups.get(where.get(i.get(key)), other)['items'].append(i)
    return [g for g in list(groups.values()) + [other] if g['items']]
