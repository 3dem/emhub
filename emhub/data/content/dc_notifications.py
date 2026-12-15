# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
"""
Notifications page (managers and admins): the events declared in code with
their settings and rules from 'config:notifications', and the Outbox (log
of the messages). See emhub/notifications.py and notifications.html.
The page saves through the api 'notifications_save' (validated).
"""

from emhub.notifications import OPS, NO_VALUE_OPS, MODES


def register_content(dc):

    def _nm():
        return dc.app.nm

    @dc.content
    def notifications(**kwargs):
        """ Events, rules and outbox of the email notifications. """
        if not dc.app.user.is_manager:
            raise Exception("Only managers can edit the notifications.")
        nm = _nm()
        config = nm.config()
        config.setdefault('events', {})
        config.setdefault('rules', [])

        events = []
        for ev in nm.events.values():
            objs = nm.sample(ev)
            variables, sample_error = [], None
            if objs is not None:
                try:
                    variables = nm.variables(ev, nm.context(ev, objs))
                except Exception as e:
                    sample_error = str(e)
            defaults = ev.defaults()
            defaults['body'] = nm.default_body(ev)
            events.append({
                'id': ev.id, 'group': ev.group, 'label': ev.label,
                'description': ev.description, 'locked': ev.locked,
                'allowed': [{'name': k, 'label': nm.kinds[k].label,
                             'description': nm.kinds[k].description}
                            for k in ev.allowed if k in nm.kinds],
                'defaults': defaults,
                'variables': variables,
                'has_sample': objs is not None,
                'sample_error': sample_error,
                'choices': nm.choices(ev),
            })

        # Last message of each event or rule
        log = nm.read_log(limit=500)
        last = {}
        for r in log:
            if r.get('status') != 'test':
                last.setdefault(r.get('name'), r.get('date'))

        unknown = sorted(eid for eid in config['events'] if eid not in nm.events)
        backend = nm.backend.name
        redirect = dc.app.config.get('MAIL_REDIRECT_TO') if backend == 'smtp' else None
        return {
            'config': config,
            'events': events,
            'unknown': unknown,
            'removed': sorted(nm.removed),
            'last': last,
            'log': log[:300],
            'backend': backend,
            'redirect': redirect,
            'ops': OPS,
            'no_value_ops': sorted(NO_VALUE_OPS),
            'modes': list(MODES),
            'selected_group': kwargs.get('group', ''),
        }
