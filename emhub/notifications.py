# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# **************************************************************************
"""
Configurable email notifications.

Code declares the events (what can happen): an id, the variables of its
context, the recipient kinds that make sense and the default recipients
and templates. The 'config:notifications' form stores only what differs
from those defaults, and rules: extra notifications on an event, sent when
all their conditions match the event context.

    app.nm.register(Event('project.sample_ready', ...))     # declare
    app.notify('project.sample_ready', project=p, entry=e)  # fire

Extensions (extra/app_setup.py setup_app) can register new events and
recipient kinds, extend or update the core events, or remove them.

config:notifications:
    {
      "enabled": true,
      "subject_prefix": "[EMhub] ",
      "footer": "...",
      "events": {
        "<event id>": {"enabled": true, "recipients": {"owner": "to", "staff": "cc"},
                       "extra": ["a@b.org"], "skip_actor": true,
                       "subject": "...", "body": "..."}
      },
      "rules": [
        {"id": "krios-team", "event": "issue.created", "label": "...", "enabled": true,
         "when": [{"field": "resource.name", "op": "in", "value": ["Krios01"]}],
         "recipients": {"extra": "to"}, "extra": ["krios@b.org"],
         "subject": "...", "body": "..."}      # optional, else the event's
      ]
    }

Every matching rule sends its own message, besides the event's own one.
Messages are plain text. Templates are Jinja, rendered in a sandbox with
a context of plain values (never DB objects).

Delivery (app config MAIL_BACKEND):
    smtp     Flask-Mail (default when MAIL_SERVER is set)
    outbox   never sends: each message is written as .eml to
             <instance>/notifications/outbox (default without MAIL_SERVER)
    memory   kept in app.nm.outbox (default with TESTING)
MAIL_REDIRECT_TO (smtp): send every message to this address instead.

Every message is logged in <instance>/notifications/log.jsonl.
"""

import copy
import datetime as dt
import email.message
import email.utils
import json
import os
import re
import threading
import traceback
import uuid

import jinja2
from jinja2.sandbox import SandboxedEnvironment

MODES = ('to', 'cc', 'bcc')
CONFIG_NAME = 'notifications'
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')

# Condition operators of the rules
OPS = {
    'eq': 'is',
    'ne': 'is not',
    'in': 'is one of',
    'not_in': 'is not one of',
    'gte': '≥',
    'lte': '≤',
    'contains': 'contains',
    'empty': 'is empty',
    'not_empty': 'is not empty',
    'changed': 'changed',
    'changed_to': 'changed to',
}
NO_VALUE_OPS = {'empty', 'not_empty', 'changed'}


class Event:
    """ A notification event declared in code.

    Args:
        id: unique id, 'area.name' (e.g. 'project.sample_ready').
        group: group shown in the UI (e.g. 'Projects').
        label: short name for the UI.
        description: when the event is fired.
        context: function(nm, **objs) -> dict of plain values (the
            template variables). objs are the keyword arguments of notify.
        recipients: default recipients, {kind: 'to'|'cc'|'bcc'}.
        allowed: recipient kinds that make sense for this event.
        extra: default extra emails.
        subject: default subject template.
        template: default body template file (in the templates folders,
            so extra/templates can replace it), or body: the template text.
        sample: function(nm) -> objs for notify, to preview the event.
        choices: function(nm) -> {field: [values]}, for the rule editor.
        enabled: enabled by default.
        skip_actor: do not email the user who did the action.
        locked: the config can not change the event (only code can).
        secret: names of the objects (e.g. 'token') whose values are in
            the message but must not be kept in the log.
    """
    def __init__(self, id, group='', label='', description='', context=None,
                 recipients=None, allowed=None, extra=None, subject='',
                 template=None, body='', sample=None, choices=None,
                 enabled=True, skip_actor=False, locked=False, secret=None):
        self.id = id
        self.group = group or id.split('.')[0].capitalize()
        self.label = label or id
        self.description = description
        self.contexts = [context] if context else []
        self.recipients = dict(recipients or {})
        self.allowed = list(allowed or self.recipients.keys())
        for k in self.recipients:
            if k not in self.allowed:
                self.allowed.append(k)
        if 'extra' not in self.allowed:
            self.allowed.append('extra')
        self.extra = list(extra or [])
        self.subject = subject
        self.template = template
        self.body = body
        self.sample = sample
        self.choices = [choices] if choices else []
        self.enabled = enabled
        self.skip_actor = skip_actor
        self.locked = locked
        self.secret = list(secret or [])

    def defaults(self):
        return {'enabled': self.enabled, 'recipients': dict(self.recipients),
                'extra': list(self.extra), 'skip_actor': self.skip_actor,
                'subject': self.subject, 'body': None}


