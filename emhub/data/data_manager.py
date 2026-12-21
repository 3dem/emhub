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

import datetime as dt
import os
import uuid
import json
import re
from collections import defaultdict

import sqlalchemy
from sqlalchemy.orm.attributes import set_committed_value
from emtools.utils import Pretty

from emhub.utils import datetime_from_isoformat, datetime_to_isoformat
from emhub.notifications import EMAIL_RE
from .data_db import DbManager
from .data_log import DataLog
from .data_models import create_data_models
from .processing import get_processing_project, resolve_processing_path


# ---------------- Parsing of condition/orderBy from API requests -------------
# Only a small grammar is accepted, enough for the queries used by the
# clients (e.g. "id=5", "project_id=3 and type='tomo_processing'"):
#
#    condition  := or_expr
#    or_expr    := and_expr ( OR and_expr )*
#    and_expr   := factor ( AND factor )*
#    factor     := '(' or_expr ')' | comparison
#    comparison := COLUMN OP VALUE | COLUMN [NOT] IN '(' VALUE (',' VALUE)* ')'
#    OP         := = | == | != | <> | < | <= | > | >=
#    VALUE      := integer | float | 'string' | "string"
#
#    order_by   := COLUMN [ASC|DESC] ( ',' COLUMN [ASC|DESC] )*
#
# Values always become bound parameters and column names must be plain
# identifiers, so no SQL from the request reaches the database. Column names
# are not checked against the model, an unknown column fails in the database.

FILTER_MAX_LENGTH = 2000

# Columns that can not be used from a request, even if they exist,
# to avoid guessing their values with comparisons.
FILTER_HIDDEN_COLUMNS = {'password_hash'}

_KEYWORDS = {'and', 'or', 'not', 'in', 'asc', 'desc'}

_OPS = {'=': '=', '==': '=', '!=': '!=', '<>': '!=',
        '<': '<', '<=': '<=', '>': '>', '>=': '>='}

_TOKEN_RE = re.compile(r"""
    (?P<num>-?\d+(?:\.\d+)?(?![\w.]))
  | (?P<str>'[^']*'|"[^"]*")
  | (?P<op><=|>=|!=|<>|==|=|<|>)
  | (?P<lparen>\()
  | (?P<rparen>\))
  | (?P<comma>,)
  | (?P<word>[A-Za-z_]\w*)
""", re.VERBOSE)


class SqlFilterError(ValueError):
    pass


class RegistrationError(ValueError):
    """ Error in a registration request that can be shown to the person
    who sent it (the public page shows no tracebacks). """
    pass


def _tokenize(text):
    if len(text) > FILTER_MAX_LENGTH:
        raise SqlFilterError(f"Too long, max {FILTER_MAX_LENGTH} characters")
    tokens = []
    pos = 0
    while True:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos == len(text):
            return tokens
        m = _TOKEN_RE.match(text, pos)
        if not m:
            raise SqlFilterError(f"Invalid syntax near: {text[pos:pos + 20]!r}")
        tokens.append((m.lastgroup, m.group(m.lastgroup)))
        pos = m.end()


def _column(token):
    kind, value = token
    if kind != 'word' or value.lower() in _KEYWORDS:
        raise SqlFilterError(f"Expected column name, got {value!r}")
    if value.lower() in FILTER_HIDDEN_COLUMNS:
        raise SqlFilterError(f"Column {value!r} can not be used")
    return value


class _ConditionParser:
    def __init__(self, text):
        self.tokens = _tokenize(text)
        self.pos = 0
        self.params = {}

    def _peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else (None, None)

    def _next(self):
        token = self._peek()
        if token[0] is None:
            raise SqlFilterError("Unexpected end of condition")
        self.pos += 1
        return token

    def _is_word(self, word):
        kind, value = self._peek()
        return kind == 'word' and value.lower() == word

    def _expect(self, kind):
        token = self._next()
        if token[0] != kind:
            raise SqlFilterError(f"Expected {kind}, got {token[1]!r}")
        return token

    def _value(self):
        kind, value = self._next()
        if kind == 'num':
            value = float(value) if '.' in value else int(value)
        elif kind == 'str':
            value = value[1:-1]
        else:
            raise SqlFilterError(f"Expected value, got {value!r}")
        name = 'p%d' % len(self.params)
        self.params[name] = value
        return ':' + name

    def parse(self):
        if not self.tokens:
            raise SqlFilterError("Empty condition")
        sql = self._or_expr()
        if self.pos != len(self.tokens):
            raise SqlFilterError(f"Unexpected {self._peek()[1]!r}")
        return sql

    def _or_expr(self):
        parts = [self._and_expr()]
        while self._is_word('or'):
            self.pos += 1
            parts.append(self._and_expr())
        return ' OR '.join(parts)

    def _and_expr(self):
        parts = [self._factor()]
        while self._is_word('and'):
            self.pos += 1
            parts.append(self._factor())
        return ' AND '.join(parts)

    def _factor(self):
        if self._peek()[0] == 'lparen':
            self.pos += 1
            sql = self._or_expr()
            self._expect('rparen')
            return '(%s)' % sql
        return self._comparison()

    def _comparison(self):
        col = _column(self._next())

        negate = self._is_word('not')
        if negate:
            self.pos += 1
        if self._is_word('in'):
            self.pos += 1
            self._expect('lparen')
            values = [self._value()]
            while self._peek()[0] == 'comma':
                self.pos += 1
                values.append(self._value())
            self._expect('rparen')
            return '%s %sIN (%s)' % (col, 'NOT ' if negate else '',
                                     ', '.join(values))
        if negate:
            raise SqlFilterError("Expected IN after NOT")

        kind, op = self._next()
        if kind != 'op':
            raise SqlFilterError(f"Expected operator, got {op!r}")
        return '%s %s %s' % (col, _OPS[op], self._value())


