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
import re
from collections import OrderedDict
import math
import hashlib
import hmac
import secrets
import jwt

from sqlalchemy import (Column, Integer, String, JSON,
                        ForeignKey, Text, Table, Float)
from sqlalchemy.orm import relationship
from sqlalchemy_utc import UtcDateTime, utcnow
from flask_login import UserMixin
from flask import current_app as app
from werkzeug.security import generate_password_hash
from werkzeug.security import check_password_hash as werkzeug_check_password_hash


# User 'extra' keys never sent outside (see User.json)
SECRET_EXTRA_KEYS = {'reset_token'}


def check_password_hash(pwhash, password):
    """ Check the password, also accepting 'sha256$salt$hash' entries created
    with Werkzeug < 3.0 (that method was removed in Werkzeug 3.0). """
    if pwhash and pwhash.startswith('sha256$'):
        _, salt, hashval = pwhash.split('$', 2)
        h = hmac.new(salt.encode(), password.encode(), 'sha256').hexdigest()
        return hmac.compare_digest(h, hashval)
    return werkzeug_check_password_hash(pwhash, password)


def create_data_models(dm):
    """ Define the Data Models that will be used by the DataManager. """

    Base = dm.Base

    class Resource(Base):
        """ Representation of different type of Resources.
        (e.g Microscopes, other instruments or services.
        """
        __tablename__ = 'resources'

        id = Column(Integer,
                    primary_key=True)
        name = Column(String(64),
                      index=True,
                      unique=True,
                      nullable=False)

        # Possible statuses of a Resource:
        #   - pending: when then entry is created but not visible
        #   - active: it has been activated for operation
        #   - inactive: it has been closed and it becomes inactive
        status = Column(String(32), default='active')

        tags = Column(String(256),
                      nullable=False)

        image = Column(String(64),
                       nullable=False)

        color = Column(String(16),
                       nullable=False)

        # General JSON dict to store extra attributes
        extra = Column(JSON, default={})

        def json(self):
            return dm.json_from_object(self)

        def __getExtra(self, key, default):
            return self.extra.get(key, default)

        def __setExtra(self, key, value):
            extra = dict(self.extra or {})
            extra[key] = value
            self.extra = extra

        @property
        def requires_slot(self):
            """ If True, users will need to have access to an slot
            or have some exceptions via the Application.
            """
            return self.__getExtra('requires_slot', False)

        @requires_slot.setter
        def requires_slot(self, value):
            self.__setExtra('requires_slot', value)

        # Latest number of hours that a booking can be canceled
        # for this resource (e.g until 48h for a booking on Krios)
        # If 0, means that the booking can be cancelled at any time
        @property
        def latest_cancellation(self):
            return self.__getExtra('latest_cancellation', 0)

        @latest_cancellation.setter
        def latest_cancellation(self, value):
            self.__setExtra('latest_cancellation', int(value))

        @property
        def min_booking(self):
            """ Minimum amount of hours that should be used for
            booking this resource.
            """
            return self.__getExtra('min_booking', 0)

        @min_booking.setter
        def min_booking(self, value):
            self.__setExtra('min_booking', int(value))

        @property
        def max_booking(self):
            """ Maximum amount of hours that can be used in a booking for
            booking this resource.
            """
            return self.__getExtra('max_booking', 0)

        @max_booking.setter
        def max_booking(self, value):
            self.__setExtra('max_booking', int(value))

        @property
        def is_microscope(self):
            return 'microscope' in self.tags

        @property
        def is_active(self):
            """ Return True if this instrument is "active".
            If not "active" bookings can not be made for this instrument.
            """
            return self.status == 'active'

        @property
        def requires_application(self):
            """ True if the user must be in an Application to book this resource.
            """
            return self.__getExtra('requires_application', True)

        @requires_application.setter
        def requires_application(self, value):
            self.__setExtra('requires_application', bool(value))

        @property
        def daily_cost(self):
            """ Cost of one day session using this resource.
            """
            return self.__getExtra('daily_cost', 0)

        @daily_cost.setter
        def daily_cost(self, value):
            self.__setExtra('daily_cost', int(value))

    ApplicationUser = Table('application_user', Base.metadata,
                            Column('application_id', Integer,
                                   ForeignKey('applications.id')),
                            Column('user_id', Integer,
                                   ForeignKey('users.id')))

    class User(UserMixin, Base):
        """Model for user accounts."""
        __tablename__ = 'users'
        ROLES = ['user', 'admin', 'manager', 'head', 'pi']

        STATUSES = ['pending', 'active', 'inactive']

        id = Column(Integer,
                    primary_key=True)
        username = Column(String(64),
                          index=True,
                          unique=True,
                          nullable=False)
        email = Column(String(80),
                       index=False,
                       unique=True,
                       nullable=False)

        phone = Column(String(80))

        name = Column(String(256),
                      nullable=False)

        created = Column(UtcDateTime,
                         index=False,
                         unique=False,
                         nullable=False,
                         default=utcnow())

        # Possible statuses of a User:
        #   - pending: when then account is created and pending approval
        #   - active: user is ready for operation
        #   - inactive: user is no longer active
        status = Column(String(32), default='active')

        # Default role should be: 'user'
        # more roles can defined in a json list: ['user', 'admin', 'manager', 'pi']
        roles = Column(JSON, nullable=False, default=['user'])

        password_hash = Column(String(256),
                               unique=True,
                               nullable=False)

        profile_image = Column(String(256), unique=True, nullable=True)

        # ---------------- RELATIONS ----------------------------

        # Pi and Lab_members relation
        lab_members = relationship("User", back_populates='pi')

        pi_id = Column(Integer, ForeignKey('users.id'),
                       nullable=True)
        pi = relationship("User",
                          foreign_keys=[pi_id],
                          remote_side=[id],
                          back_populates="lab_members")

        # one user to many sessions, bidirectional
        sessions = relationship('Session', back_populates="operator")

        created_applications = relationship("Application",
                                            back_populates="creator")

        # many to many relation with Application
        applications = relationship("Application",
                                    secondary=ApplicationUser,
                                    back_populates="users")

        transactions = relationship('Transaction', back_populates="user")

        #projects = relationship('Project', back_populates="user")

        # General JSON dict to store extra attributes
        extra = Column(JSON, default={})

        @staticmethod
        def create_password_hash(password):
            return generate_password_hash(password, method='pbkdf2:sha256')

        def set_password(self, password):
            """Create hashed password."""
            self.password_hash = self.create_password_hash(password)

        def check_password(self, password):
            """Check hashed password."""
            return check_password_hash(self.password_hash, password)

        @staticmethod
        def _reset_token_hash(token):
            """ Only this hash of a reset token is stored, so a copy of the
            database does not give usable reset links. """
            return hashlib.sha256(token.encode()).hexdigest()

        def get_reset_password_token(self, expires_in=None):
            """ New password reset token: valid for 'expires_in' seconds
            (config RESET_PASSWORD_EXPIRES, default 20 minutes) and replaces
            any previous one. """
            if expires_in is None:
                expires_in = int(app.config.get('RESET_PASSWORD_EXPIRES', 1200))
            token = jwt.encode(
                {'reset_password': self.id,
                 'exp': dm.now() + dt.timedelta(seconds=expires_in),
                 # Random part: every token is new, also within one second
                 'nonce': secrets.token_urlsafe(16)},
                app.config['SECRET_KEY'], algorithm='HS256')
            self.reset_token = User._reset_token_hash(token)

            return token

        @staticmethod
        def verify_reset_password_token(token):
            """ User of a valid reset token, or None. The token stays valid:
            only setting the new password uses it (see clear_reset_token),
            so opening the link (e.g. by an email link scanner) does not.
            Only active accounts: a deactivated account keeps its password
            (it can not be changed before the account is active again). """
            try:
                user_id = jwt.decode(token, app.config['SECRET_KEY'],
                                algorithms=['HS256'])['reset_password']
            except Exception:
                return None
            user = User.query.get(user_id)

            if (user is None or not user.is_active or not user.reset_token
                    or not hmac.compare_digest(user.reset_token,
                                               User._reset_token_hash(token))):
                return None
            return user

        def clear_reset_token(self):
            """ The reset token is used: it can not be used again. """
            self.reset_token = None

        def __repr__(self):
            return '<User {}>'.format(self.username)

        def json(self):
            # Never send the password hash or a pending password reset
            # token outside (anyone holding the token can set the password)
            d = dm.json_from_object(self)
            d.pop('password_hash', None)
            if isinstance(d.get('extra'), dict):
                d['extra'] = {k: v for k, v in d['extra'].items()
                              if k not in SECRET_EXTRA_KEYS}
            return d

        @property
        def is_developer(self):
            return 'developer' in self.roles

        @property
        def is_admin(self):
            return 'admin' in self.roles or self.is_developer

        @property
        def is_manager(self):
            return 'manager' in self.roles or self.is_admin or self.is_head

        @property
        def is_head(self):
            return 'head' in self.roles

        def is_staff(self, unit=None):
            role = f'staff-{unit}'
            return self.is_manager if unit is None else role in self.roles

        @property
        def staff_unit(self):
            for r in self.roles:
                if r.startswith('staff-'):
                    return r.replace('staff-', '')
            return None

        @property
        def is_pi(self):
            return 'pi' in self.roles

        @property
        def is_independent(self):
            """ Independent on at least one instrument. Independence is
            set per instrument (extra 'independent_resources'), there is
            no global 'independent' role anymore. """
            return bool(self.independent_resources)

        @property
        def is_application_manager(self):
            return len(self.created_applications) > 0

        @property
        def is_active(self):
            return self.status == 'active'

        @property
        def rolesmap(self):
            return {role: role in self.roles
                    for role in dm.USER_ROLES}

        def get_pi(self):
            """ Return the PI of this user. PI are consider PI of themselves.
            """
            return self if self.is_pi else self.pi

        def same_pi(self, other):
            """ Return if the same pi. """
            return other is not None and self.get_pi() == other.get_pi()

        def get_applications(self, status='active'):
            """ Return the applications of this user. """
            applications = []
            pi = self.get_pi()
            if pi is not None:
                applications = list(pi.created_applications)
                for a in pi.applications:
                    if a not in applications:
                        applications.append(a)
                #applications.extend(pi.applications)

            def _filter(a):
                return status == 'all' or a.status == status

            return [a for a in applications if _filter(a)]

        def has_application(self, applicationCode):
            """ Return True if the user has the given application. """
            return any(a.code == applicationCode
                       for a in self.get_applications(status='all'))

        def has_any_role(self, roles):
            """ Return True if the user has any role from the roles list
            or if it is empty. (this method will be used for permissions)
            """
            return not roles or any(r in self.roles for r in roles)

        def get_lab_members(self, onlyActive=True):
            """ Return lab members, filtering or not by active status. """
            if onlyActive:
                return [u for u in self.lab_members if u.is_active]
            else:
                return self.lab_members

        def can_book_resource(self, resource):
            """ Return  True if the user can book a given resource without
            an  explicit SLOT for it. """
            if self.is_manager or not resource.requires_slot:
                return True

            apps = self.get_applications()

            # If the user is not manager and the resource requires slot,
            # let's check if there is any application that allows the user
            # to book without a given SLOT
            return any(a.no_slot(resource.id) for a in apps)

        def can_book_slot(self, booking_slot):
            """ Return True if the user can book in the given SLOT. """
            return booking_slot.allows_user_in_slot(self)

        def can_edit_project(self, p):
            """ Return True if this user can edit a project. """
            u = p.user
            return (self.is_manager or
                    p.user_can_edit and
                    (self == u or self == u.get_pi() or
                     str(self.id) in p.collaborators_ids))

        def can_delete_project(self, p):
            """ Return True if this user can delete a project. """
            u = p.creation_user
            return self.is_manager or self == u or self == u.get_pi()

        def __getExtra(self, key, default):
            return self.extra.get(key, default)

        def __setExtra(self, key, value):
            extra = dict(self.extra)
            extra[key] = value
            self.extra = extra

        @property
        def auth_local(self):
            """ Use local authentication despite global configuration for
            authentication. For example, LDAP can be set globally as the authentication
            method, but we could set auth_local for some specific users.
            """
            return self.__getExtra('auth_local', False)

        @auth_local.setter
        def auth_local(self, value):
            self.__setExtra('auth_local', value)

        @property
        def reset_token(self):
            """ Reset password token. """
            return self.__getExtra('reset_token', None)

        @reset_token.setter
        def reset_token(self, value):
            self.__setExtra('reset_token', value)

        @property
        def invoice(self):
            """ Property for invoice reference and address. """
            return self.__getExtra('invoice', {'reference': '', 'address': ''})

        @invoice.setter
        def invoice(self, value):
            self.__setExtra('invoice', value)

        @property
        def university(self):
            """ Property for university. """
            return self.__getExtra('university', '')

        @university.setter
        def university(self, value):
            self.__setExtra('university', value)

        @property
        def independent_resources(self):
            """ Property for independent resources. """
            return self.__getExtra('independent_resources', [])

        @independent_resources.setter
        def independent_resources(self, value):
            self.__setExtra('independent_resources', value)

        @property
        def restricted_resources(self):
            """ Instruments (resource ids) that this user is restricted to
            book. Empty means no restriction. """
            return self.__getExtra('restricted_resources', [])

        @restricted_resources.setter
        def restricted_resources(self, value):
            self.__setExtra('restricted_resources', value)

        def can_book_resource(self, resource_id):
            """ False if the user is restricted to other instruments. """
            restricted = self.restricted_resources
            return not restricted or resource_id in restricted

        def is_independent_for(self, resource_id):
            """ Return True if the user is independent for the given resource
            (listed in the user's 'independent_resources'). """
            return resource_id in self.independent_resources

    class Template(Base):
        """ Classes used as template to create Applications.
        Template instances that are 'active' will allow to
        create new applications from it. Otherwise, templates can be
        closed and will not be visible when creating a new application. """
        __tablename__ = 'templates'

        id = Column(Integer,
                    primary_key=True)

        # Possible statuses of a Template:
        #   - preparation: when it has been created and it under preparation
        #   - active: it has been activated for operation
        #   - closed: it has been closed and it becomes inactive
        status = Column(String(32), default='preparation')

        title = Column(String(256), nullable=False)

        description = Column(Text, nullable=True)

        # This will be data in json form to describe extra parameters defined
        # in this template for all the Applications created from this.
        form_schema = Column(JSON, nullable=True)

        applications = relationship("Application", back_populates='template')

        # General JSON dict to store extra attributes
        extra = Column(JSON, default={})

        def __getExtra(self, key, default):
            return self.extra.get(key, default)

        def __setExtra(self, key, value):
            extra = dict(self.extra)
            extra[key] = value
            self.extra = extra

        @property
        def code_prefix(self):
            """ Prefix for numbering Application Codes
            (e.g CEM, EXT, etc)
            """
            return  self.__getExtra('code_prefix', [])

        @code_prefix.setter
        def codes(self, value):
            self.__setExtra('code_prefix', value)

        def json(self):
            return dm.json_from_object(self)

    class Application(Base):
        """
        Application that applies for access to the facility.
        Usually many principal investigators are associated to a project.
        """
        __tablename__ = 'applications'

        id = Column(Integer,
                    primary_key=True)

        code = Column(String(32),
                      nullable=False,
                      unique=True)

        created = Column(UtcDateTime,
                         index=False,
                         unique=False,
                         nullable=False,
                         default=utcnow())

        alias = Column(String(32))

        # Possible statuses of an Application:
        #   - preparation: when it has been created and it under preparation
        #   - review: the application has been submitted for review
        #   - rejected: if for some reason the application is rejected
        #   - accepted: the application has been accepted after evaluation
        #   - active: it has been activated for operation
        #   - closed: it has been closed and it becomes inactive
        STATUSES = ['preparation', 'review', 'accepted', 'active', 'closed']
        status = Column(String(32), default='preparation')

        title = Column(String(256),
                       nullable=False)

        description = Column(Text,
                             nullable=True)

        invoice_reference = Column(String(256),
                                   nullable=False)

        invoice_address = Column(Text,
                                 nullable=True)

        DEFAULT_ALLOCATION = {'quota': {'krios': 0, 'talos': 0},
                              'noslot': []}
        # This is the maximum amount of days allocated per type of resource
        # {'krios': 20} means that this application can book max to 20 days
        # for any resource with tag 'krios' (i.e Titan Krios scopes)
        resource_allocation = Column(JSON, default=DEFAULT_ALLOCATION)

        # ID of the user that created the Application, it should be a PI
        creator_id = Column(Integer, ForeignKey('users.id'), nullable=False)
        creator = relationship("User", foreign_keys=[creator_id],
                               back_populates="created_applications")

        users = relationship("User",
                             secondary=ApplicationUser,
                             back_populates="applications")

        bookings = relationship("Booking",
                                back_populates="application")

        # Link to the template used to create the form
        template_id = Column(Integer, ForeignKey('templates.id'), nullable=False)
        template = relationship("Template", foreign_keys=[template_id],
                                back_populates="applications")

        # General JSON dict to store extra attributes
        extra = Column(JSON, default={})

        def __repr__(self):
            return '<Application code=%s, alias=%s>' % (self.code, self.alias)

        def __getExtra(self, key, default):
            return self.extra.get(key, default)

        def __setExtra(self, key, value):
            extra = dict(self.extra)
            extra[key] = value
            self.extra = extra

        @property
        def confidential(self):
            """ Return extra costs associated with this Booking
            """
            return self.__getExtra('confidential', False)

        @confidential.setter
        def confidential(self, value):
            self.__setExtra('confidential', value)

        @property
        def access_list(self):
            """ Return a list of IDs with managers that
            can access this application. """
            return [ad['user_id'] for ad in self.__getExtra('access', [])]

        def allows_access(self, user):
            """ Return True if this user has access to the application. """
            if self.creator_id == user.id or user.is_admin:
                return True

            if user.is_manager:
                return not self.confidential or user.id in self.access_list

            user_apps = user.get_applications(status='all')
            return any(self.id == a.id for a in user_apps)

        def json(self):
            json = dm.json_from_object(self)
            json['pi_list'] = [pi.id for pi in self.pi_list]
            return json

        @property
        def is_active(self):
            return self.status == 'active'

        def get_quota(self, key):
            """ Return the quota (in days) for this application.

            Args:
                key: the key representing either a resource id or a tag (e.g 1 or 'krios')

            Return:
                the number of days that this application can use a resource or a groups
                resources with the same tag. It will return None if there is no quota for
                such resource.
            """
            return self.resource_allocation['quota'].get(key, None)

        def no_slot(self, resourceKey):
            """ Return True if this application is not forced to create bookings within
            a given slot for certain resource.

            For example, some applications might be required to book Krios1 only on specific
            slots, while others will be able to book in free days.
            """
            return resourceKey in self.resource_allocation['noslot']

        @property
        def pi_list(self):
            """ Return the list of PI. """
            # Since we are importing data now from the Portal, some application
            # have the creator of the application as one of the users, so we want
            # to avoid duplicated entries
            pi_list = []

            # Applications can also be created by facility staff, so only if the
            # creator is a pi we reported in the "pi_list"
            if self.creator is not None and self.creator.is_pi:
                pi_list.append(self.creator)

            for u in self.users:
                if u.id != self.creator.id:
                    pi_list.append(u)
            return pi_list

        @property
        def representative(self):
            rep_id = self.representative_id
            return dm.get_user_by(id=rep_id) if rep_id else None

        @property
        def representative_id(self):
            """ Return extra costs associated with this Booking
            """
            return self.__getExtra('representative_id', None)

    class Booking(Base):
        """ Data Model for bookings in the system, mapped to table ``bookings``.

        Attributes:
             id (int): Unique identifier.
             title (str): Title of the booking.
             description (str): Description of the booking (Optional).
             start (datetime): Starting date/time of the booking.
             end (datetime): Ending date/time of the booking.
             type (str): Type of the booking.
                Possible values: ``booking``, ``slot``, ``downtime``, ``maintenance`` or ``special``
             slot_auth (dict): JSON field storing slot authorization. This field
                only make sense when booking type is ``slot``. The dict has the two
                keys and a list of authorizations::

                    {'applications': [], 'users': []}
             repeat_id (str): Unique id representing a group of 'repeating' events.
                This ``id`` is used for modifying all events in the group.
             resource_id (int): Id of the `Resource` of this booking.
        """
        __tablename__ = 'bookings'

        TYPES = ['booking', 'slot', 'downtime', 'maintenance', 'repair',
                 'cryo-cycle', 'training', 'special']

        MAINTENANCE_LIST = ['cycle', 'installation', 'maintenance', 'afis', 'repair']
        DEVELOPMENT_LIST = ['method', 'research', 'test', 'mikroed', 'microed', 'devel']

        id = Column(Integer, primary_key=True)

        title = Column(String(256), nullable=False)

        start = Column(UtcDateTime, nullable=False)

        end = Column(UtcDateTime, nullable=False)

        # booking, slot, downtime or maintenance
        type = Column(String(16), nullable=False)

        # slot authorization, who can book within this slot
        slot_auth = Column(JSON, default={'applications': [], 'users': []})

        description = Column(Text, nullable=True)

        repeat_id = Column(String(256), nullable=True)

        repeat_value = Column(String(32), nullable=False, default='no')

        resource_id = Column(Integer, ForeignKey('resources.id'))
        resource = relationship("Resource")

        # This is reference to the user that created the Booking
        creator_id = Column(Integer, ForeignKey('users.id'),
                            nullable=False)
        creator = relationship("User", foreign_keys=[creator_id])

        # And this is the user that "owns" the Booking
        owner_id = Column(Integer, ForeignKey('users.id'),
                          nullable=False)
        owner = relationship("User", foreign_keys=[owner_id])

        # And this is the user that "owns" the Booking
        operator_id = Column(Integer, ForeignKey('users.id'),
                          nullable=True)
        operator = relationship("User", foreign_keys=[operator_id])

        # Related to the Owner, we also keep the Application to which
        # this booking is associated
        application_id = Column(Integer, ForeignKey('applications.id'),
                                nullable=True)
        application = relationship("Application",
                                   back_populates="bookings")

        # Project Id that this Booking is associated
        project_id = Column(Integer, ForeignKey('projects.id'),
                            nullable=True)
        project = relationship("Project", back_populates="bookings")

        session = relationship("Session", back_populates="booking")

        # Experiment description
        experiment = Column(JSON, nullable=True)

        # General JSON dict to store extra attributes
        extra = Column(JSON, default={})

        @property
        def duration(self):
            """ Duration of this booking.

            Returns:
                timedelta: end - start
            """
            return self.end - self.start

        @property
        def days(self):
            """ Count how many days these bookings spans.
            (It is not strictly necessary the total amount of time in
            units of 24h.
            """
            td = self.end.date() - self.start.date() + dt.timedelta(days=1)
            return td.days

        @property
        def hours(self):
            """ Calculate the number of hours of this booking. """
            td = self.end - self.start
            return td.days * 24 + math.ceil(td.seconds / 3600)

        def units(self, hours=24):
            """ Get number of 'invoiceable units' """
            return math.ceil(self.hours / hours)

        @property
        def is_booking(self):
            """ Returns True if ``type=='booking'``. """
            return self.type == 'booking'

        @property
        def is_slot(self):
            """ Returns True if ``type=='slot'``. """
            return self.type == 'slot'

        @property
        def total_size(self):
            """ Compute all the data size of sessions related to this booking. """
            return sum(s.total_size for s in self.session)

        @property
        def total_images(self):
            return sum(s.images for s in self.session)

        def __repr__(self):
            def _timestr(dt):
                return dt.strftime('%Y/%m/%d ')

            return ('<Booking: %s, %s, dates: %s - %s>'
                    % (self.resource.name, self.owner.name,
                       self.start, self.end))

        def __getExtra(self, key, default):
            # Old bookings might have been stored with extra = null
            return (self.extra or {}).get(key, default)

        def __setExtra(self, key, value):
            extra = dict(self.extra or {})
            extra[key] = value
            self.extra = extra

        @property
        def costs(self):
            """ Extra costs associated with this Booking. """
            return  self.__getExtra('costs', [])

        @costs.setter
        def costs(self, value):
            self.__setExtra('costs', value)

        @property
        def total_cost(self):
            """ All costs associated with this Booking. """
            cost = self.days * self.resource.daily_cost
            for _, _, c in self.costs:
                try:
                    cost += int(c)
                except:
                    pass
            return cost

        def json(self):
            return dm.json_from_object(self)

        def allows_user_in_slot(self, user):
            """ Return True if a given user is allowed to book in this Slot.
            """
            if not self.is_slot:
                return False

            if user.is_manager:
                return True

            allowedUsers = self.slot_auth.get('users', [])
            allowedApps = self.slot_auth.get('applications', [])

            return (user.id in allowedUsers or 'any' in allowedApps or
                    any(a.code in allowedApps for a in user.get_applications()))

        def application_in_slot(self, application):
            """ Return True if this booking is slot and the application
            is within the authorized applications.

            Args:
                application: `Application` to check if it is in this slot
            """
            if not self.is_slot:
                return False

            return application.code in self.slot_auth.get('applications', [])

        def overlap(self, b, strict=False):
            """ Check overlap with another booking.
            Bookings with same ID are not reported as overlap.

            Args:
                b: the other booking to check for the overlap.
                strict: if True, bookings starting/ending at the same time
                    will be reported as overlap. This is not desired in some
                    cases when a booking starts at the same time the other one
                    is ending.
            """
            if self.id == b.id:
                return False

            s, e = self.start, self.end
            if strict:
                return s <= b.end and b.start <= e
            else:
                return s < b.end and b.start < e

        def inside_slot(self, b):
            """ Check if the current booking is contained inside another
            booking that is a Slot.
            """
            s, e = b.start, b.end
            return self.id != b.id and (s <= self.start <= e and s <= self.end <= e)


    class Session(Base):
        """Model for sessions."""
        __tablename__ = 'sessions'

        id = Column(Integer,
                    primary_key=True)

        name = Column(String(256),
                      nullable=False)

        start = Column(UtcDateTime)

        end = Column(UtcDateTime)

        # Possible statuses of a Session:
        #   - pending (stored in db, but data folders not created)
        #   - created (data folders created, but no processing reported)
        # TODO: review if the following states make sense, we might want to
        # TODO: decouple the session from the associated pre-processing
        #   - running
        #   - failed
        #   - finished
        status = Column(String(32), default='created')

        data_path = Column(String(256),
                           index=False,
                           nullable=True)

        DEFAULT_ACQUISITION = {
            'voltage': None,
            'magnification': None,
            'cs': None,
            'pixel_size': None,
            'dose': None,
        }
        # Acquisition info parameters are store as a JSON string
        acquisition = Column(JSON, default=DEFAULT_ACQUISITION)

        DEFAULT_STATS = {
            'numOfMovies': 0,
            'numOfMics': 0,
            'numOfCtfs': 0,
            'numOfPtcls': 0,
            'numOfCls2D': 0,
            'ptclSizeMin': 0,
            'ptclSizeMax': 0,
        }

        # Acquisition info parameters are store as a JSON string
        stats = Column(JSON, default=DEFAULT_STATS)

        # Resource (usually microscope) that was used in this session
        # This should be the same resource as the booking, when it is not None
        resource_id = Column(Integer, ForeignKey('resources.id'))
        resource = relationship("Resource")

        # Booking that this Session is related (optional)
        booking_id = Column(Integer, ForeignKey('bookings.id'),
                            nullable=True)
        booking = relationship("Booking", back_populates="session")

        # User that was or is in charge of the session
        # It might be one of the facility staff or an independent user
        operator_id = Column(Integer, ForeignKey('users.id'), nullable=False)
        operator = relationship("User", back_populates="sessions")

        # General JSON dict to store extra attributes
        extra = Column(JSON, default={})

        class Cost:
            def __init__(self, id, date, comment, amount):
                self.id = id
                self.date = date
                self.comment = comment
                self.amount = amount

        @property
        def costs(self):
            return [self.Cost(i, dt.datetime.utcnow(), "Cost number %d" % i, i * 100)
                    for i in range(1, 4)]

        def __repr__(self):
            return '<Session {}>'.format(self.name)

        def __getExtra(self, key, default):
            return self.extra.get(key, default)

        def __setExtra(self, key, value):
            extra = dict(self.extra or {})
            extra[key] = value
            self.extra = extra

        @property
        def is_active(self):
            return self.status == 'active'

        @property
        def is_code_counted(self):
            return re.match("[a-z]{3}[0-9]{5}", self.name) is not None

        @property
        def actions(self):
            """ True if the user of the project can edit it (add/modify/delete notes)
            """
            return self.__getExtra('actions', [])

        @actions.setter
        def actions(self, actions):
            self.__setExtra('actions', actions)

        @property
        def files(self):
            return self.__getExtra('raw', {}).get('files', {})

        @property
        def total_files(self):
            return sum(fi['count'] for fi in self.files.values())

        @property
        def total_size(self):
            return sum(fi['size'] for fi in self.files.values())

        @property
        def total_movies(self):
            return self.__getExtra('raw', {}).get('movies', 0)

        @property
        def owner_id(self):
            """ Session owner: extra['owner_id'] (set when the session is
            created, e.g. a lab member creating it from another member's
            booking) or the booking owner (older sessions). """
            if oid := int(self.__getExtra('owner_id', 0) or 0):
                return oid
            return self.booking.owner_id if self.booking else None

        @property
        def owner(self):
            if oid := int(self.__getExtra('owner_id', 0) or 0):
                if u := dm.get_user_by(id=oid):
                    return u
            return self.booking.owner if self.booking else None

        @property
        def sample_id(self):
            """ Id of the 'sample' entry (of the session project). """
            return int(self.__getExtra('sample_id', 0) or 0)

        @property
        def sample(self):
            sid = self.sample_id
            return dm.get_entry_by(id=sid) if sid else None

        @property
        def project_id(self):
            """ Get the project based on project_id or the booking's project. """
            return self.__getExtra('project_id', 0)

        @project_id.setter
        def project_id(self, project_id):
            self.__setExtra('project_id', project_id)

        @property
        def project(self):
            """ Get the project based on project_id or the booking's project. """
            pid = self.project_id
            # 0 or empty means no project (skip the query, it finds nothing)
            p = dm.get_project_by(id=pid) if pid not in (None, 0, '0', '') else None
            return p or (self.booking.project if self.booking else None)

        @property
        def raw(self):
            if 'raw' not in self.extra:
                self.__setExtra('raw', {})
            return self.__getExtra('raw')

        @property
        def otf(self):
            if 'otf' not in self.extra:
                self.__setExtra('otf', {})
            return self.__getExtra('otf')

        @property
        def images(self):
            raw = self.extra.get('raw', {})
            return raw.get('movies', 0)

        @property
        def size(self):
            raw = self.extra.get('raw', {})
            return raw.get('size', 0)

        @property
        def otf(self):
            otf = self.__getExtra('otf', {})
            if not isinstance(otf, dict):
                otf = {}
            return otf

        @property
        def otf_status(self):
            return self.otf.get('status', '')

        @property
        def otf_path(self):
            return self.otf.get('path', '')

        @property
        def shortname(self):
            n = self.name
            return n if ':' not in n else n.split(':')[1]

        def json(self):
            json = dm.json_from_object(self)
            json['owner_id'] = self.owner_id or 'None'
            return json

    class Form(Base):
        """ Class to store Forms definitions. """
        __tablename__ = 'forms'

        id = Column(Integer,
                    primary_key=True)

        name = Column(String(256),
                      unique=True,
                      nullable=False)

        # Form sections and params definition
        definition = Column(JSON, default={})

        def json(self):
            return dm.json_from_object(self)

    class InvoicePeriod(Base):
        """ Period for which invoices will be generated. """
        __tablename__ = 'invoice_periods'

        id = Column(Integer,
                    primary_key=True)

        start = Column(UtcDateTime,
                       nullable=False)

        end = Column(UtcDateTime,
                     nullable=False)

        # Possible statuses of an InvoicePeriod:
        #   - created
        #   - active
        #   - closed
        status = Column(String(32), default='active')

        # General JSON dict to store extra attributes
        extra = Column(JSON, default={})

        def __getExtra(self, key, default):
            return self.extra.get(key, default)

        def __setExtra(self, key, value):
            extra = dict(self.extra)
            extra[key] = value
            self.extra = extra

        def json(self):
            return dm.json_from_object(self)

    class Transaction(Base):
        """ Financial transactions. """
        __tablename__ = 'transactions'

        id = Column(Integer,
                    primary_key=True)

        date = Column(UtcDateTime,
                      nullable=False)

        amount  = Column(Float, default=0)

        comment = Column(String(256))

        # General JSON dict to store extra attributes
        extra = Column(JSON, default={})

        # User to which this Transaction is associated with
        # Usually it is a PI and the transaction is related to invoices
        user_id = Column(Integer, ForeignKey('users.id'), nullable=False)
        user = relationship("User", back_populates="transactions")

        def __getExtra(self, key, default):
            return self.extra.get(key, default)

        def __setExtra(self, key, value):
            extra = dict(self.extra)
            extra[key] = value
            self.extra = extra

        def json(self):
            return dm.json_from_object(self)

    class Project(Base):
        """ Project entity to group shipments, grids preparation,
         data collections and data processing.
         """
        __tablename__ = 'projects'

        id = Column(Integer, primary_key=True)

        date = Column(UtcDateTime, nullable=False)

        STATUS = ['active', 'inactive']
        # Possible statuses of a Project:
        #   - active: default state when created
        #   - inactive: it has been closed, and it becomes inactive
        status = Column(String(32), default='active')

        title = Column(String(256), nullable=False)

        description = Column(Text, nullable=True)

        # User to which this Project is associated with
        # The PI of this project is inferred
        user_id = Column(Integer, ForeignKey('users.id'), nullable=False)
        user = relationship("User", #back_populates= "projects",
                            foreign_keys=[user_id])

        # Last date (date and user)
        creation_date = Column(UtcDateTime, nullable=False)

        # Usually it will be facility staff that will update this
        creation_user_id = Column(Integer, ForeignKey('users.id'),
                                     nullable=False)
        creation_user = relationship("User",
                                     foreign_keys=[creation_user_id])

        # Last date (date and user)
        last_update_date = Column(UtcDateTime, nullable=False)

        # Usually it will be facility staff that will update this
        last_update_user_id = Column(Integer, ForeignKey('users.id'),
                                     nullable=False)
        last_update_user = relationship("User",
                                        foreign_keys=[last_update_user_id])

        # General JSON dict to store extra attributes
        extra = Column(JSON, default={})

        entries = relationship('Entry', back_populates='project')

        bookings = relationship('Booking', back_populates='project')

        def __getExtra(self, key, default):
            return self.extra.get(key, default)

        def __setExtra(self, key, value):
            extra = dict(self.extra or {})
            extra[key] = value
            self.extra = extra

        @property
        def is_active(self):
            return self.status == 'active'

        @property
        def user_can_edit(self):
            """ True if the user of the project can edit it (add/modify/delete notes)
            """
            return self.__getExtra('user_can_edit', False)

        @user_can_edit.setter
        def user_can_edit(self, value):
            self.__setExtra('user_can_edit', value)

        @property
        def is_confidential(self):
            """ True if this project is confidential and its information sensitive.
            Some of the project info will not be available to all users.
            """
            return self.__getExtra('is_confidential', False)

        @is_confidential.setter
        def is_confidential(self, value):
            self.__setExtra('is_confidential', value)

        @property
        def collaborators_ids(self):
            """ True if the user of the project can edit it (add/modify/delete notes)
            """
            return self.__getExtra('collaborators_ids', [])

        @collaborators_ids.setter
        def collaborators_ids(self, value):
            self.__setExtra('collaborators_ids', value)

        def json(self):
            return dm.json_from_object(self)

    class Entry(Base):
        """ Entry related to a given project.
         """
        __tablename__ = 'entries'

        id = Column(Integer, primary_key=True)

        date = Column(UtcDateTime, nullable=False)

        type = Column(String(16), nullable=False)

        title = Column(String(256), nullable=False)

        description = Column(Text, nullable=True)

        # User to which this Project is associated with
        # The PI of this project
        project_id = Column(Integer, ForeignKey('projects.id'), nullable=False)
        project = relationship("Project", back_populates="entries")

        # Last date (date and user)
        creation_date = Column(UtcDateTime, nullable=False)

        # Usually it will be facility staff that will update this
        creation_user_id = Column(Integer, ForeignKey('users.id'),
                                     nullable=False)
        creation_user = relationship("User",
                                        foreign_keys=[creation_user_id])

        # Last date (date and user)
        last_update_date = Column(UtcDateTime, nullable=False)

        # Usually it will be facility staff that will update this
        last_update_user_id = Column(Integer, ForeignKey('users.id'),
                                     nullable=False)
        last_update_user = relationship("User",
                                        foreign_keys=[last_update_user_id])

        # General JSON dict to store extra attributes
        extra = Column(JSON, default={})

        def __getExtra(self, key, default):
            return self.extra.get(key, default)

        def __setExtra(self, key, value):
            extra = dict(self.extra or {})
            extra[key] = value
            self.extra = extra

        def json(self):
            return dm.json_from_object(self)

    class Puck(Base):
        """ Puck entity for Grids Storage table.
        """
        __tablename__ = 'pucks'

        id = Column(Integer,
                    primary_key=True)

        code = Column(String(64), unique=True, index=True)

        label = Column(String(64),
                      unique=True,
                      nullable=False)

        color = Column(String(16))

        # Locations properties
        dewar = Column(Integer)
        cane = Column(Integer)
        position = Column(Integer)

        # General JSON dict to store extra attributes
        extra = Column(JSON, default={})

        def json(self):
            return dm.json_from_object(self)

        def __getExtra(self, key, default):
            return self.extra.get(key, default)

        def __setExtra(self, key, value):
            extra = dict(self.extra or {})
            extra[key] = value
            self.extra = extra

        def max_gridboxes(self):
            """ Return the maximum number of gridboxes inside this puck. """
            return self.__getExtra('max_gridboxes', 12)

        def set_max_gridboxes(self, max_gridboxes):
            self.__setExtra('max_gridboxes', max_gridboxes)

        def gridboxes(self):
            """ Return a dictionary of the used positions inside this puck. """
            return self.__getExtra('gridboxes', {})

        def _gridbox_key(self, position):
            return int(position)

        def get_gridbox(self, position):
            gridboxes = self.gridboxes()
            key = self._gridbox_key(position)
            gb = gridboxes.get(key, gridboxes.get(str(key)))
            if gb is not None:
                gb = dict(gb)
                gb['label'] = gb.get('sample', 'No-sample')

            return gb

        def set_gridbox(self, position, gridbox):
            gridboxes = dict(self.gridboxes())
            key = self._gridbox_key(position)
            gridboxes[key] = gridbox
            gridboxes.pop(str(key), None)
            self.__setExtra('gridboxes', gridboxes)

        def delete_gridbox(self, position):
            gridboxes = dict(self.gridboxes())
            key = self._gridbox_key(position)
            gridboxes.pop(key, None)
            gridboxes.pop(str(key), None)
            self.__setExtra('gridboxes', gridboxes)

        # Access levels that can be granted to labs (PIs), from lower to higher
        ACCESS_READ = 'read'            # only see the puck's content
        ACCESS_OCCUPANCY = 'occupancy'  # also change gridboxes occupancy
        ACCESS_EDIT = 'edit'            # also change the puck's label
        ACCESS_FULL = 'full'            # managers (not assignable)
        ACCESS_LEVELS = [ACCESS_READ, ACCESS_OCCUPANCY, ACCESS_EDIT]

        def access(self):
            """ Return a dict {pi_id: level} of labs with access to this puck. """
            return {int(k): v for k, v in self.__getExtra('access', {}).items()
                    if v in self.ACCESS_LEVELS}

        @classmethod
        def cane_roles_level(cls, cane, user):
            """ Return the access level granted by the cane (dict from
            config:dewars) to the user through its 'roles', or None.
            """
            cane = cane or {}
            roles = cane.get('roles') or []
            level = cane.get('roles_level') or cls.ACCESS_READ
            if level in cls.ACCESS_LEVELS and any(r in user.roles for r in roles):
                return level
            return None

        def get_cane(self):
            """ Return the cane dict (from config:dewars) of this puck. """
            for d in dm.get_config('dewars').get('dewars', []):
                if d['id'] == self.dewar:
                    return next((c for c in d.get('canes', [])
                                 if c['id'] == self.cane), {})
            return {}

        def get_access_level(self, user):
            """ Return the access level of the given user to this puck,
            or None if the user has no access. Managers have full access.
            Labs access is set in the puck and roles access in its cane,
            the highest level of both is returned.
            """
            if user.is_manager:
                return self.ACCESS_FULL
            pi = user.get_pi()
            levels = [None if pi is None else self.access().get(pi.id, None),
                      self.cane_roles_level(self.get_cane(), user)]
            levels = [lvl for lvl in levels if lvl in self.ACCESS_LEVELS]
            return max(levels, key=self.ACCESS_LEVELS.index, default=None)

        def _has_level(self, user, levels):
            return self.get_access_level(user) in levels + [self.ACCESS_FULL]

        def can_view(self, user):
            return self.get_access_level(user) is not None

        def can_edit_occupancy(self, user):
            return self._has_level(user, [self.ACCESS_OCCUPANCY, self.ACCESS_EDIT])

        def can_edit_label(self, user):
            return self._has_level(user, [self.ACCESS_EDIT])

        def can_manage(self, user):
            return self._has_level(user, [])

        def gridboxes_usage(self):
            return {
                'used': len(self.gridboxes()),
                'max': self.max_gridboxes(),
                'free': self.max_gridboxes() - len(self.gridboxes()),
                'percentage': round(len(self.gridboxes()) / self.max_gridboxes() * 100, 1)
            }

        # Gridbox states shown in the Pucks page (CSS classes 'pk-<state>')
        GRIDBOX_EMPTY = 'empty'
        GRIDBOX_STORED = 'stored'
        GRIDBOX_RESERVED = 'reserved'
        GRIDBOX_SHIPPING = 'shipping'

        def gridbox_status(self, position):
            """ State of a gridbox position: empty, stored, reserved or
            shipping (any other status value means stored). """
            gridbox = self.get_gridbox(position)
            if not gridbox:
                return self.GRIDBOX_EMPTY
            status = str(gridbox.get('status') or '').lower()
            if status in (self.GRIDBOX_RESERVED, self.GRIDBOX_SHIPPING):
                return status
            return self.GRIDBOX_STORED

        # Rows of gridboxes in the physical puck, numbered left to right
        # and top to bottom
        MAP_LAYOUT = [2, 3, 4, 3]
        # Notches in the puck rim, between these pairs of gridboxes
        MAP_NOTCHES = [(2, 5), (5, 9), (1, 3), (3, 6), (10, 11), (11, 12)]

        def map_layout(self):
            """ Geometry of the puck map, in % of the puck diameter.

            Gridboxes are packed in hexagonal rows (MAP_LAYOUT) with the
            same gap between them and to the rim. Returns a dict with
            'slots' (position, left, top, size) and 'notches' (left, top,
            size) of the circles to draw.
            """
            R, gap = 50.0, 50.0 * 8 / 141  # 8 px gap in a 282 px puck
            # The farthest centre is 1.531 c away (c: centre to centre step)
            c = (R - gap / 2) / (1.531 + 0.5)
            r = (c - gap) / 2
            v = c * math.sqrt(3) / 2
            dy = -0.14 * c  # centre the 2-3-4-3 rows vertically
            centres = []
            for row, n in enumerate(self.MAP_LAYOUT):
                for col in range(n):
                    centres.append((R + (col - (n - 1) / 2) * c,
                                    R + (row - 1.5) * v + dy))
            centres = centres[:self.max_gridboxes()]

            def _circle(x, y, radius):
                return {'left': round(x - radius, 2), 'top': round(y - radius, 2),
                        'size': round(2 * radius, 2)}

            slots = [dict(_circle(x, y, r), position=i + 1)
                     for i, (x, y) in enumerate(centres)]
            notches = []
            for a, b in self.MAP_NOTCHES:
                if b <= len(centres):
                    angles = [math.atan2(centres[i - 1][1] - R, centres[i - 1][0] - R)
                              for i in (a, b)]
                    t = math.atan2(sum(map(math.sin, angles)),
                                   sum(map(math.cos, angles)))
                    notches.append(_circle(R + R * math.cos(t),
                                           R + R * math.sin(t), r / 2))
            return {'slots': slots, 'notches': notches}

    class PuckStorage:
        """ Simple class to organize pucks access. """

        def __init__(self, pucks, user=None):
            self._config = dm.get_config('dewars', {})
            # If user is provided, it will be used to filter visible pucks
            self._user = user

            self._locDict = OrderedDict()
            self._idDict = OrderedDict()
            self._dewars = {d['id']: d for d in self._config.get('dewars', [])}
            for dewar in self._dewars.values():
                dewar['canes_dict'] = {c['id']: c for c in dewar.get('canes', [])}
            # Words used for dewars and canes in the UI (e.g. 'Rack'), from
            # the optional "labels" of config:dewars, e.g.
            # {"dewar": "Dewar", "dewars": "Dewars", "cane": "Rack", "canes": "Racks"}
            labels = self._config.get('labels') or {}
            self.dewar_word = labels.get('dewar') or 'Dewar'
            self.dewars_word = labels.get('dewars') or (self.dewar_word + 's')
            self.cane_word = labels.get('cane') or 'Cane'
            self.canes_word = labels.get('canes') or (self.cane_word + 's')

            def _locKey(p):
                return p.dewar * 10000 + p.cane * 100 + p.position

            last_dewar = 0
            last_cane = 0
            for puck in sorted(pucks, key=lambda p: _locKey(p)):
                puckJson = puck.json()
                d, c, p = loc = self.__puckLoc(puck)
                self._idDict[puck.id] = self._locDict[loc] = puck
                self.__validateLoc(d, c)

                # JMRT: 2026-05-27: removed dewar and cane registration from first puck
                #                   now it will be read from config form config:dewars
                # # Register dewar info (from first puck)
                # if d != last_dewar:
                #     dewar = dict(puck.extra.get('dewar', {}))
                #     last_dewar = dewar['id'] = d
                #     dewar['canes'] = OrderedDict()
                #     self._dewars[d] = dewar

                # if c != last_cane:
                #     cane = dict(puck.extra.get('cane', {}))
                #     last_cane = cane['id'] = c
                #     dewar['canes'][c] = cane

        def words(self):
            """ Words used for dewars and canes (singular and plural). """
            return {'dewar': self.dewar_word, 'dewars': self.dewars_word,
                    'cane': self.cane_word, 'canes': self.canes_word}

        def __validateLoc(self, d, c=None):
            if dewar := self._dewars.get(d, None):
                if c is not None and c not in dewar['canes_dict']:
                    raise ValueError(f"Cane {c} not found in dewar {d}")
            else:
                raise ValueError(f"Dewar {d} not found in config")

        def __puckLoc(self, puck):
            return puck.dewar, puck.cane, puck.position
            #return puck['dewar'], puck['cane'], puck['position']

        def __matchLoc(self, puck, loc):
            def _match(v1, v2):
                return v2 is None or v1 == v2

            pLoc = self.__puckLoc(puck)
            return all(_match(pLoc[i], loc[i]) for i in range(3))

        def pucks(self, dewar=None, cane=None, position=None):
            loc = (dewar, cane, position)

            for p in sorted(self._idDict.values(), key=lambda p: p.id):
                if self.__matchLoc(p, loc):
                    yield p

        def can_view(self, puck):
            """ Return True if the storage user can see the puck's details. """
            return self._user is None or puck.can_view(self._user)

        def visible_pucks(self, dewar=None, cane=None, position=None):
            """ Same as pucks() but only those visible for the storage user. """
            return (p for p in self.pucks(dewar, cane, position)
                    if self.can_view(p))

        def visible_dewars(self):
            """ Return dewars (with only the canes) that contain pucks visible
            for the storage user. Without user, all dewars are returned.
            """
            if self._user is None or self._user.is_manager:
                return self.dewars()

            dewars = []
            for dewar in self.dewars():
                canes = [c for c in dewar['canes']
                         if any(self.visible_pucks(dewar['id'], c['id']))]
                if canes:
                    dewars.append(dict(dewar, canes=canes))
            return dewars

        def puck_at(self, dewar, cane, position):
            """Return the puck at a cane position, or None if empty."""
            return self._locDict.get((dewar, cane, position))

        def cane_position_slots(self, dewar, cane, max_position=10):
            """Ordered slots for a cane, one entry per position (puck may be None)."""
            slots = []
            for pos in range(1, max_position + 1):
                slots.append({
                    'position': pos,
                    'puck': self.puck_at(dewar, cane, pos),
                })
            return slots

        def get_puck(self, id_or_loc):
            """ Retrieve puck by id or by location. """
            d = self._locDict if isinstance(id_or_loc, tuple) else self._idDict
            return d[id_or_loc]

        def dewars(self):
            return list(self._dewars.values())

        def get_dewar(self, d):
            self.__validateLoc(d)
            return self._dewars.get(d, None)

        def get_cane(self, d, c):
            self.__validateLoc(d, c)
            cane = self._dewars[d]['canes_dict'][c]
            return cane

        def next_cane_id(self, dewar):
            """Return a new cane id not used within the given dewar."""
            ids = [c['id'] for c in self._dewars[dewar].get('canes', [])]
            return max(ids, default=0) + 1

        def cane_id_exists(self, dewar, cane_id, exclude_id=None):
            """Return True if cane_id is already used in this dewar."""
            for c in self._dewars[dewar].get('canes', []):
                if c['id'] == cane_id and c['id'] != exclude_id:
                    return True
            return False

        def cane_gridboxes_usage(self, dewar, cane):
            """Aggregate gridbox capacity and usage for all pucks on a cane."""
            used = 0
            max_total = 0
            for puck in self.pucks(dewar, cane):
                usage = puck.gridboxes_usage()
                used += usage['used']
                max_total += usage['max']
            percentage = round(used / max_total * 100, 1) if max_total else 0
            return {
                'used': used,
                'max': max_total,
                'free': max_total - used,
                'percentage': percentage,
            }

        @staticmethod
        def location_value(dewar_id, cane_id, position):
            """Encoded location for select options (dewar|cane|position)."""
            return '%s|%s|%s' % (dewar_id, cane_id, position)

        @staticmethod
        def parse_location_value(value):
            """Return (dewar, cane, position) from encoded location value."""
            parts = str(value).split('|')
            if len(parts) != 3:
                raise ValueError('Invalid puck location: %s' % value)
            return int(parts[0]), int(parts[1]), int(parts[2])

        def _occupied_locations(self, exclude_puck_id=None):
            """Return set of (dewar, cane, position) tuples that already have a puck."""
            occupied = set()
            for puck in self._idDict.values():
                if exclude_puck_id is not None and puck.id == exclude_puck_id:
                    continue
                occupied.add(self.__puckLoc(puck))
            return occupied

        def cane_display_label(self, cane):
            """ Canes are named by the cane word and their id, e.g. 'Rack 3'
            (an old 'label' in config:dewars is ignored). """
            return '%s %s' % (self.cane_word, cane['id'])

        def next_dewar_id(self):
            """ Return a new dewar id, not used by any dewar. """
            return max(self._dewars, default=0) + 1

        def usage(self):
            """ Pucks and gridboxes used / total of the visible pucks. """
            used = total = n = 0
            for puck in self.visible_pucks():
                usage = puck.gridboxes_usage()
                used += usage['used']
                total += usage['max']
                n += 1
            return {'pucks': n, 'used': used, 'max': total,
                    'percentage': round(used / total * 100) if total else 0}

        def puck_labs(self, puck):
            """ Return [(pi, level)] of the labs with access to the puck. """
            if not hasattr(self, '_pis'):
                self._pis = {u.id: u for u in dm.get_users() if u.is_pi}
            return [(self._pis[pi_id], level)
                    for pi_id, level in puck.access().items() if pi_id in self._pis]

        def dewar_display_label(self, dewar):
            """Return configured dewar label or default '<dewar word> {id}'."""
            return dewar.get('label') or ('%s %s' % (self.dewar_word, dewar['id']))

        def location_options(self, puck_id=None, max_position=12):
            """Build select options for empty slots (and the puck's current slot)."""
            occupied = self._occupied_locations(exclude_puck_id=puck_id)
            options = []
            for dewar in self.dewars():
                d_id = dewar['id']
                dewar_label = self.dewar_display_label(dewar)
                for cane in dewar['canes']:
                    c_id = cane['id']
                    cane_label = self.cane_display_label(cane)
                    for position in range(1, max_position + 1):
                        if (d_id, c_id, position) in occupied:
                            continue
                        options.append({
                            'value': self.location_value(d_id, c_id, position),
                            'label': '%s / %s / %s' % (dewar_label, cane_label, position),
                        })
            return options

        @staticmethod
        def cane_location_value(dewar_id, cane_id):
            """Encoded cane location for select options (dewar|cane)."""
            return '%s|%s' % (dewar_id, cane_id)

        @staticmethod
        def parse_cane_location_value(value):
            """Return (dewar, cane) from encoded cane location value."""
            parts = str(value).split('|')
            if len(parts) != 2:
                raise ValueError('Invalid cane location: %s' % value)
            return int(parts[0]), int(parts[1])

        def _occupied_cane_slots(self):
            """Return set of (dewar, cane) tuples that already have a cane."""
            occupied = set()
            for dewar in self.dewars():
                d_id = dewar['id']
                for cane in dewar.get('canes', []):
                    occupied.add((d_id, cane['id']))
            return occupied

        def cane_location_options(self, dewar_id, cane_id, max_cane=12):
            """Build select options for empty cane slots (and the current slot)."""
            occupied = self._occupied_cane_slots()
            current = (dewar_id, cane_id)
            options = []
            for dewar in self.dewars():
                d_id = dewar['id']
                dewar_label = self.dewar_display_label(dewar)
                canes_dict = dewar.get('canes_dict', {})
                max_id = max([c['id'] for c in dewar.get('canes', [])] + [max_cane])
                for position in range(1, max_id + 1):
                    loc = (d_id, position)
                    if loc in occupied and loc != current:
                        continue
                    if loc == current:
                        cane = canes_dict.get(position, {'id': position})
                        cane_label = self.cane_display_label(cane)
                    else:
                        cane_label = self.cane_display_label({'id': position})
                    options.append({
                        'value': self.cane_location_value(d_id, position),
                        'label': '%s / %s' % (dewar_label, cane_label),
                    })
            return options

    dm.Form = Form
    dm.User = User
    dm.Resource = Resource
    dm.Template = Template
    dm.Application = Application
    dm.Booking = Booking
    dm.Session = Session
    dm.Transaction = Transaction
    dm.InvoicePeriod = InvoicePeriod
    dm.Project = Project
    dm.Entry = Entry
    dm.Puck = Puck
    dm.PuckStorage = PuckStorage