class RecipientKind:
    """ resolve(nm, objs, settings) -> list of User objects or emails. """
    def __init__(self, name, label, resolve, description=''):
        self.name = name
        self.label = label
        self.resolve = resolve
        self.description = description


# ----------------------------- Helpers -------------------------------------
def get_field(ctx, path):
    """ Value of a dotted path in a dict (None if missing). """
    value = ctx
    for k in str(path).split('.'):
        if isinstance(value, dict):
            value = value.get(k)
        else:
            return None
    return value


def flatten(ctx, prefix='', out=None):
    """ Dotted paths of a context dict: {'project.title': 'X', ...}.
    Lists of dicts are kept as one variable. """
    out = {} if out is None else out
    for k, v in (ctx or {}).items():
        key = f"{prefix}{k}"
        if isinstance(v, dict) and v:
            flatten(v, key + '.', out)
        else:
            out[key] = v
    return out


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def match_condition(ctx, cond):
    """ True if a rule condition {field, op, value} matches the context. """
    field, op, value = cond.get('field', ''), cond.get('op', 'eq'), cond.get('value')
    current = get_field(ctx, field)

    def _s(v):
        return '' if v is None else str(v)

    if op == 'eq':
        return _s(current) == _s(value)
    if op == 'ne':
        return _s(current) != _s(value)
    if op in ('in', 'not_in'):
        values = value if isinstance(value, list) else [value]
        found = _s(current) in [_s(v) for v in values]
        return found if op == 'in' else not found
    if op in ('gte', 'lte'):
        a, b = _num(current), _num(value)
        if a is None or b is None:
            return False
        return a >= b if op == 'gte' else a <= b
    if op == 'contains':
        if isinstance(current, (list, tuple, set)):
            return _s(value) in [_s(v) for v in current]
        return _s(value) in _s(current)
    if op == 'empty':
        return current in (None, '', [], {})
    if op == 'not_empty':
        return current not in (None, '', [], {})
    if op in ('changed', 'changed_to'):
        old = ctx.get('old')
        if not isinstance(old, dict):
            return False
        before = get_field(old, field)
        if _s(before) == _s(current):
            return False
        return op == 'changed' or _s(current) == _s(value)
    raise ValueError(f"Unknown operator '{op}'")


def _emails(values):
    """ Clean list of emails from a list or a text. """
    if isinstance(values, str):
        values = re.split(r'[\s,;]+', values)
    return [str(e).strip() for e in (values or []) if str(e).strip()]


def _user_ns(u):
    """ Plain values of a user for the templates. """
    if u is None:
        return {}
    return {'id': u.id, 'name': u.name, 'email': u.email}


# ----------------------------- Backends ------------------------------------
class SmtpBackend:
    name = 'smtp'

    def __init__(self, app):
        import flask_mail
        self._app = app
        self._mail = flask_mail.Mail(app)
        self._flask_mail = flask_mail

    def deliver(self, nm, msg):
        redirect = self._app.config.get('MAIL_REDIRECT_TO')
        to, cc, bcc = msg['to'], msg['cc'], msg['bcc']
        subject = msg['subject']
        if redirect:
            subject = f"{subject} [to: {', '.join(to + cc + bcc)}]"
            to, cc, bcc = [redirect], [], []
        m = self._flask_mail.Message(subject, sender=msg['sender'],
                                     recipients=to, cc=cc, bcc=bcc)
        m.body = msg['body']

        def _send():
            with self._app.app_context():
                try:
                    self._mail.send(m)
                    nm.log_status(msg, 'sent')
                except Exception as e:
                    nm.log_status(msg, 'failed', error=str(e))
                    self._app.logger.error(f"Email {msg['id']} failed: {e}")

        threading.Thread(target=_send, daemon=True).start()
        return 'sending'


