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
import datetime
import os
import sys
from glob import glob


__version__ = '2.0.0-rc261217'


def create_app(test_config=None):
    import flask
    import flask_login
    import jinja2
    import importlib.util

    from .blueprints import api_bp, images_bp, pages_bp
    from .utils import (datetime_to_isoformat,
                        pretty_date, pretty_datetime, pretty_quarter,
                        send_json_data, send_error, shortname, pairname)
    from .notifications import NotificationManager
    from .notification_events import register_core_events

    from emtools.utils import Pretty, Path

    # create and configure the app
    emhub_instance_path = os.environ.get('EMHUB_INSTANCE', None)
    emhub_url_external = bool(int(os.environ.get('EMHUB_URL_EXTERNAL', 1)))

    app = flask.Flask(__name__,
                      instance_path=emhub_instance_path,
                      instance_relative_config=True)

    def load_module(module_name):
        """ Allow to load a Python module from path for extending EMhub."""
        module_path = os.path.join(emhub_instance_path, 'extra', module_name) + '.py'
        if os.path.exists(module_path):
            spec = importlib.util.spec_from_file_location(module_name, module_path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
        return None

    def default_content():
        return os.environ.get('EMHUB_DEFAULT_CONTENT', 'dashboard')

    extra_api = load_module('api')
    if extra_api and 'extend_api' in dir(extra_api):
        print(f"Extending api from: {extra_api.__file__}")
        extra_api.extend_api(api_bp)

    app.register_blueprint(api_bp, url_prefix='/api')
    app.register_blueprint(images_bp, url_prefix='/images')
    app.register_blueprint(pages_bp, url_prefix='/pages')

    ####
    # config specified here can be overridden by the config file

    app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0
    app.config['SECRET_KEY'] = 'dev'

    app.config["IMAGES"] = os.path.join(app.instance_path, 'images')
    app.config["USER_IMAGES"] = os.path.join(app.config["IMAGES"], 'user')
    app.config["ENTRY_FILES"] = os.path.join(app.instance_path, 'entry_files')
    app.config["RESOURCE_FILES"] = os.path.join(app.instance_path, 'resource_files')
    app.config["ALLOWED_IMAGE_EXTENSIONS"] = ["JPEG", "JPG", "PNG", "GIF"]
    app.config["SESSIONS"] = os.path.join(app.instance_path, 'sessions')
    app.config["PAGES"] = os.path.join(app.instance_path, 'pages')

    if test_config is None:
        # load the instance config, if it exists, when not testing
        app.config.from_pyfile('config.py', silent=True)
    else:
        # load the test config if passed in
        app.config.from_mapping(test_config)

    app.use_ldap = app.config.get('EMHUB_AUTH', 'local') == 'LDAP'

    if not app.config.get('EMHUB_URL') and not app.config.get('TESTING'):
        # Email links (e.g. password reset) then use the host of the request,
        # which a client can set if the web server passes any host on
        app.logger.warning("EMHUB_URL is not set in config.py: links in emails "
                           "use the host of the request.")

    # From this point on, any config items specified override conflicting
    # settings from the config file.

    # Instance-specific app setup (e.g. SLL's PortalManager) is wired up
    # later via the 'app_setup' extension hook, once app.dm exists - see
    # extra_setup below.

    # ensure the instance folder exists
    os.makedirs(app.config['USER_IMAGES'], exist_ok=True)
    os.makedirs(app.config['ENTRY_FILES'], exist_ok=True)
    os.makedirs(app.config['RESOURCE_FILES'], exist_ok=True)
    os.makedirs(app.config['SESSIONS'], exist_ok=True)
    os.makedirs(app.config['PAGES'], exist_ok=True)

    # Define some content_id list that does not requires login
    NO_LOGIN_CONTENT = ['user_reset_password', 'user_set_password']

    def no_login_content(content_id, params):
        """ Return True if the content can be shown without login.
        Pages are only shown if they are public (see config:permissions).
        """
        if content_id in ['pages', 'page_body']:
            return app.dm.check_page_access(params.get('page_id', ''))
        # Only when registration is enabled (form 'config:registration')
        if content_id == 'user_registration':
            return app.dm.registration_enabled()
        return content_id in NO_LOGIN_CONTENT

    # Allow to define customized templates in the instance folder
    # templates should be in: 'extra/templates'
    # and will take precedence from the ones in the emhub/template folder
    here = os.path.abspath(os.path.dirname(__file__))
    emhub_instance_extra = os.path.join(emhub_instance_path, 'extra')
    template_folders = [os.path.join(emhub_instance_extra, 'templates'),
                        os.path.join(here, 'templates')]

    templates = []
    for folder in template_folders:
        templates.extend([os.path.basename(f) for f in glob(os.path.join(folder, '*.html'))])

    app.logger.debug("Template folders: %s" % template_folders)

    app.jinja_loader = jinja2.FileSystemLoader(template_folders)

    def sidebar_access():
        """ Which optional sidebar links the current user can see.
        Every route rendering main.html needs these (main and pages).
        """
        dm = app.dm
        view_registrations = app.user.is_manager and dm.registration_enabled()
        return {
            'view_usage_report': dm.check_user_access('usage_report'),
            'view_pucks': dm.check_user_access('pucks'),
            'view_inventories': dm.check_user_access('inventories'),
            # Instrument Help, only when 'config:issues' exists
            'view_issue_report': (dm.check_user_access('issue_report') and
                                  dm.get_form_by(name='config:issues') is not None),
            # Registration requests, only when 'config:registration' exists,
            # with the number of pending ones next to the link
            'view_registration_requests': view_registrations,
            'registration_pending': (dm.count_pending_registrations()
                                     if view_registrations else 0)
        }

    app.sidebar_access = sidebar_access

    def register_basic_params(kwargs):
        kwargs['current_app'] = app
        kwargs['is_devel'] = app.is_devel
        kwargs['version'] = app.get_version()
        kwargs['emhub_title'] = app.config.get('EMHUB_TITLE', '')

        kwargs['possible_booking_owners'] = app.dc.get_pi_labs()
        kwargs['possible_operators'] = app.dc.get_possible_operators()
        kwargs['booking_types'] = app.dm.Booking.TYPES
        kwargs['currency'] = app.dm.get_config('resources').get('currency', '$')
        try:
            display = app.dm.get_config('bookings')['display']
            kwargs['show_application'] = display['show_application']
        except:
            kwargs['show_application'] = False
        if 'resources' not in kwargs:
            kwargs['resources'] = app.dc.get_resources(image=True)['resources']

    @app.route('/main', methods=['GET', 'POST'])
    def main():
        if flask.request.method == 'GET':
            params = flask.request.args.to_dict()
        else:
            params = flask.request.form.to_dict()

        content_id = params.pop('content_id', 'empty')
        # embed=1: the content alone, without the top bar, sidebar and
        # footer, to show inside an iframe of another page (main_embed.html)
        embed = bool(params.pop('embed', ''))
        template = 'main_embed.html' if embed else 'main.html'
        kwargs = {'content_id': content_id,
                  'params': params,
                  'embed': embed
                  }

        dm = app.dm  # shortcut

        # Special case to load a processing project
        # PROCESSING_PROJECT = 1 should be in config.py
        # this will login admin by default and also redirect to
        # the flowchart page template
        if processing := app.config.get('PROCESSING_PROJECT', None):
            params['login_user'] = 1  # admin
            kwargs['content_id'] = 'processing_flowchart'
            kwargs['params'] = {'path': processing}

        if 'login_user' in params and app.is_devel:
            user_id = params['login_user']
            user = dm.get_user_by(id=user_id)
            if user is None:
                return send_error("Invalid user id: '%s'" % user_id)
            elif user != app.user:
                flask_login.logout_user()
                flask_login.login_user(user)

        if app.user.is_authenticated:
            if content_id == 'user_login':  # Redirects to Dashboard by default
                kwargs['content_id'] = default_content()
            app.user.image = app.dc.user_profile_image(app.user)
            kwargs.update(app.sidebar_access())
        else:
            if not no_login_content(content_id, params):
                kwargs = {'content_id': 'user_login',
                          'next_content': content_id,
                          'params': {}}

        register_basic_params(kwargs)

        return flask.render_template(template, **kwargs)

    def _redirect(endpoint, **kwargs):
        return flask.redirect(flask.url_for(endpoint, _external=emhub_url_external, **kwargs))

    @app.route('/', methods=['GET', 'POST'])
    @app.route('/index', methods=['GET', 'POST'])
    def index():
        # return _redirect('pages.index', page_id='welcome')
        return _redirect('login')

    @app.route('/login', methods=['GET'])
    def login():
        """ This view will be called when the user lands in the login page (GET)
        and also when login credentials are submitted (POST).
        """
        next_content = flask.request.args.get('next_content', default_content())
        return _redirect('main', content_id=next_content)

    def _default_login_user(username, password):
        user = None

        if not app.config.get('CASE_SENSITIVE_USERNAMES', True):
            username = username.lower()

        if user := app.dm.get_user_by(username=username):  # First check that the user in the db, then try to authenticate
            # Local authentication
            if not user.check_password(password):
                user = None

        return user

    @app.route('/do_login', methods=['POST'])
    def do_login():
        """ This view will be called as POST from the user login page. """
        username = flask.request.form['username']
        password = flask.request.form['password']
        next_content = flask.request.form.get('next_content', 'index')
        authenticated = None
        
        login_user_func = getattr(app, 'login_user', _default_login_user)
        user = login_user_func(username, password)

        if not user:
            flask.flash('Invalid username or password')
            return _redirect('login')

        flask_login.login_user(user)

        if next_content == 'user_login':
            next_content = default_content()
        return _redirect('main', content_id=next_content)

    @app.route('/do_switch_login', methods=['POST'])
    @flask_login.login_required
    def do_switch_login():
        """ This view will be called as POST from a currently logged admin user.
         It will allow admins to login as another users for troubleshooting.
        """
        if not app.user.is_manager:
            return send_error("Current user is not admin!")

        username = flask.request.json['username']

        user = app.dm.get_user_by(username=username)
        if user is None:
            return send_error("Invalid username: '%s'" % username)

        flask_login.logout_user()
        flask_login.login_user(user)

        return send_json_data({'user': user.id})

    @app.route('/logout', methods=['GET', 'POST'])
    def do_logout():
        flask_login.logout_user()
        return _redirect('index')

    def _find_user_by_email(email):
        """ User with this email, ignoring the case (stored emails may come
        from LDAP), or with the short form username@domain. With LDAP, the
        directory is asked for other forms of the email. """
        def _match(*logins):
            logins = {v.lower() for v in logins if v}
            for u in app.dm.get_users():
                if u.email and u.username:
                    domain = u.email.split('@')[-1]
                    if {u.email.lower(), f'{u.username}@{domain}'.lower()} & logins:
                        return u
            return None

        user = _match(email)
        if user is None and app.use_ldap:
            try:
                account = app.ldap_find_user(email)
            except Exception as e:
                app.logger.error(f"LDAP lookup of '{email}' failed: {e}")
                account = None
            if account and account['email']:
                domain = account['email'].split('@')[-1]
                user = _match(account['email'],
                              f"{account['username']}@{domain}")
        return user

    def _uses_ldap(user):
        """ True if the user signs in with the LDAP account (no EMhub password). """
        return app.use_ldap and not user.auth_local

    @app.route('/reset_password', methods=['GET'])
    def reset_password():
        """ This view will be called when the user lands in the login page (GET)
        and also when login credentials are submitted (POST).
        """
        return _redirect('main', content_id='user_reset_password')

    @app.route('/reset_password_request', methods=['POST'])
    def reset_password_request():
        """ This view will be called as POST from the user login page.
        The answer is the same whether the email belongs to an account or
        not, so the page does not tell who has an account. """
        email = flask.request.form['user-email'].strip()
        if not email:
            flask.flash("ERROR: Enter your email.")
            return _redirect('reset_password')

        user = _find_user_by_email(email)
        if user is not None and not user.is_active:
            # Same answer, no email: a deactivated (or pending) account
            # gets no reset link
            app.logger.info(f"Password reset asked for user {user.id} "
                            f"with status '{user.status}': no email sent")
        elif user is not None:
            if _uses_ldap(user):
                # The password is the one of the institutional account: EMhub
                # can not reset it. The email (no link) says so.
                records = app.notify('account.password_reset', user=user,
                                     actor=user)
            else:
                token = user.get_reset_password_token()
                app.dm.commit()  # store the token hash
                records = app.notify('account.password_reset', user=user,
                                     token=token, actor=user)
            if not records or any(r.get('status') not in ('sending', 'sent', 'captured')
                                  for r in records):
                # Not the records: their body has the reset link
                errors = [(r.get('status'), r.get('error')) for r in records or []]
                app.logger.error(f"Password reset email for user {user.id} "
                                 f"could not be sent: {errors}")

        flask.flash("If this email belongs to an EMhub account, you will get "
                    "an email with the next steps. Please also check your "
                    "spam folder.")
        return _redirect('reset_password')

    def _reset_link_user(token):
        """ User of a valid reset link (not for LDAP accounts), else None. """
        user = app.dm.User.verify_reset_password_token(token)
        return None if user is None or _uses_ldap(user) else user

    def _token_page(response):
        """ Headers of every answer to a reset link: the token is in the URL,
        so the page must not be stored or sent on to other sites. """
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        return response

    @app.route('/do_reset_password/<token>', methods=['GET', 'POST'])
    def do_reset_password(token):
        """ The link of the reset email.
        GET: shows the form for the new password. It does not use the token
             and does not log in, so a link opened by an email scanner (or
             twice) still works.
        POST: sets the new password and only then makes the token invalid,
             in one transaction (see DataManager.reset_password_with_token).
             The user then signs in as usual (no automatic login).
        """
        if app.user.is_authenticated:
            return _token_page(_redirect('index'))

        invalid = ("ERROR: This link to reset the password is not valid "
                   "or has expired. Please ask for a new one.")
        if _reset_link_user(token) is None:
            flask.flash(invalid)
            return _token_page(_redirect('main', content_id='user_reset_password'))

        if flask.request.method == 'POST':
            password = flask.request.form.get('password', '')
            if not password:
                flask.flash("ERROR: Enter the new password.")
            elif password != flask.request.form.get('password2', ''):
                flask.flash("ERROR: The two passwords do not match.")
            else:
                user = app.dm.reset_password_with_token(
                    token, password, accept=lambda u: not _uses_ldap(u))
                if user is None:  # used or replaced in the meantime
                    flask.flash(invalid)
                    return _token_page(_redirect('main', content_id='user_reset_password'))
                app.notify('account.password_changed', user=user, actor=user)
                flask.flash("Your password has been changed. Please sign in "
                            "with the new password.")
                return _token_page(_redirect('login'))

        kwargs = {'content_id': 'user_set_password', 'params': {'token': token}}
        register_basic_params(kwargs)
        return _token_page(flask.make_response(flask.render_template('main.html', **kwargs)))

    @app.route('/get_content', methods=['GET', 'POST'])
    def get_content():
        if flask.request.method == 'GET':
            content_kwargs = flask.request.args.to_dict()
        else:
            content_kwargs = flask.request.form.to_dict()

        content_id = content_kwargs['content_id']

        if app.user.is_authenticated or no_login_content(content_id, content_kwargs):
            try:
                if content_id.startswith('raw_'):
                    app.dc.check_user_access('raw')

                kwargs = app.dc.get(**content_kwargs)
            except Exception as e:
                import traceback
                tb = traceback.format_exc()
                error = {
                    'message': str(e),
                    'body': tb,
                    'content_id': content_id
                }
                return flask.render_template('error_dialog.html', error=error)
        else:
            kwargs = {'next_content': content_id,
                      'registration_enabled': app.dm.registration_enabled()}
            content_id = 'user_login'

        content_template = content_id + '.html'

        if content_template in templates:
            # Render from templates already in EMhub
            register_basic_params(kwargs)

            if app.is_devel:
                app.logger.debug(f"template: {content_template}, kwargs: {content_kwargs}")

            if content_id == 'user_set_password':
                # Has the reset token (form action): see _token_page
                return _token_page(flask.make_response(
                    flask.render_template(content_template, **kwargs)))
            return flask.render_template(content_template, **kwargs)

        error = {
            "message": "Template '%s' not found." % content_template,
            "content_id": content_id
        }
        return flask.render_template('error_dialog.html', error=error)

    @app.template_filter('basename')
    def basename(filename):
        return os.path.basename(Path.rmslash(filename)) if filename else ''

    @app.template_filter('id_from_label')
    def id_from_label(label):
        return label.translate(label.maketrans("", "", "!#$%^&*()/\\ "))

    @app.template_filter('range_params')
    def range_params(date_range):
        s = date_range[0].strftime("%Y/%m/%d")
        e = date_range[1].strftime("%Y/%m/%d")
        return "&start=%s&end=%s" % (s, e)

    @app.template_filter('weekday')
    def weekday(dt):
        return app.dm.local_weekday(dt)

    @app.template_filter('booking_span')
    def booking_span(b):
        s = weekday(b.start)
        if b.hours > 24:
            s += ' - ' + weekday(b.end)
        return s

    @app.template_filter('redis_datetime')
    def redis_datetime(task_id, elapsed=False):
        dt = app.dm.dt_from_redis(task_id)
        dtStr = dt.strftime("%Y/%m/%d %H:%M:%S")
        if elapsed:
            dtStr += f" ({Pretty.elapsed(dt, now=app.dm.now())})"
        return dtStr

    @app.template_filter('pretty_elapsed')
    def pretty_elapsed(ts):
        return Pretty.elapsed(ts, now=app.dm.now())

    def url_for_content(contentId, **kwargs):
        return flask.url_for('main', _external=emhub_url_external, content_id=contentId, **kwargs)

    def url_for_static(filename):
        """ Static file URL with its modification time as version,
        so browsers reload it when the file changes (e.g. emflow bundle).
        """
        path = os.path.join(app.static_folder, filename)
        version = int(os.path.getmtime(path)) if os.path.exists(path) else 0
        return flask.url_for('static', filename=filename, v=version)

    def booking_cost(b):
        """ Calculate the cost of a booking.
        By default, it will be calculated based on the number of days
        and the cost per day of the resource.
        This function could be re-defined to change how to calculate
        the booking costs. For example, one could compute the
        booking cost per hours.
        """
        return b.total_cost

    def get_ldap_username(email):
        ldap_username = None

        if not app.config.get('CASE_SENSITIVE_USERNAMES', True):
            email = email.lower()

        user = app.dm.get_user_by(username=email)

        if user:  # First check that the user in the db, then try to authenticate

            auth_local = user.auth_local or not app.use_ldap

            if auth_local:
                raise Exception("LDAP authentication is not configured.")
            else:
                with app.ldap_manager.connection as conn:
                    search_filter = f'(mail={email})'
                    # attributes=['sAMAccountName'] retrieves the short username
                    conn.search(
                        search_base=app.config['LDAP_BASE_DN'],
                        search_filter=search_filter,
                        attributes=['sAMAccountName']
                    )
                    ldap_username = conn.entries[0].sAMAccountName.value if conn.entries else None

        return ldap_username

    def ldap_find_user(text):
        """ Find an account in the LDAP directory from its username
        (sAMAccountName) or any of its emails (mail, userPrincipalName or
        proxyAddresses, so the long and short email forms both work).

        Return a dict with 'username', 'email', 'name', 'phone',
        'department' and 'title', or None if no account matches.
        """
        if not app.use_ldap:
            raise Exception("LDAP authentication is not configured.")

        from ldap3.utils.conv import escape_filter_chars

        text = (text or '').strip()
        if not text:
            return None

        v = escape_filter_chars(text)
        if '@' in text:
            match = f'(|(mail={v})(userPrincipalName={v})(proxyAddresses=smtp:{v}))'
        else:
            match = f'(sAMAccountName={v})'

        with app.ldap_manager.connection as conn:
            conn.search(
                search_base=app.config['LDAP_BASE_DN'],
                search_filter=f'(&(objectClass=person){match})',
                attributes=['sAMAccountName', 'mail', 'displayName',
                            'givenName', 'sn', 'telephoneNumber',
                            'department', 'title'])
            entries = [e.entry_attributes_as_dict for e in conn.entries]

        if not entries:
            return None
        if len(entries) > 1:
            raise Exception(f"More than one LDAP account matches '{text}'.")

        def _value(key):
            values = entries[0].get(key) or []
            return str(values[0]).strip() if values else ''

        first, last = _value('givenName'), _value('sn')
        return {
            'username': _value('sAMAccountName'),
            'email': _value('mail'),
            'name': f'{first} {last}'.strip() or _value('displayName'),
            'phone': _value('telephoneNumber'),
            'department': _value('department'),
            'title': _value('title')
        }

    app.jinja_env.globals.update(url_for_content=url_for_content,
                                 url_for_static=url_for_static)
    app.jinja_env.add_extension('jinja2.ext.do')
    app.jinja_env.filters['basename'] = basename

    app.jinja_env.filters['pretty_date'] = pretty_date
    app.jinja_env.filters['pretty_quarter'] = pretty_quarter
    app.jinja_env.filters['shortname'] = shortname
    app.jinja_env.filters['pairname'] = pairname
    app.jinja_env.filters['pretty_size'] = Pretty.size
    app.jinja_env.filters['isoformat'] = datetime_to_isoformat

    from emhub.data.data_manager import DataManager
    app.user = flask_login.current_user

    from .data.content import dc
    app.dc = dc

    # Allow to define extra content in the instance folder
    extra_content = load_module('data_content')
    if extra_content and 'register_content' in dir(extra_content):
        print(f"Extending content from: {extra_content.__file__}")
        extra_content.register_content(dc)

    app.jinja_env.filters['booking_active_today'] = app.dc.booking_active_today
    app.jinja_env.filters['booking_to_event'] = app.dc.booking_to_event
    # Report an instrument problem from a booking (dashboard, session pages)
    app.jinja_env.filters['can_report_issue'] = app.dc.can_report_issue

    app.is_devel = (os.environ.get('FLASK_ENV', None) == 'development')
    app.version = __version__
    # Instance-specific code (e.g. extra/app_setup.py) can set a suffix
    # to track its own release along with the EMhub base version
    app.version_suffix = ''

    def get_version():
        """ EMhub base version followed by the instance version suffix. """
        return app.version + (app.version_suffix or '')

    app.get_version = get_version

    login_manager = flask_login.LoginManager()
    login_manager.init_app(app)

    app.r = None

    if app.use_ldap:
        import flask_ldap3_login
        app.ldap_manager = flask_ldap3_login.LDAP3LoginManager(app)

    redis_config = os.path.join(emhub_instance_path, 'redis.conf')
    if os.path.exists(redis_config):
        # Redis defaults, used if not specified in the config file
        host, port = '127.0.0.1', 6379
        with open(redis_config) as f:
            for line in f:
                parts = line.split()
                if len(parts) < 2:
                    continue
                if parts[0] == 'bind':
                    host = parts[1]
                elif parts[0] == 'port':
                    port = int(parts[1])
        import redis
        # No socket read timeout (redis-py >= 8 defaults to 5s), the workers
        # requests block in XREADGROUP for longer (e.g. 30s) waiting for tasks
        app.r = redis.StrictRedis(host, port,
                                  encoding="utf-8", decode_responses=True,
                                  socket_connect_timeout=5,
                                  socket_timeout=None)
        try:
            app.r.ping()
        except redis.exceptions.RedisError as e:
            raise RuntimeError(
                f"Redis config file found at '{redis_config}', but could not "
                f"connect to Redis at {host}:{port}: {e}\n"
                f"Make sure the Redis server is running, e.g.:\n"
                f"    cd {emhub_instance_path} && "
                f"redis-server redis.conf --daemonize yes\n"
                f"or remove/rename '{redis_config}' to run without Redis."
            ) from None

    app.dm = DataManager(app.instance_path, user=app.user, redis=app.r)

    import markdown
    from markupsafe import Markup

    @app.template_filter('markdown')
    def markdown_filter(text):
        # 'toc': a [TOC] marker in a page renders its table of contents
        return Markup(markdown.markdown(
            text, extensions=['tables', 'fenced_code', 'toc'],
            extension_configs={'toc': {'toc_depth': '2-3'}}))

    app.jinja_env.filters['pretty_datetime'] = app.dm.local_datetime

    # Email notifications (see notifications.py), before the extensions
    # setup so they can register or change events
    app.nm = NotificationManager(app)
    register_core_events(app.nm)
    app.notify = app.nm.notify

    app.booking_cost = booking_cost
    app.get_ldap_username = get_ldap_username
    app.ldap_find_user = ldap_find_user


    extra_setup = load_module('app_setup')
    if extra_setup and 'setup_app' in dir(extra_setup):
        print(f"Extending app setup from: {extra_setup.__file__}")
        extra_setup.setup_app(app)

    emhub_logged_user = os.environ.get('EMHUB_LOGGED_USER', '').strip()

    def _resolve_logged_user(login_name):
        """Return a user matching login_name by username or email."""
        if not login_name:
            return None

        case_sensitive = app.config.get('CASE_SENSITIVE_USERNAMES', True)
        lookup_name = login_name if case_sensitive else login_name.lower()

        user = app.dm.get_user_by(username=lookup_name)
        if user is None:
            email_lookup = login_name.strip()
            if not case_sensitive:
                email_lookup = email_lookup.lower()
            user = app.dm.get_user_by(email=email_lookup)
        return user

    if emhub_logged_user:
        _logged_user_missing_warned = False

        @app.before_request
        def _login_user_from_env():
            nonlocal _logged_user_missing_warned
            user = _resolve_logged_user(emhub_logged_user)
            if user is None:
                if not _logged_user_missing_warned:
                    app.logger.warning(
                        "EMHUB_LOGGED_USER=%r does not match any user "
                        "by username or email", emhub_logged_user)
                    _logged_user_missing_warned = True
                return

            current = flask_login.current_user
            if not current.is_authenticated or current.id != user.id:
                flask_login.login_user(user)

    @login_manager.user_loader
    def load_user(user_id):
        return app.dm.get_user_by(id=int(user_id))

    @app.teardown_appcontext
    def shutdown_session(exception=None):
        app.dm.close()

    return app
