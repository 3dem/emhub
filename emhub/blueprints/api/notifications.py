# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
"""
API of the Notifications page (managers): preview and test an event or rule
with sample data, save config:notifications (validated), resend a message.
See emhub/notifications.py.
"""

import datetime as dt
import uuid

import flask_login
from flask import current_app as app

from emhub.notifications import CONFIG_NAME

from .common import api_bp, manager_required, _handle_item


def _message(msg, matched=True):
    result = {k: msg.get(k) for k in ('id', 'name', 'subject', 'body', 'to', 'cc',
                                      'bcc', 'status', 'error')}
    result['matched'] = matched  # no dict union: the server runs Python 3.8
    return result


@api_bp.route('/notifications_preview', methods=['POST'])
@flask_login.login_required
@manager_required
def notifications_preview():
    """ attrs: name ('event' or 'event/rule'), config (the edited
    config:notifications), test (log it as a test message, never sent). """
    def handle(**attrs):
        try:
            msg, matched, ctx = app.nm.preview(attrs['name'], attrs.get('config') or {},
                                               test=bool(attrs.get('test')))
        except Exception as e:
            return {'error': str(e)}
        return {'message': _message(msg, matched)}

    return _handle_item(handle, None)


@api_bp.route('/notifications_save', methods=['POST'])
@flask_login.login_required
@manager_required
def notifications_save():
    """ attrs: config, the new definition of config:notifications. """
    def handle(**attrs):
        config = attrs.get('config') or {}
        if errors := app.nm.validate(config):
            return {'errors': errors}
        dm = app.dm
        name = f'config:{CONFIG_NAME}'
        form = dm.get_form_by(name=name)
        if form is None:
            form = dm.create_form(name=name, definition=config)
        else:
            form = dm.update_form(id=form.id, definition=config)
        return {'saved': True, 'warnings': app.nm.check_fields(config)}

    return _handle_item(handle, None)


@api_bp.route('/notifications_resend', methods=['POST'])
@flask_login.login_required
@manager_required
def notifications_resend():
    """ attrs: id of a logged message that failed: send it again. """
    def handle(**attrs):
        rec = next((r for r in app.nm.read_log(limit=10000)
                    if r['id'] == attrs['id']), None)
        if rec is None or rec.get('status') != 'failed' or not rec.get('subject'):
            raise Exception("Only failed messages can be sent again.")
        if rec.get('redacted'):
            raise Exception("This message has a link that is not kept in "
                            "the log, so it can not be sent again.")
        msg = {k: rec.get(k) for k in ('event', 'rule', 'name', 'sender',
                                        'subject', 'body')}
        msg.update(to=rec.get('to') or [], cc=rec.get('cc') or [],
                   bcc=rec.get('bcc') or [])
        msg['id'] = uuid.uuid4().hex[:12]
        msg['date'] = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
        msg['resent_from'] = rec['id']
        return {'message': _message(app.nm.deliver(msg))}

    return _handle_item(handle, None)