class OutboxBackend:
    """ Never sends: writes each message to <instance>/notifications/outbox. """
    name = 'outbox'

    def __init__(self, folder):
        self.folder = folder

    def deliver(self, nm, msg):
        os.makedirs(self.folder, exist_ok=True)
        with open(os.path.join(self.folder, f"{msg['id']}.eml"), 'w') as f:
            f.write(as_eml(msg))
        return 'captured'


class MemoryBackend:
    """ Keeps the messages in a list (for the tests). """
    name = 'memory'

    def __init__(self):
        self.messages = []

    def deliver(self, nm, msg):
        self.messages.append(msg)
        return 'captured'


def as_eml(msg):
    m = email.message.EmailMessage()
    m['Subject'] = msg['subject']
    m['From'] = msg['sender'] or 'emhub'
    if msg['to']:
        m['To'] = ', '.join(msg['to'])
    if msg['cc']:
        m['Cc'] = ', '.join(msg['cc'])
    if msg['bcc']:
        m['Bcc'] = ', '.join(msg['bcc'])
    m['Date'] = email.utils.format_datetime(dt.datetime.now(dt.timezone.utc))
    m['X-EMhub-Event'] = msg['name']
    m.set_content(msg['body'] or '')
    return m.as_string()


# ------------------------- Notification manager ----------------------------
class NotificationManager:
    """ Registry of the events, rendering, recipients, delivery and log.
    One instance in app.nm. """

    def __init__(self, app, folder=None):
        self.app = app
        self.events = {}
        self.removed = set()
        self.kinds = {}
        self.folder = folder or os.path.join(app.instance_path, 'notifications')
        self.log_path = os.path.join(self.folder, 'log.jsonl')
        self._lock = threading.Lock()
        self.env = self._create_env()
        self.backend = self._create_backend()
        self._register_kinds()

    # ---------------------------- Setup -----------------------------------
    def _create_env(self):
        env = SandboxedEnvironment(keep_trailing_newline=True, autoescape=False)
        env.filters['pretty_date'] = lambda d: (
            d.strftime('%Y/%m/%d') if hasattr(d, 'strftime') else str(d or ''))
        env.filters['pretty_datetime'] = lambda d: (
            d.strftime('%Y/%m/%d %H:%M') if hasattr(d, 'strftime') else str(d or ''))
        return env

    def _create_backend(self):
        config = self.app.config
        name = config.get('MAIL_BACKEND') or (
            'memory' if config.get('TESTING') else
            'smtp' if config.get('MAIL_SERVER') else 'outbox')
        return self.create_backend(name)

    def create_backend(self, name):
        if name == 'smtp':
            return SmtpBackend(self.app)
        if name == 'outbox':
            return OutboxBackend(os.path.join(self.folder, 'outbox'))
        if name == 'memory':
            return MemoryBackend()
        raise ValueError(f"Unknown MAIL_BACKEND '{name}' (smtp, outbox or memory)")

    @property
    def outbox(self):
        """ Captured messages of the memory backend. """
        return getattr(self.backend, 'messages', [])

    def _register_kinds(self):
        dm = lambda: self.app.dm

        def _owner(objs):
            if objs.get('owner') is not None:
                return objs['owner']
            for k in ('project', 'booking', 'session'):
                if (o := objs.get(k)) is not None:
                    return getattr(o, 'user', None) or getattr(o, 'owner', None)
            return None

        def _pi_of(objs):
            u = _owner(objs) or objs.get('user')
            return u.get_pi() if u is not None else None

        def _collaborators(objs):
            p = objs.get('project')
            if p is None:
                return []
            ids = [int(i) for i in (p.collaborators_ids or []) if str(i).isdigit()]
            return [u for u in (dm().get_user_by(id=i) for i in ids) if u]

        def _lab(objs):
            pi = _pi_of(objs)
            return [pi] + list(pi.get_lab_members()) if pi else []

        def _staff(objs):
            return [u for u in dm().get_users() if 'manager' in (u.roles or [])]

        for k in [
            RecipientKind('user', 'User', lambda nm, o, s: [o.get('user')],
                          'The user the event is about'),
            RecipientKind('owner', 'Owner', lambda nm, o, s: [_owner(o)],
                          'Owner of the project, booking or session'),
            RecipientKind('pi', 'PI', lambda nm, o, s: [_pi_of(o)],
                          "PI of the owner (or of the user)"),
            RecipientKind('collaborators', 'Collaborators',
                          lambda nm, o, s: _collaborators(o), 'Project collaborators'),
            RecipientKind('lab', 'Lab', lambda nm, o, s: _lab(o),
                          "The PI and all members of the lab"),
            RecipientKind('staff', 'Staff', lambda nm, o, s: _staff(o),
                          "Facility managers (users with the 'manager' role)"),
            RecipientKind('extra', 'Extra emails',
                          lambda nm, o, s: _emails(s.get('extra')),
                          'The extra emails of the event or rule'),
        ]:
            self.kinds[k.name] = k

    # ------------------------- Registry API --------------------------------
    def register(self, event, replace=False):
        if event.id in self.events and not replace:
            raise Exception(f"Notification event '{event.id}' already exists")
        self.events[event.id] = event
        self.removed.discard(event.id)
        return event

    def register_recipient(self, name, label, resolve, description=''):
        """ resolve(nm, objs, settings) -> list of users or emails. """
        self.kinds[name] = RecipientKind(name, label, resolve, description)

    def extend(self, event_id, context=None, allow=None, choices=None):
        """ Add variables (a context function run after the others) and
        recipient kinds to an existing event. """
        ev = self.events[event_id]
        if context:
            ev.contexts.append(context)
        if choices:
            ev.choices.append(choices)
        for k in allow or []:
            if k not in ev.allowed:
                ev.allowed.append(k)
        return ev

    def update(self, event_id, **attrs):
        """ Change the defaults of an event (config still overrides them). """
        ev = self.events[event_id]
        for k, v in attrs.items():
            if not hasattr(ev, k):
                raise AttributeError(f"Event has no attribute '{k}'")
            setattr(ev, k, v)
        return ev

    def remove(self, event_id):
        """ The event is not used in this instance: notify does nothing. """
        self.events.pop(event_id, None)
        self.removed.add(event_id)

    # ---------------------------- Config -----------------------------------
    def config(self):
        form = self.app.dm.get_form_by(name=f'config:{CONFIG_NAME}')
        return copy.deepcopy(form.definition or {}) if form else {}

    def settings(self, event, config=None):
        """ Effective settings of an event: code defaults + config. """
        s = event.defaults()
        if not event.locked:
            over = ((config if config is not None else self.config())
                    .get('events') or {}).get(event.id) or {}
            for k in ('enabled', 'skip_actor', 'subject', 'body'):
                if over.get(k) not in (None, ''):
                    s[k] = over[k]
            if 'recipients' in over:
                s['recipients'] = {k: v for k, v in (over['recipients'] or {}).items()
                                   if k in event.allowed}
            if 'extra' in over:
                s['extra'] = _emails(over['extra'])
        return s

    def default_body(self, event):
        if event.template:
            try:
                src, _, _ = self.app.jinja_loader.get_source(self.app.jinja_env, event.template)
                return src
            except jinja2.TemplateNotFound:
                self.app.logger.error(f"Missing template {event.template} of {event.id}")
                return ''
        return event.body or ''

    def rules(self, event_id, config=None):
        config = config if config is not None else self.config()
        return [r for r in config.get('rules') or [] if r.get('event') == event_id]

    # ---------------------------- Context ----------------------------------
    def context(self, event, objs):
        """ Plain dict of template variables of the event. """
        ctx = {}
        actor = objs.get('actor')
        ctx['actor'] = _user_ns(actor)
        ctx['now'] = self.app.dm.now() if hasattr(self.app, 'dm') else None
        for func in event.contexts:
            ctx.update(func(self, **objs) or {})
        return ctx

    def choices(self, event):
        out = {}
        for func in event.choices:
            try:
                out.update(func(self) or {})
            except Exception as e:
                self.app.logger.error(f"Choices of {event.id}: {e}")
        return out

    def variables(self, event, ctx=None):
        """ Dotted names of the variables of an event (from its sample). """
        if ctx is None:
            objs = self.sample(event)
            ctx = self.context(event, objs) if objs is not None else {}
        return sorted(k for k in flatten(ctx).keys() if not k.startswith('old.'))

    def sample(self, event):
        if not event.sample:
            return None
        try:
            objs = event.sample(self)
        except Exception as e:
            self.app.logger.error(f"Sample of {event.id}: {e}\n{traceback.format_exc()}")
            return None
        if objs is not None:
            objs.setdefault('actor', self._current_user())
        return objs

    def _current_user(self):
        user = getattr(self.app, 'user', None)
        try:
            return user if user is not None and user.is_authenticated else None
        except Exception:
            return None

    # --------------------------- Rendering ---------------------------------
    def render(self, text, ctx, strict=False):
        env = self.env
        if strict:
            env = SandboxedEnvironment(keep_trailing_newline=True, autoescape=False,
                                       undefined=jinja2.StrictUndefined)
            env.filters.update(self.env.filters)
        return env.from_string(text or '').render(**ctx)

    def recipients(self, event, settings, objs, actor=None):
        """ {'to': [...], 'cc': [...], 'bcc': [...]} of emails. """
        out = {m: [] for m in MODES}
        seen = set()
        skip = (actor.email or '').lower() if (actor is not None and settings.get('skip_actor')
                                               and getattr(actor, 'email', None)) else None
        for mode in MODES:
            for kind_name, kmode in (settings.get('recipients') or {}).items():
                if kmode != mode or kind_name not in event.allowed:
                    continue
                kind = self.kinds.get(kind_name)
                if kind is None:
                    continue
                for r in kind.resolve(self, objs, settings) or []:
                    if r is None:
                        continue
                    if isinstance(r, str):
                        addr = r
                    else:
                        if not getattr(r, 'is_active', True):
                            continue
                        addr = getattr(r, 'email', '') or ''
                    addr = addr.strip()
                    key = addr.lower()
                    if not addr or key in seen or key == skip or not EMAIL_RE.match(addr):
                        continue
                    seen.add(key)
                    out[mode].append(addr)
        return out

    def build(self, event, objs, settings, config, ctx, name, subject=None,
              body=None, strict=False):
        """ The message of the event (or one of its rules). """
        body_tpl = body if body is not None else (settings.get('body') or self.default_body(event))
        subj_tpl = subject if subject is not None else settings.get('subject', '')
        prefix = config.get('subject_prefix') or ''
        footer = config.get('footer') or ''
        text = self.render(body_tpl, ctx, strict)
        if footer:
            text = text.rstrip('\n') + '\n\n-- \n' + self.render(footer, ctx, strict) + '\n'
        rcpt = self.recipients(event, settings, objs, objs.get('actor'))
        secrets = [str(objs[k]) for k in event.secret if objs.get(k)]
        return {
            'id': uuid.uuid4().hex[:12],
            'date': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
            'event': event.id,
            'rule': name if name != event.id else None,
            'name': name,
            'sender': self.app.config.get('MAIL_DEFAULT_SENDER', ''),
            'subject': prefix + ' '.join(self.render(subj_tpl, ctx, strict).split()),
            'body': text,
            **rcpt,
            # Not logged, see _log_record
            **({'secrets': secrets} if secrets else {}),
        }

    def messages(self, event_id, objs, config=None, subject=None, body=None,
                 strict=False, only=None):
        """ Messages that the event would send: (message, error) pairs.
        Each matching rule gives its own message. """
        event = self.events[event_id]
        config = config if config is not None else self.config()
        ctx = self.context(event, objs)
        out = []
        if config.get('enabled', True) is False and not event.locked:
            return out, ctx
        s = self.settings(event, config)

        def _build(settings, name, subj, text):
            try:
                return self.build(event, objs, settings, config, ctx, name,
                                  subj, text, strict), None
            except Exception as e:
                if strict:
                    raise
                # A text from the config that fails: use the code default
                self.app.logger.error(f"Notification {name}: {e}, using the default texts")
                try:
                    d = dict(settings, subject=event.subject, body=None)
                    return self.build(event, objs, d, {}, ctx, name), None
                except Exception as e2:
                    return None, f"{name}: {e2}"

        if s['enabled'] and only in (None, event.id):
            out.append(_build(s, event.id, subject, body))
        for rule in self.rules(event.id, config):
            name = f"{event.id}/{rule.get('id', '')}"
            if rule.get('enabled', True) is False or only not in (None, name):
                continue
            try:
                if not all(match_condition(ctx, c) for c in rule.get('when') or []):
                    continue
            except Exception as e:
                out.append((None, f"{name}: {e}"))
                continue
            out.append(_build(self.rule_settings(s, rule), name,
                              rule.get('subject') or subject, rule.get('body') or body))
        return out, ctx

    @staticmethod
    def rule_settings(settings, rule):
        """ Settings of a rule: its recipients, the texts of the event. """
        return dict(settings, recipients=dict(rule.get('recipients') or {}),
                    extra=_emails(rule.get('extra')),
                    skip_actor=rule.get('skip_actor', settings['skip_actor']))

    def preview(self, name, config, test=False):
        """ Message of an event or rule ('event' or 'event/rule') with the
        sample data of the event, rendered strictly (undefined variables are
        errors). A rule is rendered even if its conditions do not match the
        sample. With test, the message is logged as 'test' (never sent).
        Returns (message, matched, context). """
        event_id, _, rule_id = name.partition('/')
        event = self.events.get(event_id)
        if event is None:
            raise Exception(f"Unknown event '{event_id}'")
        objs = self.sample(event)
        if objs is None:
            raise Exception("There is no sample data for this event yet "
                            "(e.g. nothing of this kind in the database).")
        ctx = self.context(event, objs)
        s = self.settings(event, config)
        matched = True
        if rule_id:
            rule = next((r for r in self.rules(event_id, config)
                         if r.get('id') == rule_id), None)
            if rule is None:
                raise Exception(f"Unknown rule '{rule_id}'")
            matched = all(match_condition(ctx, c) for c in rule.get('when') or [])
            msg = self.build(event, objs, self.rule_settings(s, rule), config, ctx,
                             name, rule.get('subject') or None, rule.get('body') or None,
                             strict=True)
        else:
            msg = self.build(event, objs, s, config, ctx, name, strict=True)
        if test:
            msg = self.deliver(msg, test=True)
        return msg, matched, ctx

    # ---------------------------- Sending ----------------------------------
    def notify(self, event_id, subject=None, body=None, **objs):
        """ Fire an event: send its message and the ones of its matching
        rules. Never raises: errors are logged. Returns the log records. """
        if event_id in self.removed:
            return []
        if event_id not in self.events:
            if self.app.config.get('TESTING'):
                raise KeyError(f"Unknown notification event '{event_id}'")
            self.app.logger.error(f"Unknown notification event '{event_id}'")
            return []
        objs.setdefault('actor', self._current_user())
        records = []
        try:
            msgs, _ = self.messages(event_id, objs, subject=subject, body=body)
        except Exception as e:
            self.app.logger.error(f"Notification {event_id}: {e}\n{traceback.format_exc()}")
            return [self.log({'event': event_id, 'name': event_id, 'status': 'failed',
                              'error': str(e)})]
        for msg, error in msgs:
            if error:
                self.app.logger.error(f"Notification {error}")
                records.append(self.log({'event': event_id, 'name': error.split(':')[0],
                                         'status': 'failed', 'error': error}))
            else:
                records.append(self.deliver(msg))
        return records

    def deliver(self, msg, test=False):
        if not (msg['to'] or msg['cc'] or msg['bcc']):
            msg['status'] = 'skipped'
            msg['error'] = 'No recipients'
        elif test:
            msg['status'] = 'test'
        else:
            try:
                msg['status'] = self.backend.deliver(self, msg)
            except Exception as e:
                msg['status'] = 'failed'
                msg['error'] = str(e)
                self.app.logger.error(f"Email {msg['name']} failed: {e}")
        msg['backend'] = self.backend.name
        return self.log(self._log_record(msg))

    @staticmethod
    def _log_record(msg):
        """ The message as it is kept in the log: without its secret values
        (e.g. the token of a password reset link, which anyone reading
        the log could use). The email itself has them. """
        secrets = msg.get('secrets')
        if not secrets:
            return msg
        record = {k: v for k, v in msg.items() if k != 'secrets'}
        for secret in secrets:
            record['body'] = (record.get('body') or '').replace(secret, '***')
        record['redacted'] = True
        return record

    def send_mail(self, recipients, subject, body, name='direct'):
        """ A message without event (e.g. the send_email API). """
        msg = {'id': uuid.uuid4().hex[:12],
               'date': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
               'event': name, 'rule': None, 'name': name,
               'sender': self.app.config.get('MAIL_DEFAULT_SENDER', ''),
               'subject': subject, 'body': body,
               'to': [e for e in _emails(recipients) if EMAIL_RE.match(e)],
               'cc': [], 'bcc': []}
        return self.deliver(msg)

    # ------------------------------ Log ------------------------------------
    def log(self, record):
        record = dict(record)
        record.setdefault('id', uuid.uuid4().hex[:12])
        record.setdefault('date', dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'))
        try:
            with self._lock:
                os.makedirs(self.folder, exist_ok=True)
                with open(self.log_path, 'a') as f:
                    f.write(json.dumps(record, default=str) + '\n')
        except Exception as e:
            self.app.logger.error(f"Notification log: {e}")
        return record

    def log_status(self, msg, status, error=None):
        """ Later status of a message (e.g. the smtp thread result). """
        self.log({'id': msg['id'], 'update': True, 'status': status,
                  'error': error,
                  'date': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')})

    def read_log(self, limit=200):
        """ Last records of the log, newest first, status updates merged. """
        if not os.path.exists(self.log_path):
            return []
        records, order = {}, []
        with open(self.log_path) as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get('update') and r['id'] in records:
                    records[r['id']].update(status=r['status'], error=r.get('error'))
                elif not r.get('update'):
                    records[r['id']] = r
                    order.append(r['id'])
        return [records[i] for i in reversed(order[-limit:])]

    # --------------------------- Validation --------------------------------
    def validate(self, config):
        """ Errors of a config:notifications definition (list of str). """
        errors = []
        for eid, over in (config.get('events') or {}).items():
            ev = self.events.get(eid)
            if ev is None:
                continue  # unknown or removed: kept, ignored
            for k, mode in (over.get('recipients') or {}).items():
                if k not in ev.allowed:
                    errors.append(f"{eid}: recipient '{k}' is not allowed")
                elif mode and mode not in MODES:
                    errors.append(f"{eid}: recipient '{k}' mode '{mode}'")
            for e in _emails(over.get('extra')):
                if not EMAIL_RE.match(e):
                    errors.append(f"{eid}: invalid email '{e}'")
            for k in ('subject', 'body'):
                try:
                    self.env.parse(over.get(k) or '')
                except jinja2.TemplateSyntaxError as e:
                    errors.append(f"{eid} {k}: {e}")
        ids = set()
        for r in config.get('rules') or []:
            rid, eid = r.get('id', ''), r.get('event', '')
            name = f"Rule '{r.get('label') or rid}'"
            if not re.match(r'^[\w-]+$', rid or ''):
                errors.append(f"{name}: invalid id '{rid}'")
            if (eid, rid) in ids:
                errors.append(f"{name}: duplicated id")
            ids.add((eid, rid))
            ev = self.events.get(eid)
            if ev is None:
                errors.append(f"{name}: unknown event '{eid}'")
                continue
            if ev.locked:
                errors.append(f"{name}: event '{eid}' is locked")
            for c in r.get('when') or []:
                if c.get('op') not in OPS:
                    errors.append(f"{name}: unknown operator '{c.get('op')}'")
                if not c.get('field'):
                    errors.append(f"{name}: condition without field")
            for k, mode in (r.get('recipients') or {}).items():
                if k not in ev.allowed:
                    errors.append(f"{name}: recipient '{k}' is not allowed")
                elif mode and mode not in MODES:
                    errors.append(f"{name}: recipient '{k}' mode '{mode}'")
            for e in _emails(r.get('extra')):
                if not EMAIL_RE.match(e):
                    errors.append(f"{name}: invalid email '{e}'")
            for k in ('subject', 'body'):
                try:
                    self.env.parse(r.get(k) or '')
                except jinja2.TemplateSyntaxError as e:
                    errors.append(f"{name} {k}: {e}")
        return errors

    def check_fields(self, config):
        """ Warnings for rule conditions on fields the event does not have
        (computed from the samples, so only when a sample exists). """
        warnings = []
        for r in config.get('rules') or []:
            ev = self.events.get(r.get('event', ''))
            if ev is None or not r.get('when'):
                continue
            objs = self.sample(ev)
            if objs is None:
                continue
            fields = set(self.variables(ev, self.context(ev, objs)))
            for c in r['when']:
                f = c.get('field', '')
                if f not in fields and not any(x.startswith(f + '.') for x in fields):
                    warnings.append(f"Rule '{r.get('label') or r.get('id')}': "
                                    f"unknown field '{f}'")
        return warnings