class DataManager(DbManager):
    """ Main class that will manage the sessions and their information.
    """
    def __init__(self, dataPath, dbName='emhub.sqlite',
                 user=None, cleanDb=False, create=True, redis=None):
        self._dataPath = dataPath
        self._sessionsPath = os.path.join(dataPath, 'sessions')
        self._entryFiles = os.path.join(dataPath, 'entry_files')
        self._resourceFiles = os.path.join(dataPath, 'resource_files')

        # Initialize main database
        dbPath = os.path.join(dataPath, dbName)
        self._dbPath = dbPath
        self.init_db(dbPath, cleanDb=cleanDb, create=create)

        self._lastSession = None
        self._user = user  # Logged user

        if create:
            # Create a separate database for logs
            logDbPath = dbPath.replace('.sqlite', '-logs.sqlite')
            self._db_log = DataLog(logDbPath, cleanDb=cleanDb)

            # Create sessions dir if not exists
            os.makedirs(self._sessionsPath, exist_ok=True)

        self.r = redis

    def _create_models(self):
        """ Function called from the init_db method. """
        create_data_models(self)

    def get_cluster_db(self):
        """ Database with the history of the cluster usage
        (emhub-cluster.sqlite, filled by emhub.data.cluster_snapshot),
        or None if it does not exist yet. """
        from .data_cluster import DataCluster, cluster_db_path
        path = cluster_db_path(self._dbPath)
        if not os.path.exists(path):
            return None
        if getattr(self, '_db_cluster', None) is None:
            self._db_cluster = DataCluster(path)
        return self._db_cluster

    def log(self, log_type, log_name, *args, **kwargs):
        # No id without a logged user (e.g. a public registration request)
        log_user_id = getattr(self._user, 'id', None)

        self._db_log.log(log_user_id, log_type, log_name,
                         *args, **kwargs)

    def get_logs(self, limit=None):
        return self._db_log.get_logs(limit=limit)

    # ------------------------- USERS ----------------------------------
    def get_user_extra_roles(self):
        return self.get_config('users').get('extra_roles', [])

    def get_staff_units(self):
        for role in self.get_user_extra_roles():
            if role.startswith('staff-'):
                yield role.replace('staff-', '')

    @property
    def USER_ROLES(self):
        roles = list(self.User.ROLES)
        roles.extend(self.get_user_extra_roles())
        return roles

    def create_admin(self, password='admin'):
        """ Create special user 'admin'. """
        admin = self.create_user(username='admin',
                                 email='admin@emhub.org',
                                 password=password,
                                 name='admin',
                                 roles=['admin'],
                                 pi_id=None)

        if self._user is None:
            self._user = admin

    def create_basic_users(self):
        users = []
        for user in ['admin', 'manager', 'user']:
            users.append(self.create_user(
                username=user,
                email=user + '@emhub.org',
                password=user,
                name=user,
                roles=[user],
                pi_id=None
            ))
        if self._user is None:
            self._user = users[0]


    def create_user(self, **attrs):
        """ Create a new user in the DB. """
        if self._user is not None and not self._user.is_manager:
            raise Exception("Only 'managers' or 'admins' can register new users.")

        def __check_uniq(attrName):
            attr = attrs.get(attrName, None)
            if not attr or not attr.strip():
                raise Exception(f"Input '{attrName}' should have a value")
            if self.get_user_by(**{attrName: attr}) is not None:
                raise Exception(f"There is already an existing user with "
                                f"'{attrName}={attr}' and it should be unique.")

        __check_uniq('email')
        __check_uniq('username')

        #self.get_user_by(id=attrs['id'])
        attrs['password_hash'] = self.User.create_password_hash(attrs['password'])
        del attrs['password']

        # FIXME Check why when there are no user pi_id is {}
        # this is a temporary fix now
        attrs['pi_id'] = attrs['pi_id'] or None

        user = self.__create_item(self.User, **attrs)
        return user

    def update_user(self, **attrs):
        """ Update an existing user.
        The pi_id is only changed when provided (an empty value clears it).
        """
        self.__check_user_update(attrs)

        if 'pi_id' in attrs:
            try:
                attrs['pi_id'] = int(attrs['pi_id'])
            except (TypeError, ValueError):
                attrs['pi_id'] = None

        if 'password' in attrs:
            attrs['password_hash'] = self.User.create_password_hash(attrs['password'])
            del attrs['password']
            # An open reset link no longer works: saved in the same commit
            # as the new password (__update_item calls this before it)
            attrs['special_update'] = lambda user, kwargs: user.clear_reset_token()

        if 'roles' in attrs and not self._user.is_admin:
            # Only 'admin' users can add or remove 'admin' role
            if 'admin' in attrs['roles']:
                raise Exception("Only 'admin' users can assign 'admin' role.")
            else:
                user = self.get_user_by(id=attrs['id'])
                if user.is_admin:
                    raise Exception("Only 'admin' users can remove 'admin' role.")

        return self.__update_item(self.User, **attrs)

    def reset_password_with_token(self, token, password, accept=None):
        """ Set the password of the user of a valid reset token and make the
        token invalid, in one SQLite write transaction: BEGIN IMMEDIATE takes
        the write lock, so a parallel request with the same token (or a new
        token replacing it) waits here and then finds the token used.
        'accept' (optional) is called with the user and can refuse it.
        Returns the user, or None if the token is not valid. """
        self.commit()  # end the session's transaction, if one is open
        self._db_session.execute(sqlalchemy.text('BEGIN IMMEDIATE'))
        try:
            user = self.User.verify_reset_password_token(token)
            if user is None or (accept is not None and not accept(user)):
                self.commit()  # release the write lock
                return None
            user.set_password(password)
            user.clear_reset_token()
            self.commit()
            return user
        except Exception:
            self._db_session.rollback()
            raise

    # Fields that a non-manager can change in their own user
    USER_SELF_FIELDS = {'id', 'name', 'phone', 'password', 'profile_image',
                        'extra', 'log_operation'}
    # Keys in User.extra that only managers can change
    USER_MANAGER_EXTRA = {'independent_resources', 'restricted_resources', 'auth_local', 'reset_token',
                          'invoice', 'university'}

    def __check_user_update(self, attrs):
        """ Non-managers can only update some fields of their own user. """
        if self._user is None or self._user.is_manager:
            return

        try:
            uid = int(attrs.get('id'))
        except (TypeError, ValueError):
            uid = None

        if uid != self._user.id:
            raise Exception("Only 'managers' can update other users.")

        fields = set(attrs) - self.USER_SELF_FIELDS
        fields |= set(attrs.get('extra') or {}) & self.USER_MANAGER_EXTRA
        if fields:
            raise Exception("Only 'managers' can update: %s"
                            % ', '.join(sorted(fields)))

    def delete_user(self, **attrs):
        """ Delete a given user. """
        uid = attrs['id']

        # Check that there are not bookings related to this user
        bookings = self.get_user_bookings(uid)

        def _error(msg):
            raise Exception(f"This user can not be deleted, {msg}.")

        if bookings:
            _error("deleted, there are associated bookings. ")

        user = self.get_user_by(id=uid)

        if user.lab_members:
            _error("there are associated lab members.")

        self.delete(user)
        return user

    def get_users(self, condition=None, orderBy=None, asJson=False):
        return self.__items_from_query(self.User,
                                       condition=condition,
                                       orderBy=orderBy,
                                       asJson=asJson)

    def get_user_by(self, **kwargs):
        """ This should return a single user or None. """
        return self.__item_by(self.User, **kwargs)

    def get_user_group(self, user):
        pi = user.get_pi()
        user_groups = self.get_config('sessions')['groups']
        return user_groups.get(pi.email, 'No-group')

    # ------------------------- REGISTRATION ---------------------------
    # People request an account in a public page (content 'user_registration',
    # no login). Each request is an entry of type 'registration' in the
    # project with status 'special:registration'. Managers approve (the user
    # is created) or deny it (content 'registration_requests').
    # Registration is only enabled when the form 'config:registration' exists.
    REGISTRATION_STATUS = 'special:registration'
    REGISTRATION_ENTRY = 'registration'
    # Keys of the request data that the config params can not use
    # ('share_table' would show the entry to other users, see api.py;
    # 'requested' keeps the values a manager corrected at approval)
    REGISTRATION_KEYS = {'name', 'email', 'status', 'user_id', 'share_table',
                         'requested', 'company_url'}
    # Honeypot: hidden field of the public page that only bots fill in
    REGISTRATION_HONEYPOT = 'company_url'
    REGISTRATION_MAX_LEN = 2000  # Max length of any text in a request
    REGISTRATION_NAME_LEN = 200  # Max length of the name (of the new user)
    # Keys of user.extra that 'user_extra' of the config can not set: the
    # ones only managers change, except the invoice data of a PI
    REGISTRATION_EXTRA_BLOCKED = USER_MANAGER_EXTRA - {'invoice', 'university'}

    def registration_enabled(self):
        """ True if the public registration page is enabled. """
        return self.get_form_by(name='config:registration') is not None

    def get_registration_project(self):
        return self.get_project_by(status=self.REGISTRATION_STATUS)

    def __registration_entries(self, project):
        return [e for e in project.entries if e.type == self.REGISTRATION_ENTRY]

    def __check_registration_manager(self):
        """ Only managers (or scripts without a logged user) can list,
        approve or deny registration requests. """
        if self._user is not None and not getattr(self._user, 'is_manager', False):
            raise Exception("Only 'managers' can handle registration requests.")

    def get_registration_requests(self):
        """ Return the registration requests, newest first. """
        self.__check_registration_manager()
        project = self.get_registration_project()
        if project is None:
            return []
        return sorted(self.__registration_entries(project),
                      key=lambda e: e.date, reverse=True)

    def count_pending_registrations(self):
        """ Number of pending registration requests (managers only). """
        return sum(e.extra.get('data', {}).get('status') == 'pending'
                   for e in self.get_registration_requests())

    def __has_pending(self, project, lower):
        """ True if there is a pending request with this email (lower case). """
        return any(e.extra.get('data', {}).get('status') == 'pending'
                   and e.extra['data'].get('email', '').lower() == lower
                   for e in self.__registration_entries(project))

    def create_registration_request(self, **attrs):
        """ Store a request from the public registration page (no login).
        Only 'name', 'email' and the params of 'config:registration'
        are kept.

        Returns the new entry, or None when the email has an account or a
        pending request already: the public answer is the same in all
        cases, so it does not tell which emails are registered. At most
        one pending request per email (lower case), also for parallel
        requests (see below). """
        if not self.registration_enabled():
            raise RegistrationError("Registration is not enabled.")

        project = self.get_registration_project()
        if project is None:
            raise Exception("There is no Registration project "
                            f"(status '{self.REGISTRATION_STATUS}').")

        data = self.__registration_data(attrs)
        # A filled honeypot: the same answer as for a known email, nothing
        # is stored and nobody is notified
        if str(attrs.get(self.REGISTRATION_HONEYPOT) or '').strip():
            return None
        email = data['email']
        name = data['name']
        data['status'] = 'pending'

        # Checked after the form, so all answers look the same. The check
        # and the insert run in one SQLite write transaction: BEGIN IMMEDIATE
        # takes the write lock, so a parallel request with the same email
        # waits here until this one is committed (pysqlite itself only
        # begins a transaction before the INSERT).
        lower = email.lower()
        self.commit()  # end the session's transaction, if one is open
        self._db_session.execute(sqlalchemy.text('BEGIN IMMEDIATE'))
        has_user = (self._db_session.query(self.User.id).filter(
            sqlalchemy.func.lower(self.User.email) == lower).first() is not None)
        if has_user or self.__has_pending(project, lower):
            self.commit()  # release the write lock
            return None

        # Nobody is logged in, the owner of the project creates the entry
        now = self.now()
        return self.__create_item(self.Entry,
                                  project_id=project.id,
                                  type=self.REGISTRATION_ENTRY,
                                  title=name,
                                  description='',
                                  date=now,
                                  creation_date=now,
                                  creation_user_id=project.user_id,
                                  last_update_date=now,
                                  last_update_user_id=project.user_id,
                                  extra={'data': data})

    def __registration_data(self, attrs):
        """ Checked request data from the form values: 'name', 'email' and
        the params of 'config:registration' (from the public page, or as a
        manager corrected them at approval). """
        def _text(v):
            return str('' if v is None else v).strip()[:self.REGISTRATION_MAX_LEN]

        # One line, single spaces: it becomes the name of the user
        name = ' '.join(_text(attrs.get('name')).split())[:self.REGISTRATION_NAME_LEN]
        email = _text(attrs.get('email'))
        if not name:
            raise RegistrationError("Please provide your name.")
        if not EMAIL_RE.match(email):
            raise RegistrationError("Please provide a valid email address.")

        data = {'name': name, 'email': email}
        for p in self.get_config('registration').get('params', []):
            pid = p.get('id')
            # 'label' params are only texts (e.g. section titles)
            if not pid or pid in self.REGISTRATION_KEYS or p.get('type') == 'label':
                continue
            # 'show_if': only shown and stored when that (earlier) field is set
            if p.get('show_if') and not data.get(p['show_if']):
                continue
            value = attrs.get(pid)
            if p.get('type') == 'bool':
                value = bool(value)
            elif isinstance(value, list):
                # Only an enum with multiple choices takes a list
                if 'multiple' not in p.get('enum', {}):
                    raise RegistrationError(
                        f"Please choose a valid '{p.get('label', pid)}'.")
                value = [_text(v) for v in value][:100]
            else:
                value = _text(value)
            # 'required_if' / 'required_unless': required when that
            # (earlier) field is set / not set
            required = (p.get('required') or data.get(p.get('required_if'))
                        or ('required_unless' in p
                            and not data.get(p['required_unless'])))
            if required and not value:
                raise RegistrationError(f"Please fill in '{p.get('label', pid)}'.")
            # Only the configured choices (a value, or a dict with 'value')
            if value and 'enum' in p:
                allowed = {str(c['value'] if isinstance(c, dict) else c)
                           for c in p['enum'].get('choices', [])}
                if not set(value if isinstance(value, list) else [value]) <= allowed:
                    raise RegistrationError(
                        f"Please choose a valid '{p.get('label', pid)}'.")
            data[pid] = value
        return data

    def __pending_registration(self, entry_id):
        """ Return the entry of a pending request and a copy of its data. """
        project = self.get_registration_project()
        entry = self.get_entry_by(id=int(entry_id))
        if (entry is None or project is None or entry.project_id != project.id
                or entry.type != self.REGISTRATION_ENTRY):
            raise Exception(f"Invalid registration request id: {entry_id}")

        data = dict(entry.extra.get('data', {}))
        if data.get('status') != 'pending':
            raise Exception(f"This request is already {data.get('status')}.")
        return entry, data

    def __update_registration(self, entry, data):
        return self.__update_item(self.Entry, id=entry.id,
                                  extra={'data': data},
                                  last_update_date=self.now(),
                                  last_update_user_id=getattr(self._user, 'id', None)
                                                      or entry.last_update_user_id)

    def __registration_extra(self, spec, data):
        """ Value for user.extra from the request data, as 'user_extra' of
        config:registration says: a field id, a list of field ids (the first
        one with a value is used) or a dict of these. Empty values are left
        out, e.g. {"invoice": {"city": "invoice_city"}}. """
        if isinstance(spec, dict):
            result = {}
            for key, value_spec in spec.items():
                value = self.__registration_extra(value_spec, data)
                if value not in (None, '', [], {}):
                    result[key] = value
            return result

        for field in [spec] if isinstance(spec, str) else spec:
            if data.get(field) not in (None, '', []):
                return data[field]
        return None

    def get_registration_request(self, entry_id):
        """ Data of a pending registration request (managers only). """
        self.__check_registration_manager()
        return self.__pending_registration(entry_id)[1]

    def get_registration_approval(self, entry_id, changes=None):
        """ Data of a pending registration request and the user.extra of its
        new user: 'user_extra' of config:registration copies request fields
        into user.extra (e.g. invoice data). The user is created by
        api.approve_registration_request, as register_user does.

        'changes' are all form values as the manager corrected them in the
        approve dialog; they are checked as on the public page. The values
        the person sent for the changed fields are kept in 'requested'. """
        self.__check_registration_manager()
        entry, data = self.__pending_registration(entry_id)
        if changes is not None:
            new = self.__registration_data(changes)
            requested = {k: data.get(k) for k, v in new.items()
                         if v != data.get(k)}
            if requested:
                data.update(new, requested=requested)
        user_extra = self.get_config('registration').get('user_extra', {})
        extra = self.__registration_extra(
            {k: v for k, v in user_extra.items()
             if k not in self.REGISTRATION_EXTRA_BLOCKED}, data)
        return data, extra

    def approve_registration_request(self, **attrs):
        """ Mark a pending registration request as approved
        (args: id of the entry, user_id of its new user and, optional, the
        data from get_registration_approval with the manager's changes). """
        self.__check_registration_manager()

        def _approve(data):
            data = dict(attrs.get('data') or data)
            data.update({'status': 'approved', 'user_id': int(attrs['user_id'])})
            return data

        return self.__decide_registration(attrs['id'], _approve)

    def deny_registration_request(self, **attrs):
        """ Deny a pending registration request (args: id of the entry). """
        self.__check_registration_manager()
        return self.__decide_registration(
            attrs['id'], lambda data: dict(data, status='denied'))

    def __decide_registration(self, entry_id, decide):
        """ Check that the request is still pending and store the data that
        'decide' returns, in one SQLite write transaction (BEGIN IMMEDIATE,
        as in create_registration_request): of a parallel approve and deny,
        only the first one changes the request. """
        self.commit()  # end the session's transaction, if one is open
        self._db_session.execute(sqlalchemy.text('BEGIN IMMEDIATE'))
        try:
            entry, data = self.__pending_registration(entry_id)
            data = decide(data)
        except Exception:
            self.commit()  # release the write lock
            raise
        return self.__update_registration(entry, data)

    # ---------------------------- FORMS ---------------------------------
    def create_form(self, **attrs):
        return self.__create_item(self.Form, **attrs)

    def update_form(self, **attrs):
        cache = attrs.pop('cache', True)
        form = self.__update_item(self.Form, **attrs)
        # Check if we need to update Redis cache
        if cache and self.r is not None and form.name.startswith('config:'):
            configName = form.name.replace('config:', '')
            self.set_rconfig(configName, form.definition)

        return form

    def delete_form(self, **attrs):
        form = self.__item_by(self.Form, id=attrs['id'])
        self.delete(form)
        return form

    def get_forms(self, condition=None, orderBy=None, asJson=False):
        return self.__items_from_query(self.Form,
                                       condition=condition,
                                       orderBy=orderBy,
                                       asJson=asJson)

    def get_form_by(self, **kwargs):
        """ This should return a single Form or None. """
        return self.__item_by(self.Form, **kwargs)

    def get_form_by_name(self, formName):
        """ Shortcut method to load a form from db given its name.
        If the form does not exist, an Exception is thrown.
        """
        form = self.get_form_by(name=formName)
        if form is None:
            print(">>>>> ERROR: Missing Form '%s' from the database!!!" % formName)
        return form

    # ---------------------------- RESOURCES ---------------------------------
    def create_resource(self, **attrs):
        return self.__create_item(self.Resource, **attrs)

    def update_resource(self, **attrs):
        return self.__update_item(self.Resource, **attrs)

    def get_resources(self, condition=None, orderBy=None, asJson=False):
        return self.__items_from_query(self.Resource,
                                       condition=condition,
                                       orderBy=orderBy,
                                       asJson=asJson)

    def get_resource_by(self, **kwargs):
        """ This should return a single Resource or None. """
        return self.__item_by(self.Resource, **kwargs)

    def delete_resource(self, **attrs):
        resource = self.__item_by(self.Resource, id=attrs['id'])

        for b in self.get_bookings():
            if b.resource_id == resource.id:
                raise Exception("Can not delete resource, there are existing "
                                "bookings.")
        self.delete(resource)
        return resource

    def get_resource_image_path(self, resource, filename=None):
        fn = filename or resource.image
        return os.path.join(self._resourceFiles,
                            'resource-image-%06d-%s' % (resource.id, fn))

    # ---------------------------- APPLICATIONS --------------------------------
    def create_template(self, **attrs):
        return self.__create_item(self.Template, **attrs)

    def get_templates(self, condition=None, orderBy=None, asJson=False):
        return self.__items_from_query(self.Template,
                                       condition=condition,
                                       orderBy=orderBy,
                                       asJson=asJson)

    def get_template_by(self, **kwargs):
        """ Return a single Template or None. """
        return self.__item_by(self.Template, **kwargs)

    def update_template(self, **attrs):
        return self.__update_item(self.Template, **attrs)

    def delete_template(self, **attrs):
        template = self.__item_by(self.Template, id=attrs['id'])
        self.delete(template)
        return template

    def create_application(self, **attrs):
        def __create(attrs):
            pi_to_add = attrs.pop('pi_to_add', [])
            pi_to_remove = attrs.pop('pi_to_remove', [])
            application = self.Application(**attrs)
            self.__update_application_pi(application, pi_to_add, pi_to_remove)
            return application

        attrs['special_create'] = __create
        attrs['created'] = self.now()
        attrs['invoice_reference'] = ''  #FIXME
        if 'creator' not in attrs:
            attrs['creator_id'] = self._user.id
        return self.__create_item(self.Application, **attrs)

    def get_applications(self, condition=None, orderBy=None, asJson=False):
        return self.__items_from_query(self.Application,
                                       condition=condition,
                                       orderBy=orderBy,
                                       asJson=asJson)

    def get_visible_applications(self):
        return [a for a in self.get_applications()
                if a.allows_access(self._user)]

    def get_application_by(self, **kwargs):
        """ Return a single Application or None. """
        return self.__item_by(self.Application, **kwargs)

    def delete_application(self, **attrs):
        application = self.__item_by(self.Application, id=attrs['id'])
        self.delete(application)
        return application

    def __update_application_pi(self, application, pi_to_add, pi_to_remove):
        errorMsg = ""
        pi_list = application.pi_list

        def _get_pi(pid):
            pi = self.get_user_by(id=int(pid))

            if pi is None:
                errorMsg += "\nInvalid user id: %s" % pid
            elif not pi.is_pi:
                errorMsg += "\nUser %s is not " % pid
            else:
                return pi
            return None

        to_add = []
        for pid in pi_to_add:
            pi = _get_pi(pid)

            if pi is None:
                continue

            if pi in pi_list:
                errorMsg += "\nPI %s is already in the Application" % pi.name
                continue

            to_add.append(pi)

        to_remove = []
        for pid in pi_to_remove:
            pi = _get_pi(pid)

            if pi is None:
                continue

            if pi not in pi_list:
                errorMsg += "\nPI %s is not in the Application" % pi.name
                continue

            to_remove.append(pi)

        if errorMsg:
            raise Exception(errorMsg)

        for pi in to_remove:
            application.users.remove(pi)

        for pi in to_add:
            application.users.append(pi)

    def __preprocess_application(self, application, attrs):
        pi_to_add = attrs.pop('pi_to_add', [])
        pi_to_remove = attrs.pop('pi_to_remove', [])
        self.__update_application_pi(application, pi_to_add, pi_to_remove)

    def update_application(self, **attrs):
        """ Update a given Application with new attributes.

        Keyword arguments:
            pi_to_add: ids of PI users to add to the Application.
            pi_to_remove: ids of PI users to remove from the Application
        """
        attrs['special_update'] = self.__preprocess_application
        return self.__update_item(self.Application, **attrs)

    # ---------------------------- BOOKINGS -----------------------------------
    def create_booking(self,
                       check_min_booking=True,
                       check_max_booking=True,
                       **attrs):
        # We might create many bookings if repeat != 'no'
        repeat_value = attrs.get('repeat_value', 'no')
        modify_all = attrs.pop('modify_all', None)
        # We should accept empty title for booking
        attrs['title'] = attrs.get('title', None) or ''
        bookings = []

        def _add_booking(attrs):
            b = self.create_basic_booking(attrs)
            self.validate_booking(b, check_min_booking=check_min_booking, 
                                  check_max_booking=check_max_booking)
            bookings.append(b)

        if repeat_value == 'no':
            _add_booking(attrs)
        else:
            repeat_stop = attrs.pop('repeat_stop')
            repeater = RepeatRanges(repeat_value, attrs)
            uid = str(uuid.uuid4())

            while attrs['end'] < repeat_stop:
                attrs['repeat_id'] = uid
                _add_booking(attrs)
                repeater.move()  # will move next start,end in attrs

        # Insert all created bookings
        for b in bookings:
            self._db_session.add(b)
        self.commit()

        # Log operations after create
        self.log('operation', 'create_Booking',
                 check_min_booking=check_min_booking,
                 check_max_booking=check_max_booking,
                 modify_all=modify_all,
                 repeat_stop=repeat_value,
                 attrs=self.json_from_dict(attrs))

        return bookings

    def update_booking(self, **attrs):
        """ Update one or many bookings (in case of repeating events)

        Keyword Args:
            id: the of the booking to be updated
            modify_all: Boolean flag in case the booking is a repeating event.
                If True, all bookings from this one, will be also updated.
        """
        repeat = attrs.get('repeat_value', 'no')
        repeater = RepeatRanges(repeat, attrs) if repeat != 'no' else None

        def update(b):
            self.__check_cancellation(b, attrs)
            for attr, value in attrs.items():
                if attr != 'id':
                    setattr(b, attr, value)
            # Never store extra as null (it might come as null from clients
            # or from old bookings), code using booking.extra expects a dict
            if b.extra is None:
                b.extra = {}
            if repeater:
                repeater.move()  # move start, end for repeating bookings

            self.validate_booking(b)

        result = self._modify_bookings(attrs, update)

        self.log('operation', 'update_Booking',
                 attrs=self.json_from_dict(attrs))

        return result

    def get_booking_by(self, **kwargs):
        """ Return a single Application or None. """
        return self.__item_by(self.Booking, **kwargs)

    def get_bookings(self, condition=None, orderBy=None, asJson=False):
        return self.__items_from_query(self.Booking,
                                       condition=condition,
                                       orderBy=orderBy,
                                       asJson=asJson)

    def _get_range(self, funcName, start, end, resource=None):
        """ Utility function to get a range of either bookings or sessions.

        Args:
            funcName: Function name to get items (get_bookings or get_sessions)
            start: Starting date.
            end: Ending date.
            resource: Only useful for bookings.
        """
        # JMRT: We need to convert the start and end to UTC before getting the range
        newStart = self.date(start.date()).astimezone(dt.timezone.utc)
        newEnd = self.date(end.date()).astimezone(dt.timezone.utc) + dt.timedelta(days=1)
        # Compare with the columns and bound datetimes: the database stores
        # 'YYYY-MM-DD HH:MM:SS.ffffff' and text comparisons with ISO strings
        # ('YYYY-MM-DDTHH:MM:SSZ') are wrong within the same day
        Model = self.Booking if funcName == 'get_bookings' else self.Session
        cond = sqlalchemy.or_(
            sqlalchemy.and_(Model.start >= newStart, Model.start <= newEnd),
            sqlalchemy.and_(Model.end >= newStart, Model.end <= newEnd),
            sqlalchemy.and_(Model.start <= newStart, Model.end >= newEnd))

        if resource is not None:
            cond = sqlalchemy.and_(cond, Model.resource_id == resource.id)

        def in_range(b):
            s, e = b.start, b.end
            return ((s >= newStart and s <= newEnd) or
                    (e >= newStart and e <= newEnd) or
                    (s <= newStart and e >= newEnd))

        func = getattr(self, funcName)
        items = [b for b in func(condition=cond, orderBy='start') if in_range(b)]

        return items

    def get_bookings_range(self, start, end, resource=None):
        """ Shortcut function to retrieve a range of bookings. """
        return self._get_range('get_bookings', start, end, resource=resource)

    def get_user_bookings(self, uid):
        """ Return bookings related to this user.
        User might be creator, owner or operator of the booking.
        """
        condStr = f"owner_id={uid} OR operator_id={uid} OR creator_id={uid}"
        return self.get_bookings(condition=condStr)

    def get_next_bookings(self, user):
        """ Retrieve upcoming (from now) bookings for this user. """
        cond = self.Booking.start >= self.now()
        if user:
            cond = sqlalchemy.and_(cond, self.Booking.owner_id == user.id)

        return self.get_bookings(condition=cond, orderBy='start')

    def delete_booking(self, **attrs):
        """ Delete one or many bookings (in case of repeating events).

        Keyword Args:
            id: the of the booking to be deleted
            modify_all: Boolean flag in case the booking is a repeating event.
                If True, all bookings from this one, will be also deleted.
        """
        def delete(b):
            self.__check_cancellation(b)
            if b.session:
                raise Exception("Can not delete Booking, there are existing "
                                "sessions.")
            self.delete(b, commit=False)

        result = self._modify_bookings(attrs, delete)

        self.log('operation', 'delete_Booking',
                 attrs=self.json_from_dict(attrs))

        return result

    def get_application_bookings(self, applications,
                                resource_ids=None, resource_tags=None):
        pass

    def count_booking_resources(self, applications,
                                resource_ids=None, resource_tags=None):
        """ Count how many days has been used by applications from the
        current bookings. The count can be done by resources or by tags.
        """
        application_ids = set(a for a in applications)
        count_dict = defaultdict(lambda: defaultdict(lambda: 0))

        for b in self.get_bookings():
            if b.application is None:
                continue

            baid = b.application.id
            if baid in application_ids:
                rid = b.resource.id
                if resource_tags is not None:
                    for tag in resource_tags:
                        if tag in b.resource.tags:
                            count_dict[baid][tag] += b.days
                elif not resource_ids or rid in resource_ids:
                    count_dict[baid][rid] += b.days

        return count_dict

    # ---------------------------- SESSIONS -----------------------------------
    def __get_section(self, sectionName):
        form = self.get_form_by(name='sessions_config')
        if form:
            formDef = form.definition
            for s in formDef['sections']:
                if s['label'] == sectionName:
                    return formDef, s
        return None

    def __iter_config_params(self, configName):
        section = self.__get_section(configName)
        if section:
            for p in section[1]['params']:
                yield p

    def __get_session_dict(self, section):
        return {p['label']: p['value']
                for p in self.__iter_config_params(section)}

    def get_session_counter(self, group_code):
        return int(self.__get_session_dict('counters').get(group_code, 1))

    def update_session_counter(self, group_code, new_counter):
        # Update counter for this session group
        formDef, section = self.__get_section('counters')

        found = False
        for p in section['params']:
            if p['label'] == group_code:
                p['value'] = new_counter
                found = True
        if not found:
            section['params'].append({'label': group_code,
                                      'value': new_counter})

        form = self.get_form_by_name('sessions_config')
        self.update_form(id=form.id, definition=formDef, cache=False)

    def get_session_cameras(self, resourceId):
        cameras = []
        for p in self.__iter_config_params('cameras'):
            if int(p['id']) == resourceId:
                cameras = p['enum']['choices']

        return cameras

    def get_session_folders(self):
        return self.__get_session_dict('folders')

    def get_session_data_deletion(self, group_code):
        return int(self.__get_session_dict('data_deletion').get(group_code, 0))

    def get_session_data_path(self, session):
        return os.path.join(self._sessionsPath, session.data_path)

    def get_new_session_info(self, booking_id):
        # FIXME: This is specific to SLL and needs cleanup/refactoring
        """ Return the name for the new session, base on the booking and
        the previous sessions counter (stored in Form 'counters').
        """
        b = self.get_bookings(condition="id=%s" % booking_id)[0]
        a = b.application
        code = 'fac' if a is None else a.code.lower()
        sep = '' if len(code) == 3 else '_'
        c = self.get_session_counter(code)

        return {
            'code': code,
            'counter': c,
            'name': '%s%s%05d' % (code, sep, c)
        }

    def get_sessions(self, condition=None, orderBy=None, asJson=False):
        """ Returns a list.
        condition example: text("id<:value and name=:name")
        """
        return self.__items_from_query(self.Session,
                                       condition=condition,
                                       orderBy=orderBy,
                                       asJson=asJson)

    def get_sessions_range(self, start, end):
        """ Shortcut function to retrieve a range of bookings. """
        return self._get_range('get_sessions', start, end)

    def get_session_by(self, **kwargs):
        """ This should return a single Session or None. """
        return self.__item_by(self.Session, **kwargs)

    @staticmethod
    def same_lab(u1, u2):
        """ True if both users are the same or have the same PI
        (users without a PI are only in their own lab). """
        if u1 is None or u2 is None:
            return False
        pi = u1.get_pi()
        return u1 == u2 or (pi is not None and pi == u2.get_pi())

    def check_create_session(self, attrs):
        """ Check that the logged user can create a session from the
        booking in attrs['booking_id'] and set its owner, project and
        sample in attrs['extra'] ('owner_id', 'project_id', 'sample_id').

        - Non-managers: members of the booking owner's lab or editors of the
          booking's project. The owner is the logged user.
        - Managers: any booking; the owner is extra['owner_id'] (any active
          user, from any lab) or the booking owner.
        - The project (optional here) must be of the owner's lab or editable
          by the owner, and the sample (optional) an entry of type 'sample'
          of that project.

        Returns the owner (User). Raises an Exception if not allowed.
        """
        user = self._user
        b = self.get_booking_by(id=int(attrs.get('booking_id') or 0))
        if b is None:
            raise Exception(f"Invalid booking id: {attrs.get('booking_id')}")

        extra = attrs.get('extra') or {}
        attrs['extra'] = extra

        def _int(key):
            try:
                return int(extra.get(key) or 0)
            except (TypeError, ValueError):
                raise Exception(f"Invalid {key}: {extra.get(key)}")

        if user.is_manager:
            oid = _int('owner_id')
            owner = self.get_user_by(id=oid) if oid else b.owner
            if owner is None or (oid and not owner.is_active):
                raise Exception(f"Invalid session owner (id={oid}).")
        else:
            if not (user.same_pi(b.owner) or
                    (b.project and user.can_edit_project(b.project))):
                raise Exception("You can not create Sessions for this Booking. "
                                "Only members of the same lab can do it.")
            owner = user

        pid, sid = _int('project_id'), _int('sample_id')
        project = self.get_project_by(id=pid) if pid else None
        if pid and project is None:
            raise Exception(f"Invalid project id: {pid}")

        # Projects of the owner's lab, or shared with the owner as an
        # editor (not User.can_edit_project, that allows any project to
        # managers: the owner's role does not matter here)
        def _owner_project(p):
            return (self.same_lab(owner, p.user) or
                    (p.user_can_edit and str(owner.id) in
                     [str(i) for i in p.collaborators_ids]))

        if project and not _owner_project(project):
            raise Exception(f"Project '{project.title}' is not a project of "
                            f"the lab of the session owner ({owner.name}).")

        if sid:
            sample = self.get_entry_by(id=sid)
            if sample is None or sample.type != 'sample':
                raise Exception(f"Invalid sample id: {sid}")
            if project is None or sample.project_id != project.id:
                raise Exception("The sample does not belong to the "
                                "selected project.")

        extra['owner_id'] = owner.id
        extra['project_id'] = pid
        extra['sample_id'] = sid
        return owner

    def create_session(self, **attrs):
        """ Add a new session row. """

        create_data = attrs.pop('create_data', False)
        check_raw = attrs.pop('check_raw', True)
        tasks = attrs.pop('tasks', [])

        b = self.get_booking_by(id=int(attrs['booking_id']))
        attrs['resource_id'] = b.resource.id
        attrs['operator_id'] = b.owner.id if b.operator is None else b.operator.id

        if 'start' not in attrs:
            attrs['start'] = b.start

        if 'status' not in attrs:
            attrs['status'] = 'active'

        # If the session name is not provided,
        # it will be picked from the booking/group/application
        if 'name' not in attrs:
            session_info = self.get_new_session_info(b.id)
            attrs['name'] = session_info['name']
        else:
            session_info = None

        s = self.get_session_by(name=attrs['name'])
        if s is not None:
            raise Exception("Session name already exist, "
                            "choose a different one.")


        extra = attrs.get('extra', {})
        if check_raw:
            raw_folder = extra['raw'].get('path', '')
            if raw_folder and not os.path.exists(raw_folder):
                raise Exception(f"Missing Raw data folder '{raw_folder}'")

        # Make it consistent between extra['otf']['path'] and data_path
        otf = extra.get('otf', {})
        otf_folder = otf.get('path', '')
        if otf_folder:
            data_path = otf_folder
            extra['otf'] = {'path': otf_folder}

        session = self.__create_item(self.Session, **attrs)

        # Update counter for this session group
        if session_info:
            self.update_session_counter(session_info['code'],
                                        session_info['counter'] + 1)

        for worker, args in tasks:
            args['session_id'] = session.id
            # Update some values for the task
            task = {
                'name': 'session',
                'args': args
            }
            self.get_worker_stream(worker).create_task(task)

        return session

    def update_session(self, **attrs):
        """ Update session attrs. """
        otf_path = attrs.get('extra', {}).get('otf', {}).get('path', None)
        if otf_path:
            attrs['data_path'] = otf_path
        session = self.__update_item(self.Session, **attrs)

        # Update the session counter if it was modified
        name = session.name

        if session.is_code_counted:
            if '_' in name:
                code, counterStr = name.split('_')
            else:
                code = name[:3]
                counterStr = name[3:]

            c = self.get_session_counter(code)
            counter = int(counterStr)
            if c < counter:
                self.update_session_counter(code, counter + 1)

        return session

    def delete_session(self, **attrs):
        """ Remove a session row. """
        sid = int(attrs['id'])
        if session := self.get_session_by(id=sid):
            data_path = self._session_data_path(session)
            self.delete(session)
        else:
            raise Exception("Invalid session id: " + sid)

        if os.path.exists(data_path) and os.path.isfile(data_path):
            os.remove(data_path)

        self.log("operation", "delete_Session",
                 attrs=self.json_from_dict(attrs))

        return session

    def get_processing_project(self, **kwargs):
        """ Create a Processing Project instance from a path.
        If entry_id is provided, we retrieve the path from there.
        """
        print(">>> get_processing_project: ", json.dumps(kwargs, indent=4), flush=True)
        args = {}
        if 'path' in kwargs:
            processing_path = kwargs['path']
            args['path'] = processing_path
        elif 'entry_id' in kwargs:
            entry_id = int(kwargs['entry_id'])
            if not (entry := self.get_entry_by(id=entry_id)):
                raise Exception(f"Invalid entry id: {entry_id}")
            processing_path = entry.extra['data']['processing_path']
            args = {'entry_id': entry_id}
        elif 'session_id' in kwargs:
            session_id = int(kwargs['session_id'])
            if not (session := self.get_session_by(id=session_id)):
                raise Exception(f"Invalid session id: {session_id}")
            self.check_session_access(session)
            processing_path = session.data_path
            args = {'session_id': session_id}
        else:
            raise Exception("Expecting either 'session_id', 'entry_id' or 'path'"
                            "to load a project.")

        processing_path = resolve_processing_path(processing_path)

        # This is just for debugging when the path are mounted with a different root
        # e.g. /jude/facility/ -> /Volumes/cryo_facility/
        if path_map := os.environ.get('EMHUB_PATH_MAP', None):
            a, b = path_map.split(':')
            processing_path = processing_path.replace(a, b)

        pp = get_processing_project(processing_path)
        result = {'project': pp, 'args': args}

        if 'run_id' in kwargs:
            run_id = kwargs['run_id']
            result['run'] = pp.get_run(run_id)
            args['run_id'] = run_id
            
        return result

    def clear_session_data(self, **attrs):
        session = self.get_session_by(id=attrs['id'])
        data_path = self._session_data_path(session)
        if os.path.exists(data_path):
            os.remove(data_path)
        return session

    def update_session_extra(self, **attrs):
        session = self.get_session_by(id=attrs['id'])
        extra = dict(session.extra)
        extra.update(attrs['extra'])
        attrs['extra'] = extra

        # We usually update the extra from workers notification and
        # it is preferable to avoid logging the operation, that can be too much
        attrs['log_operation'] = False

        return self.update_session(**attrs)

    def get_invoice_periods(self, condition=None, orderBy=None, asJson=False):
        """ Returns a list.
        condition example: text("id<:value and name=:name")
        """
        return self.__items_from_query(self.InvoicePeriod,
                                       condition=condition,
                                       orderBy=orderBy,
                                       asJson=asJson)

    def create_invoice_period(self, **attrs):
        """ Add a new session row. """
        return self.__create_item(self.InvoicePeriod, **attrs)

    def update_invoice_period(self, **attrs):
        """ Update session attrs. """
        return self.__update_item(self.InvoicePeriod, **attrs)

    def delete_invoice_period(self, **attrs):
        """ Remove a session row. """
        return self.__delete_item(self.InvoicePeriod, **attrs)

    def get_invoice_period_by(self, **kwargs):
        """ This should return a single user or None. """
        return self.__item_by(self.InvoicePeriod, **kwargs)

    # ---------------------------- TRANSACTIONS -------------------------------
    def get_transactions(self, condition=None, orderBy=None, asJson=False):
        """ Returns a list.
        condition example: text("id<:value and name=:name")
        """
        return self.__items_from_query(self.Transaction,
                                       condition=condition,
                                       orderBy=orderBy,
                                       asJson=asJson)

    def create_transaction(self, **attrs):
        """ Add a new session row. """
        return self.__create_item(self.Transaction, **attrs)

    def update_transaction(self, **attrs):
        """ Update session attrs. """
        return self.__update_item(self.Transaction, **attrs)

    def delete_transaction(self, **attrs):
        """ Remove a session row. """
        return self.__delete_item(self.Transaction, **attrs)

    def get_transaction_by(self, **kwargs):
        """ This should return a single user or None. """
        return self.__item_by(self.Transaction, **kwargs)

    # ---------------------------- PROJECTS ---------------------------------
    def __check_project(self, **attrs):
        if 'title' in attrs:
            if not attrs['title'].strip():
                raise Exception("Project title can not be empty")

        if 'user_id' in attrs:
            if not attrs['user_id']:
                raise Exception("Provide a valid User ID for the Project.")

        if status := attrs.get('status', None):
            s = status.strip()
            if not (s.startswith('special:') or s in self.Project.STATUS):
                raise Exception("Provide a valid status: active/inactive")

    def create_project(self, **attrs):
        if validate := attrs.pop('validate', True):
            self.__check_project(**attrs)

        if 'user_id' not in attrs:
            attrs['user_id'] = self._user.id

        now = self.now()
        creation_user_id = attrs.pop('creation_user_id', None)
        if creation_user_id is None:
            creation_user_id = self._user.id
        else:
            creation_user_id = int(creation_user_id)
            if creation_user_id != self._user.id:
                if not self._user.is_manager:
                    creation_user_id = self._user.id
                elif self.get_user_by(id=creation_user_id) is None:
                    creation_user_id = self._user.id

        attrs.update({
            'date': now,
            'creation_date': now,
            'creation_user_id': creation_user_id,
            'last_update_date': now,
            'last_update_user_id': self._user.id,
        })
        return self.__create_item(self.Project, **attrs)

    def update_project(self, **attrs):
        self.__check_project(**attrs)

        attrs.update({
            'last_update_date': self.now(),
            'last_update_user_id': self._user.id,
        })
        return self.__update_item(self.Project, **attrs)

    def delete_project(self, **attrs):
        """ Remove a project. """
        project = self.get_project_by(id=attrs['id'])
        # Delete all entries of this project
        # (since I haven't configured cascade-delete in SqlAlchemy models)
        for e in project.entries:
            self.delete(e, commit=False)

        return self.__delete_item(self.Project, **attrs)

    def get_projects(self, condition=None, orderBy=None, asJson=False):
        return self.__items_from_query(self.Project,
                                       condition=condition,
                                       orderBy=orderBy,
                                       asJson=asJson)

    def get_project_by(self, **kwargs):
        """ This should return a single Resource or None. """
        return self.__item_by(self.Project, **kwargs)

    def get_session_project_ids(self, sessions):
        """ Return a dict {session_id: project_id} for the given sessions,
        with the same rule as Session.project, but using only ids (two
        light queries) instead of loading a Project/Booking per session:
        project_id from session's extra if that project exists, otherwise
        the project_id of the session's booking (or None).
        """
        project_ids = {pid for (pid,) in
                       self._db_session.query(self.Project.id)}
        booking_projects = dict(
            self._db_session.query(self.Booking.id, self.Booking.project_id))

        def _project_id(s):
            try:
                pid = int(s.project_id)  # stored as text in extra
            except (TypeError, ValueError):
                pid = None
            if pid in project_ids:
                return pid
            # Bookings store project_id=0 when there is no project
            return booking_projects.get(s.booking_id) or None

        return {s.id: _project_id(s) for s in sessions}

    def preload_bookings_sessions(self, bookings, sessions=None):
        """ Fill booking.session (and session.booking) for the given bookings
        with a single query, instead of one lazy-load query per booking
        (e.g. when using Booking.total_size or total_images in a loop).

        Args:
            bookings: list of Booking objects to fill.
            sessions: optional list with all sessions already loaded,
                if None, the sessions of these bookings will be queried.
        """
        bookings = list(bookings)
        if sessions is None:
            ids = [b.id for b in bookings]
            sessions = (self._db_session.query(self.Session)
                        .filter(self.Session.booking_id.in_(ids)).all()
                        if ids else [])

        by_booking = defaultdict(list)
        for s in sessions:
            if s.booking_id is not None:
                by_booking[s.booking_id].append(s)

        for b in bookings:
            b_sessions = by_booking.get(b.id, [])
            set_committed_value(b, 'session', b_sessions)
            for s in b_sessions:
                set_committed_value(s, 'booking', b)

        return bookings

    def preload_projects_items(self, projects, bookings=True, entries=True):
        """ Fill project.bookings and/or project.entries for the given projects
        with one query each, instead of one lazy-load query per project
        (e.g. when looping over all active projects in the dashboard).
        Items are in the same (id) order as the lazy-loaded collections.
        """
        projects = list(projects)
        ids = [p.id for p in projects]
        if not ids:
            return projects

        def _fill(ModelClass, attr):
            by_project = defaultdict(list)
            query = (self._db_session.query(ModelClass)
                     .filter(ModelClass.project_id.in_(ids))
                     .order_by(ModelClass.id))
            for item in query:
                by_project[item.project_id].append(item)
            for p in projects:
                items = by_project.get(p.id, [])
                set_committed_value(p, attr, items)
                for item in items:
                    set_committed_value(item, 'project', p)

        if bookings:
            _fill(self.Booking, 'bookings')
        if entries:
            _fill(self.Entry, 'entries')

        return projects

    # ---------------------------- ENTRIES ---------------------------------
    def set_rconfig(self, configName, configData):
        """ Update configuration entry in Redis. """
        self.r.set(f'config:{configName}', json.dumps(configData))

    def get_rconfig(self, configName):
        return json.loads(self.r.get(f'config:{configName}'))

    def get_config(self, configName, default={}, cache=True):
        """ Find a form named config:configName and return
        the associated JSON definition.

        Args:
            configName: name of the entry to load.
            default: default value if the entry does not exist.
            cache: If true, will use Redis cache
            """
        rcache = self.r is not None and cache

        if rcache and self.r.exists(f'config:{configName}'):
            return self.get_rconfig(configName)

        form = self.get_form_by_name(f'config:{configName}')
        if not form:
            return default

        configData = form.definition
        if rcache:  # update the cache if enabled
            self.set_rconfig(configName, configData)

        return configData

    def get_form_definition(self, formName, default={}):
        """ Find a form named entry_form:formName and return
        the associated JSON definition. """
        form = self.get_form_by_name(f'entry_form:{formName}')
        return form.definition if form else default

    def get_session_form(self, resource_name):
        """ Find if there is a form associated to this session instrument. """
        create_session = self.get_config('sessions').get('create_session', {})
        resource_config = create_session.get(resource_name, {})

        if isinstance(resource_config, dict):
            if formName := resource_config.get('extra_form', None):
                return self.get_form_by_name(f'entry_form:{formName}')

        return None

    def get_create_session_template(self, resource_name):
        """ Find if there is a template associated to this instrument
        for session creation. """
        create_session = self.get_config('sessions').get('create_session', {})
        resource_config = create_session.get(resource_name, {})

        return resource_config.get('template', None)

    def update_config(self, configName, definition, cache=False):
        form = self.get_form_by_name(f'config:{configName}')
        self.update_form(id=form.id, definition=definition, cache=cache)

    def get_entry_config(self, entry_type):
        default_config = {
            "group": 1,
            "iconClass": "fas fa-box fa-inverse",
            "imageClass": "img--picture",
            "label": ""
        }
        return self.get_config('projects')['entries'].get(entry_type, default_config)

    def get_projects_config_permissions(self):
        return {e['label']: e['value']
                for e in self.__get_project_config_section('permissions')}

    def user_can_create_projects(self, user):
        if user.is_manager:
            return True

        permissions = self.get_config("permissions")['projects']
        value = permissions['can_create']

        if (value == 'all'
            or (value == 'independent' and user.is_independent)):
            return True

        return False


    def __validate_entry(self, validate_func, attrs):
        entry = self.Entry(**attrs)
        if validate_func:
            validate_func(entry)
        return entry

    def create_entry(self, **attrs):
        validate_func = attrs.pop('validate_func', None)

        if 'title' not in attrs:
            attrs['title'] = ''

        def __create(attrs):
            return self.__validate_entry(validate_func, attrs)

        now = self.now()
        creation_user_id = attrs.pop('creation_user_id', None)
        if creation_user_id is None:
            creation_user_id = self._user.id
        else:
            creation_user_id = int(creation_user_id)
            if creation_user_id != self._user.id:
                if not self._user.is_manager:
                    creation_user_id = self._user.id
                elif self.get_user_by(id=creation_user_id) is None:
                    creation_user_id = self._user.id

        attrs.update({
            'date': attrs.get('date', now),
            'creation_date': now,
            'creation_user_id': creation_user_id,
            'last_update_date': now,
            'last_update_user_id': self._user.id,
            'special_create': __create
        })

        return self.__create_item(self.Entry, **attrs)

    def update_entry(self, **attrs):
        # In some special cases, update_entry is called after create_entry,
        # and we don't want to validate in this case

        attrs.update({
            'last_update_date': self.now(),
            'last_update_user_id': self._user.id,
        })
        validate_func = attrs.pop('validate_func', None)
        if validate_func:
            self.__validate_entry(validate_func, attrs)

        return self.__update_item(self.Entry, **attrs)

    def delete_entry(self, **attrs):
        """ Remove a session row. """
        return self.__delete_item(self.Entry, **attrs)

    def get_entries(self, condition=None, orderBy=None, asJson=False):
        return self.__items_from_query(self.Entry,
                                       condition=condition,
                                       orderBy=orderBy,
                                       asJson=asJson)

    # Entry types with a processing project folder in extra['data']
    PROCESSING_ENTRY_TYPES = ('tomo_processing', 'data_processing',
                              'benchmark_run', 'fibsem_session')

    def get_processing_roots(self):
        """ Processing folders (as stored) of all sessions and processing
        entries, the roots that users can browse. Only the needed columns
        are loaded (data_path and the extra of processing entries). """
        roots = [p for (p,) in self._db_session.query(self.Session.data_path)
                 if p]
        query = self._db_session.query(self.Entry.extra).filter(
            self.Entry.type.in_(self.PROCESSING_ENTRY_TYPES))
        for (extra,) in query:
            data = (extra or {}).get('data', None) or {}
            for key in ('processing_path', 'project_path'):
                if (p := data.get(key, None)) and isinstance(p, str):
                    roots.append(p)
        return roots

    def get_entry_by(self, **kwargs):
        """ This should return a single Resource or None. """
        return self.__item_by(self.Entry, **kwargs)

    def get_entry_path(self, entry, filename):
        return os.path.join(self._entryFiles,
                            'entry-file-%06d-%s' % (entry.id, filename))

    def get_entry_file(self, entry, file_key):
        """ Return the fn associated with a given entry. """
        fn = entry.extra['data'].get(file_key, None)

        if fn is None:
            raise Exception("Can not retrieve file for key '%s'" % file_key)

        return self.get_entry_path(entry, fn)

    def get_entry_files(self, entry):
        """ Return all values from the extra dict that are files. """
        data = entry.extra['data']

        def _is_file(k):
            if k.endswith('_file'):
                return True
            return False

        files = []

        def _add_from_dict(d):
            if not isinstance(d, dict):
                return

            for k, v in d.items():
                if isinstance(v, list):
                    for row in v:
                        _add_from_dict(row)
                elif _is_file(k):
                    files.append(self.get_entry_path(entry, v))

        _add_from_dict(data)
        return files

    def get_entry_lock(self, entry_type):
        """ Return the 'lock' rule from the config of the entry form, e.g.
        {"param": "status", "value": "Ready"}, or None if there is none.
        """
        form = self.get_form_by(name=f'entry_form:{entry_type}')
        config = form.definition.get('config', {}) if form else {}
        return config.get('lock', None)

    def is_entry_locked(self, entry, lock=None):
        """ An entry is locked when its form data matches the 'lock' rule
        of the form config. Locked entries can only be modified or deleted
        by managers.
        """
        lock = lock or self.get_entry_lock(entry.type)
        if not lock:
            return False
        data = (entry.extra or {}).get('data', None) or {}
        return data.get(lock['param'], None) == lock['value']

    def check_entry_lock(self, entry_id, action='modified'):
        """ Raise an exception if the entry is locked and the current
        user is not a manager. """
        entry = self.get_entry_by(id=entry_id)
        user = self._user
        if (entry is not None and user is not None and not user.is_manager
                and self.is_entry_locked(entry)):
            lock = self.get_entry_lock(entry.type)
            raise Exception(f"This entry is '{lock['value']}' and can not be "
                            f"{action} anymore, only managers can do it")

    def update_entry_extra(self, **attrs):
        """ Update only certain elements from the extra property. """
        entry = self.get_entry_by(id=attrs['id'])
        extra = dict(entry.extra)
        extra.update(attrs['extra'])
        attrs['extra'] = extra
        return self.update_entry(**attrs)

    # ---------------------------- PUCKS ---------------------------------
    def create_puck(self, **attrs):
        return self.__create_item(self.Puck, **attrs)

    def update_puck(self, **attrs):
        if 'gridboxes' in attrs.get('extra', {}):
            self.check_puck_gridboxes(attrs)
        return self.__update_item(self.Puck, **attrs)

    def delete_puck(self, **attrs):
        return self.__delete_item(self.Puck, **attrs)

    def get_pucks(self, condition=None, orderBy=None, asJson=False):
        return self.__items_from_query(self.Puck,
                                       condition=condition,
                                       orderBy=orderBy,
                                       asJson=asJson)

    def get_puck_by(self, **kwargs):
        return self.__item_by(self.Puck, **kwargs)

    def check_puck_update(self, attrs):
        """ Validate that the current user can apply the update 'attrs'
        to the puck. Managers can update anything, while labs can only
        update gridboxes occupancy ('occupancy' level) and also the
        label ('edit' level).
        """
        puck = self.get_puck_by(id=attrs['id'])
        if puck is None:
            raise Exception("Puck %s not found" % attrs['id'])

        if puck.can_manage(self._user):
            return

        allowed = set()
        if puck.can_edit_occupancy(self._user):
            allowed.add('extra')
        if puck.can_edit_label(self._user):
            allowed.add('label')

        denied = set(attrs) - allowed - {'id'}
        denied |= {'extra.%s' % k for k in attrs.get('extra', {})
                   if k != 'gridboxes'}
        if denied:
            raise Exception("Invalid access: not allowed to update "
                            "puck's %s" % ', '.join(sorted(denied)))

    GRIDBOX_MODIFIED_KEYS = ['modified_by', 'modified_by_id', 'modified_date']

    def check_puck_gridboxes(self, attrs):
        """ Validate the gridboxes in attrs['extra'] that changed with
        respect to the stored puck (a storage date is required) and record
        who modified them and when. Unchanged gridboxes keep their stored
        modification info.
        """
        puck = self.get_puck_by(id=attrs['id'])
        if puck is None:
            raise Exception("Puck %s not found" % attrs['id'])

        def _content(gb):
            return {k: v for k, v in (gb or {}).items()
                    if k not in self.GRIDBOX_MODIFIED_KEYS}

        old_gridboxes = {str(k): v for k, v in puck.gridboxes().items()}
        gridboxes = {}
        for pos, gb in attrs['extra']['gridboxes'].items():
            gb = dict(gb)
            old_gb = old_gridboxes.get(str(int(pos)))
            if old_gb is not None and _content(gb) == _content(old_gb):
                for k in self.GRIDBOX_MODIFIED_KEYS:
                    gb.pop(k, None)
                    if k in old_gb:
                        gb[k] = old_gb[k]
            else:
                for key, label in [('sample', 'Sample'),
                                   ('storage_date', 'Storage date')]:
                    if not str(gb.get(key) or '').strip():
                        raise Exception("%s is required for the gridbox "
                                        "at position %s" % (label, pos))
                gb.update({
                    'modified_by': None if self._user is None else self._user.name,
                    'modified_by_id': None if self._user is None else self._user.id,
                    'modified_date': datetime_to_isoformat(
                        self.now().astimezone(dt.timezone.utc))
                })
            gridboxes[pos] = gb

        attrs['extra'] = dict(attrs['extra'], gridboxes=gridboxes)

    # --------------- Internal implementation methods -------------------------
    def get_universities_dict(self):
        formDef = self.get_form_by_name('universities').definition
        return {p['value']: p['label'] for p in formDef['params']}

    def __create_item(self, ModelClass, **attrs):
        special_create = attrs.pop('special_create', None)
        jsonArgs = self.json_from_dict(attrs)

        new_item = special_create(attrs) if special_create else ModelClass(**attrs)

        self._db_session.add(new_item)
        self.commit()
        self.log('operation', 'create_%s' % ModelClass.__name__, attrs=jsonArgs)

        return new_item

    @staticmethod
    def parse_condition(condition):
        """ Parse a condition string from a request.

        Returns:
            A sqlalchemy TextClause with bound parameters, or None if
            the condition is None or empty.
        Raises:
            SqlFilterError if the condition is not valid.
        """
        if condition is None or (isinstance(condition, str) and not condition.strip()):
            return None
        if not isinstance(condition, str):
            raise SqlFilterError("Condition must be a string")

        parser = _ConditionParser(condition)
        sql = parser.parse()
        return sqlalchemy.text(sql).bindparams(**parser.params)

    @staticmethod
    def parse_order_by(orderBy):
        """ Parse an orderBy string from a request.

        Returns:
            A sqlalchemy TextClause, or None if orderBy is None or empty.
        Raises:
            SqlFilterError if orderBy is not valid.
        """
        if orderBy is None or (isinstance(orderBy, str) and not orderBy.strip()):
            return None
        if not isinstance(orderBy, str):
            raise SqlFilterError("orderBy must be a string")

        parts = []
        for part in orderBy.split(','):
            tokens = _tokenize(part)
            if not 1 <= len(tokens) <= 2:
                raise SqlFilterError(f"Invalid orderBy: {part.strip()!r}")
            col = _column(tokens[0])
            direction = 'ASC'
            if len(tokens) == 2:
                kind, value = tokens[1]
                if kind != 'word' or value.lower() not in ('asc', 'desc'):
                    raise SqlFilterError(f"Invalid order direction: {value!r}")
                direction = value.upper()
            parts.append('%s %s' % (col, direction))

        return sqlalchemy.text(', '.join(parts))

    def __items_from_query(self, ModelClass,
                           condition=None, orderBy=None, asJson=False):
        query = self._db_session.query(ModelClass)

        if condition is not None:
            # Conditions from API requests come already parsed as a
            # TextClause with bound parameters (see parse_condition)
            if isinstance(condition, str):
                condition = sqlalchemy.text(condition)
            query = query.filter(condition)

        if orderBy is not None:
            query = query.order_by(orderBy)

        result = query.all()
        return [s.json() for s in result] if asJson else result

    def __item_by(self, ModelClass, **kwargs):
        # Lookups only by id use the session identity map, so there is no
        # SQL query if the object is already loaded (e.g. Session.project
        # in loops over all sessions)
        if len(kwargs) == 1 and 'id' in kwargs:
            item_id = kwargs['id']
            if isinstance(item_id, str) and item_id.strip().isdigit():
                item_id = int(item_id)
            if isinstance(item_id, int) and not isinstance(item_id, bool):
                return self._db_session.get(ModelClass, item_id)

        query = self._db_session.query(ModelClass)
        return query.filter_by(**kwargs).one_or_none()

    def __update_item(self, ModelClass, **kwargs):
        special_update = kwargs.pop('special_update', None)

        # Allow to pass log_operation = False to avoid logging
        # This may be useful for workers notification that add too many
        # entries in the logs and are not necessary
        log_operation = kwargs.pop('log_operation', True)

        jsonArgs = self.json_from_dict(kwargs)

        item_id = kwargs.pop('id')
        extra_replace = kwargs.pop('extra_replace', False)

        item = self.__item_by(ModelClass, id=item_id)
        if item is None:
            raise Exception("Not found item %s with id %s"
                            % (ModelClass.__name__, kwargs['id']))

        if special_update:
            special_update(item, kwargs)

        for attr, value in kwargs.items():
            if attr == 'extra' and not extra_replace:
                extra = dict(item.extra)
                extra.update(value)
                value = extra

            setattr(item, attr, value)
        self.commit()

        if log_operation:
            self.log('operation', 'update_%s' % ModelClass.__name__, attrs=jsonArgs)

        return item

    def __delete_item(self, ModelClass, **kwargs):
        """ Remove an item from a Db model table. """
        item = self.__item_by(ModelClass, id=kwargs['id'])
        self.delete(item)

        self.log("operation", "delete_%s" % ModelClass.__name__,
                 attrs=self.json_from_dict(kwargs))

        return item

    def __matching_project(self, applications, auth_json):
        """ Return True if there is a project code in auth_json. """
        if not auth_json or 'applications' not in auth_json:
            return False

        json_codes = auth_json['applications']

        return any(p.code in json_codes for p in applications)

    # ------------------- PERMISSIONS helper functions -----------------------------
    def can_view_session(self, session, user=None):
        """ Return True if the user (the logged one by default) can see the
        session details and its data (OTF): managers, the members of the
        session or booking owner's lab and the editors of its project.
        Users with no access to the booking's application are excluded.
        """
        user = user or self._user
        if user is None:
            return False
        b = session.booking
        a = b.application if b else None
        if a is not None and not a.allows_access(user):
            return False
        project = session.project
        return bool(user.is_manager or user.same_pi(session.owner)
                    or (b is not None and user.same_pi(b.owner))
                    or (project is not None and user.can_edit_project(project)))

    def check_session_access(self, session):
        """ Raise an exception if the logged user can not see the session. """
        if not self.can_view_session(session):
            raise Exception("You do not have access to this session information.")

    def check_user_access(self, permissionKey, defaultRoles=None):
        """ Return True if the current logged user has any of the roles
        defined in the config for 'permissionKey'.
        If no roles are defined, 'defaultRoles' will be used (if provided).
        """
        if self._user.is_manager:
            return True
        perms = self.get_config('permissions').get('content', {})
        roles = perms.get(permissionKey) or defaultRoles or []
        if self._user.has_any_role(roles):
            return True
        # Roles granted in canes (config:dewars) also give access to pucks
        return permissionKey == 'pucks' and self.has_cane_roles_access()

    def has_cane_roles_access(self):
        """ Return True if the current user has any of the roles
        granted access to the pucks of a cane (see Puck.cane_roles_level).
        """
        return any(self.Puck.cane_roles_level(c, self._user)
                   for d in self.get_config('dewars').get('dewars', [])
                   for c in d.get('canes', []))

    def check_page_access(self, page_id):
        """ Return True if the current user (logged or not) can see the page.
        Access is defined in the 'pages' section of config:permissions,
        mapping page_id (or '*' for any other page) to one of:
            'public': everyone, even without login
            'user': any logged user
            [roles]: logged users with any of these roles (managers always)
        If there is no 'pages' section, all pages are public.
        """
        perms = self.get_config('permissions').get('pages', None)
        if perms is None:
            return True

        access = perms.get(page_id, perms.get('*', 'user'))
        if access == 'public':
            return True

        user = self._user
        if user is None or not user.is_authenticated:
            return False

        if access == 'user' or user.is_manager:
            return True

        roles = [access] if isinstance(access, str) else access
        return any(r in user.roles for r in roles)

    def check_resource_access(self, resource, permissionKey, debug=False):
        """ Check if the user has permission to access bookings for this
        resource based on the resource tags and user's roles. """

        if self._user.is_manager:
            return True

        perms = self.get_config('permissions')
        
        def _user_allowed(roles):
            return 'user' in roles or self._user.has_any_role(roles)

        r = any(t in resource.tags and _user_allowed(u)
                    for t, u in perms.get(permissionKey, {}).items())
        if debug:
            print(f"resource.tags: {resource.tags}", flush=True)
            print(f"permissionKey: {permissionKey}", flush=True)
            print(f"roles: {self._user.roles}", flush=True)
            print(json.dumps(perms, indent=4), flush=True)
            print(f"access: {r}", flush=True)
        return r

    # ------------------- BOOKING helper functions -----------------------------
    def create_basic_booking(self, attrs, **kwargs):
        if 'type' not in attrs:
            attrs['type'] = 'booking'

        b = self.Booking(**attrs)
        # Column default only applies if extra is not passed, so also
        # avoid storing an explicit null
        if b.extra is None:
            b.extra = {}

        def _set_user(key):
            keyid = key + '_id'
            if keyid not in attrs:
                setattr(b, keyid, self._user.id)
                setattr(b, key, self._user)
            elif key not in attrs:
                if user_id := attrs.get(keyid, 0):
                    u = self.get_user_by(id=int(user_id))
                    setattr(b, key, u)

        _set_user('creator')
        _set_user('owner')
        _set_user('operator')

        return b

    def validate_booking(self, booking, **kwargs):
        return self.__validate_booking(booking, **kwargs)

    def __validate_booking(self, booking, **kwargs):
        r = self.get_resource_by(id=booking.resource_id)

        if r is None:
            raise Exception("Select a valid Resource for this booking.")

        check_min_booking = kwargs.get('check_min_booking', True)
        check_max_booking = kwargs.get('check_max_booking', True)

        # Booking starting date should be before ending date
        if booking.start >= booking.end:
            raise Exception("The booking 'end' should be after the 'start'. ")

        user = self._user
        # The following validations do not apply for managers
        if not user.is_manager:
            if not self.check_resource_access(r, 'create_booking'):
                raise Exception("Users can not create/modify bookings for "
                                "this type of resource.")

            # Selected resource should be active
            if not r.is_active:
                raise Exception("Selected resource is inactive now. ")

            self.__check_restricted_booking(r, booking)
            self.__check_independent_booking(r, booking)

            # Booking can not be made in the past
            if (booking.start.date() < self.now().date() and
                    not self.check_resource_access(r, 'past_bookings')):
                raise Exception("The booking 'start' can not be in the past. ")

            # Booking time should be bigger than the minimum for this resource
            if check_min_booking and r.min_booking > 0:
                mm = dt.timedelta(minutes=int(r.min_booking * 60))
                if booking.duration < mm:
                    raise Exception("The duration of the booking is less that "
                                    "the minimum specified for the resource. ")

            # Booking time should be less than the maximum for this resource
            if booking.type == 'booking' and check_max_booking and r.max_booking > 0:
                mm = dt.timedelta(minutes=int(r.max_booking * 60))
                if booking.duration > mm:
                    raise Exception("The duration of the booking is greater that "
                                    "the maximum allowed for the resource. ")

            # Validate if there are restrictions in max number of bookings for
            # this type of resource or similar ones (same tags)
            self.__check_pending_bookings(r, booking)

        s, e = booking.start, booking.end
        week = dt.timedelta(days=7)
        overlap = self.get_bookings_range(s - week, e + week, resource=r)

        app = None

        if not booking.is_slot:
            # Check there is not overlapping with other non-slot events
            overlap_noslots = [b for b in overlap
                               if not b.is_slot and booking.overlap(b)]
            if overlap_noslots:
                raise Exception("Booking is overlapping with other events: %s"
                                % overlap_noslots)

            overlap_slots = [b for b in overlap
                             if b.is_slot and booking.inside_slot(b)]

            # Always try to find the Application to set in the booking unless
            # the owner is a manager
            owner = self.get_user_by(id=booking.owner_id)

            if owner and not owner.is_manager:
                apps = owner.get_applications()
                n = len(apps)

                if n == 0 and r.requires_application:
                    raise Exception("User %s has no active application"
                                    % owner.name)

                # Let's try to find an application that allows the owner to book
                def find_app():
                    for b in overlap_slots:
                        for a in apps:
                            if b.application_in_slot(a):
                                return a

                    for a in apps:
                        if a.no_slot(r.id):
                            return a

                    return None

                app = find_app()

                # In the case of a manager updating a booking, the manager
                # can do the booking despise the SLOTs and Application rules
                if app is None and user.is_manager and apps:
                    app = apps[0]

                user_can_book = any(user.can_book_slot(s) for s in overlap_slots)

                if (app is None and not user.is_manager
                    and not user_can_book and r.requires_slot):
                    raise Exception("You do not have permission to book "
                                    "outside slots for this resource or have not "
                                    "access to the given slot. ")

        if app is not None:
            booking.application_id = app.id
            count = self.count_booking_resources([app.id],
                                                 resource_tags=r.tags.split())
            for tagKey, tagCount in count[app.id].items():
                alloc = app.get_quota(tagKey)
                if alloc:  # if different from None or 0, then check
                    if tagCount + booking.days > alloc:
                        raise Exception("Exceeded number of allocated days "
                                        "for application %s on resource tag '%s'"
                                        % (app.code, tagKey))
        else:
            booking.application_id = None

    def __is_unclaimed_slot(self, resource, booking):
        """ Return True if the booking is inside a slot that starts within the
        next 'unclaimed_slot_hours' (config:bookings, default 24).
        Such slots can be booked without the pending bookings limit. """
        hours = self.get_config('bookings').get('unclaimed_slot_hours', 24)
        if not hours or booking.start - self.now() > dt.timedelta(hours=hours):
            return False

        return any(b.is_slot and booking.inside_slot(b)
                   for b in self.get_bookings_range(booking.start, booking.end,
                                                    resource=resource))

    def __check_pending_bookings(self, resource, booking):
        """ Check the maximum number of pending (upcoming) bookings per lab
        for resources with a given tag or name (sessions_config 'pending_bookings',
        e.g. 'Krios01': 1, 'arctica': 2). Bookings of all the members of the
        owner's lab (same PI) are counted.
        """
        def _match(key, r):
            return key == r.name or key in r.tags.split()

        pending = self.__get_session_dict('pending_bookings')
        limits = {k: int(m) for k, m in pending.items()
                  if int(m) > 0 and _match(k, resource)}

        if not limits or self.__is_unclaimed_slot(resource, booking):
            return

        owner = self.get_user_by(id=booking.owner_id) or self._user
        pi = owner.get_pi()
        lab_ids = {owner.id}
        if pi is not None:
            lab_ids.add(pi.id)
            lab_ids.update(u.id for u in pi.lab_members)

        cond = sqlalchemy.and_(self.Booking.start >= self.now(),
                               self.Booking.type == 'booking',
                               self.Booking.owner_id.in_(lab_ids))
        nextBookings = [b for b in self.get_bookings(condition=cond)
                        if b.id != booking.id]

        for key, m in limits.items():
            count = sum(1 for b in nextBookings if _match(key, b.resource))
            if count >= m:
                raise Exception("Your lab already reached the maximum number "
                                "of pending bookings (%d) for '%s'. " % (m, key))

    def __booking_on_weekend(self, booking):
        """ Return True if any part of the booking falls on Saturday or Sunday
        (in the local timezone). """
        start = self.dt_as_local(booking.start)
        # Exclude the end instant, a booking ending at Sat 00:00 is not on weekend
        end = self.dt_as_local(booking.end) - dt.timedelta(microseconds=1)
        day = start.date()
        while day <= end.date():
            if day.weekday() >= 5:
                return True
            day += dt.timedelta(days=1)
        return False

    def restricted_names(self, user):
        """ Names of the instruments a user is restricted to (empty if the
        user is not restricted). """
        names = []
        for rid in user.restricted_resources:
            if r := self.get_resource_by(id=rid):
                names.append(r.name.strip())
        return names

    def __check_restricted_booking(self, resource, booking):
        """ Users with 'restricted_resources' can only book those. """
        owner = self.get_user_by(id=booking.owner_id) or self._user

        if owner.is_manager or owner.can_book_resource(resource.id):
            return

        names = self.restricted_names(owner)
        allowed = (' and '.join([', '.join(names[:-1]), names[-1]])
                   if len(names) > 1 else ''.join(names))
        who = 'You' if owner.id == self._user.id else owner.name
        raise Exception(f"{who} can only book {allowed or 'no instruments'}. ")

    def __check_independent_booking(self, resource, booking):
        """ Check the 'independent' rules from the 'resources' config, e.g:
            "independent": {"Krios01": "weekends", "Aquilos2": "anyday"}
        With 'anyday', only independent users can book the resource.
        With 'weekends', only independent users can book on weekends.
        """
        independent = self.get_config('resources').get('independent', {})
        mode = independent.get(resource.name, None)

        if mode is None:
            return

        owner = self.get_user_by(id=booking.owner_id) or self._user

        if owner.is_manager or owner.is_independent_for(resource.id):
            return

        if mode == 'anyday':
            raise Exception(f"Only independent users can book {resource.name}. ")

        if mode == 'weekends':
            if self.__booking_on_weekend(booking):
                raise Exception(f"Only independent users can book "
                                f"{resource.name} on weekends. ")
        else:
            raise Exception(f"Invalid independent mode '{mode}' for resource "
                            f"{resource.name}, expected 'anyday' or 'weekends'.")

    def __check_cancellation(self, booking, attrs=None):
        """ Check if this booking can be updated or deleted.
        Normal users can only delete or modify the booking up to X hours
        before the starting time. The amount of hours is defined by the
        booking latest_cancellation property.
        Managers can change bookings even the same day and only
        Administrators can change past events.
        This function will raise an exception if a condition is not meet.
        """
        user = self._user
        if user.is_manager:
            return  # admin can cancel/modify at any time

        if not self.check_resource_access(booking.resource, 'delete_booking'):
            raise Exception("Users can not delete/modify bookings for "
                            "this type of resource.")

        if booking.type != 'booking': 
            raise Exception("Special bookings (e.g. slots, downtimes, maintenance) can only be deleted or modified by the staff. ")

        def _pi_of_owner(owner):
            return user.is_pi and owner.same_pi(user)
            
        owner = self.get_user_by(id=booking.owner_id)
        can_modify = owner is not None and (owner.id == user.id or owner.get_pi() == user)
        if not can_modify:
            raise Exception("You are not authorized to delete/modify this booking. ")

        # latest_cancellation might be defined as a measure to prevent users
        # to delete bookings before that amount of time
        # latest_cancellation = 0 means that there is not restriction
        if latest := booking.resource.latest_cancellation:
            def _error(action):
                raise Exception('This booking can not be %s. \n'
                                'Should be %d hours in advance. '
                                % (action, latest))

            start, end = booking.start, booking.end
            if start - dt.timedelta(hours=latest) < self.now():
                if attrs:  # Update case, where we allow modification except dates
                    if start != attrs['start'] or end != attrs['end']:
                       _error('updated')
                else:  # Delete case
                    _error('deleted')

    def _modify_bookings(self, attrs, modifyFunc):
        """ Return one or many bookings if repeating event.
        Params:
            attrs:
                id: Id of the main booking
                modify_all: If True, all repeating bookings from this one will be
                returned
        """
        booking_id = attrs['id']
        modify_all = attrs.pop('modify_all', 'no') == 'yes'

        # Get the booking with the given id
        booking = self.get_booking_by(id=booking_id)

        if not booking:
            raise Exception("There is no booking with ID=%s" % booking_id)

        rid = booking.repeat_id
        result = [booking]

        if rid is not None:
            repeats = [
                b for b in self.get_bookings(condition='repeat_id="%s"' % rid)
                if b.start > booking.start
            ]
            if modify_all:
                result.extend(repeats)
            else:
                # If not modify_all, we should detach this booking from the
                # repeating series by setting its repeat_id to None
                # and generating a new repeat_id for the future events of the
                # series
                booking.repeat_id = None
                uid = str(uuid.uuid4())
                for b in repeats:
                    b.repeat_id = uid

        for b in result:
            modifyFunc(b)

        self.commit()

        return result

    def _session_data_path(self, session):
        if not session.data_path:
            return ''
        return os.path.join(self._sessionsPath, session.data_path)

    class WorkerStream:
        """ Helper class to centralize functions related to a
        Redis stream for a worker machine.
        """
        def __init__(self, worker, dm):
            self.worker = worker
            self.name = f"{worker}:tasks"
            self.dm = dm
            self.r = dm.r

        def stream_exists(self):
            return self.r.exists(self.name)

        def group_exists(self):
            groups = self.r.xinfo_groups(self.name)
            return len(groups) > 0 and groups[0]['name'] == 'group'

        def connect(self):
            # Create new group and stream for this worker if not exists
            if not self.stream_exists():
                return self.r.xgroup_create(self.name, 'group', mkstream=True)
            elif not self.group_exists():
                return self.r.xgroup_create(self.name, 'group')

            return True

        def create_task(self, task):
            task['args'] = json.dumps(task['args'])
            task_id = self.r.xadd(self.name, task)
            # Create a stream for this task history
            self.update_task(task_id, {'created': Pretty.now()})
            return task_id

        def update_task(self, task_id, event):
            try:
                # Let change None values by empty string since Redis does not like None
                redisEvent = {k: '' if v is None else v for k, v in event.items()}
                self.r.xadd(f"task_history:{task_id}", redisEvent, maxlen=event.get('maxlen', None))
            except Exception as e:
                raise Exception(f">>>> ERROR updating task_id: {task_id}. event: {event}")

            if 'done' in event:
                self.finish_task(task_id)

        def finish_task(self, task_id):
            self.r.xack(self.name, 'group', task_id)

        def delete_task(self, task_id):
            try:
                self.finish_task(task_id)
                self.r.xdel(self.name, task_id)
                self.r.delete(f"task_history:{task_id}")
            except:
                return 0
            return 1

        def get_new_tasks(self, block=30000):
            results = self.r.xreadgroup('group', self.worker, {self.name: '>'},
                                        block=block)
            new_tasks = []
            if results:
                for task_id, task in results[0][1]:
                    task['id'] = task_id
                    new_tasks.append({
                        'id': task_id,
                        'name': task['name'],
                        'args': json.loads(task.get('args', '{}')),
                })
            return new_tasks

        def get_all_tasks(self):
            tasks = []
            pending = self.get_pending_tasks()

            for tid, fields in self.r.xrange(self.name):
                histKey = f"task_history:{tid}"
                history = self.r.xlen(histKey)
                done = self.dm.is_task_done(tid)
                tasks.append({
                    'id': tid,
                    'name': fields['name'],
                    'args': json.loads(fields.get('args', '{}')),
                    'history': history,
                    'status': 'pending' if tid in pending else ('done' if done else ''),
                })
            return tasks

        def get_pending_tasks(self):
            pending = set()
            if self.stream_exists() and self.group_exists():
                n = self.r.xpending(self.name, 'group')['pending']
                for t in self.r.xpending_range(self.name, 'group', '-', '+', n):
                    pending.add(t['message_id'])

            return pending

    def set_frames(self, microscopeName, framesInfo):
        """ Store information about a microscope frames folder reported by a worker.
        It will be stored in memory for efficient read-write. """
        self.r.set(f'frames:{microscopeName}', json.dumps(framesInfo))

    def get_frames(self, microscopeName):
        """ Get frames information for a given microscope. """
        # return json.loads(self.r.get(f'frames:{microscopeName}'))
        e = self.get_log_lastevent(f'frames:{microscopeName}')
        return e[1] if e else None

    # ---------------------------- ENTRIES ---------------------------------
    def get_hosts(self):
        """ Hosts (workers) from the config, cached in Redis, so it is the
        same for all the server processes (not cached in this instance). """
        return self.get_config('hosts')

    def worker_seen(self, worker):
        """ Register the last time a worker made a request to the server. """
        if self.r is not None:
            self.r.hset('workers:seen', worker, Pretty.now())

    def get_workers_seen(self):
        """ Last time each worker made a request: {worker: datetime str}. """
        return self.r.hgetall('workers:seen') if self.r is not None else {}

    def get_workers(self):
        return self.get_hosts()

    def connect_worker(self, worker, specs, python=None):
        """ Register the worker connection, with its specs and Python
        environment rows (see emhub.utils.python_env), if reported. """
        now = self.now()
        self.get_worker_stream(worker, update=True).connect()
        hosts = self.get_hosts()
        w = hosts[worker]
        w.pop('updated', None)  # last request time is kept in Redis (worker_seen)
        w.update({'specs': specs,
                  'connected': Pretty.datetime(now)})
        if python:
            w['python'] = python
        else:  # older workers do not report it
            w.pop('python', None)
        self.update_config('hosts', hosts, cache=True)

    def get_worker_stream(self, worker, update=False):
        host = self.get_hosts().get(worker, None)

        if host is None:
            raise Exception("Unregistered host %s" % worker)

        if update:
            self.worker_seen(worker)

        return DataManager.WorkerStream(worker, self)

    def get_all_tasks(self):
        if self.r is None:
            return {}

        for k in self.get_hosts().keys():
            yield k, self.get_worker_stream(k).get_all_tasks()

    def get_task_history(self, task_id, count=None, reverse=True):
        return self.get_log_events(f"task_history:{task_id}",
                                   count=count, reverse=reverse)

    def get_task_lastevent(self, task_id):
        return self.get_log_lastevent(f"task_history:{task_id}")

    def is_task_done(self, task_id):
        last_event = self.get_task_lastevent(task_id)
        return 'done' in last_event[1] if last_event else False

    def get_task_lastupdate(self, task_id):
        last_event = self.get_task_lastevent(task_id)
        return self.dt_from_redis(last_event[0] if last_event else task_id)

    def update_log(self, log_id, event):
        """ Add an event to an existing log. """
        # Let change None values by empty string since Redis does not like None
        maxlen = event.pop('maxlen', None)
        r_event = {k: '' if v is None else v for k, v in event.items()}
        self.r.xadd(log_id, r_event, maxlen=maxlen)

    def get_log_events(self, log_id, count=None, reverse=True):
        """ Return all the events for that log.

        Args:
            log_id: id of the log
            count: number of events to retrieve, all if count is None
            reverse: if True, retrieve the events in reverse order
        """
        if self.r is None:  # No Redis (e.g. local devel server)
            return []
        funcName = 'xrevrange' if reverse else 'xrange'
        return getattr(self.r, funcName)(log_id, count=count)

    def get_log_lastevent(self, log_id):
        """ Shortcut to retrieve the last event from the history. """
        events = self.get_log_events(log_id, count=1, reverse=True)
        return events[0] if events else None

    def get_log_lastupdate(self, log_id):
        last_event = self.get_task_lastevent(log_id)
        return self.dt_from_redis(last_event[0] if last_event else None)


class RepeatRanges:
    """ Helper class to generate a series of events with start, end. """
    OPTIONS = {'weekly': 7, 'bi-weekly': 14}

    def __init__(self, frequency, attrs):
        days = self.OPTIONS.get(frequency, None)

        if days is None:
            raise Exception("Invalid repeat value '%s'" % frequency)

        self._delta = dt.timedelta(days=days)
        self._attrs = attrs

    def move(self):
        """ Increase the start, end range by the interal delta. """
        self._attrs['start'] += self._delta
        self._attrs['end'] += self._delta

