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

"""
REST API: invoice periods, transactions, forms, config and emails.
"""

import flask_login
from flask import current_app as app

from .common import (_handle_item, api_bp, filter_request, handle_form,
                     handle_invoice_period, handle_transaction,
                     manager_required)


@api_bp.route('/get_invoice_periods', methods=['POST'])
@flask_login.login_required
def get_invoice_periods():
    return filter_request(app.dm.get_invoice_periods)


@api_bp.route('/create_invoice_period', methods=['POST'])
@flask_login.login_required
@manager_required
def create_invoice_period():
    return handle_invoice_period(app.dm.create_invoice_period)


@api_bp.route('/update_invoice_period', methods=['POST'])
@flask_login.login_required
@manager_required
def update_invoice_period():
    return handle_invoice_period(app.dm.update_invoice_period)


@api_bp.route('/delete_invoice_period', methods=['POST'])
@flask_login.login_required
@manager_required
def delete_invoice_period():
    return handle_invoice_period(app.dm.delete_invoice_period)


@api_bp.route('/get_transactions', methods=['POST'])
@flask_login.login_required
def get_transactions():
    return filter_request(app.dm.get_transactions)


@api_bp.route('/create_transaction', methods=['POST'])
@flask_login.login_required
@manager_required
def create_transaction():
    return handle_transaction(app.dm.create_transaction)


@api_bp.route('/update_transaction', methods=['POST'])
@flask_login.login_required
@manager_required
def update_transaction():
    return handle_transaction(app.dm.update_transaction)


@api_bp.route('/delete_transaction', methods=['POST'])
@flask_login.login_required
@manager_required
def delete_transaction():
    return handle_transaction(app.dm.delete_transaction)


@api_bp.route('/get_forms', methods=['GET', 'POST'])
@flask_login.login_required
def get_forms():
    return filter_request(app.dm.get_forms)


@api_bp.route('/create_form', methods=['POST'])
@flask_login.login_required
@manager_required
def create_form():
    return handle_form(app.dm.create_form)


@api_bp.route('/update_form', methods=['POST'])
@flask_login.login_required
@manager_required
def update_form():
    return handle_form(app.dm.update_form)


@api_bp.route('/delete_form', methods=['POST'])
@flask_login.login_required
@manager_required
def delete_form():
    return handle_form(app.dm.delete_form)


@api_bp.route('/get_config', methods=['GET', 'POST'])
@flask_login.login_required
def get_config():
    def _get_config(**attrs):
        return app.dm.get_config(attrs['config'])

    return _handle_item(_get_config, 'config')


@api_bp.route('/send_email', methods=['POST'])
@flask_login.login_required
@manager_required
def send_email():
    """ Send a free-form email (e.g. from scripts), only for managers.
    It goes through the notifications backend and log. """
    def handle(**attrs):
        r = app.nm.send_mail(attrs['dst'], attrs['subject'], attrs['body'],
                             name='send_email')
        if r['status'] in ('failed', 'skipped'):
            raise Exception(f"Email not sent: {r.get('error') or r['status']}")
        return True

    return _handle_item(handle, 'result')
