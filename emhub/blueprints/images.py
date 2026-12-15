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

import os
import io
import base64
from PIL import Image, ImageEnhance, ImageOps, ImageFilter

import flask
import flask_login
from flask import request
from flask import current_app as app

from emhub.utils import send_json_data
from emhub.data.processing import resolve_processing_path
from .api import get_processing_project, _readable_file
from emtools.image import Thumbnail


images_bp = flask.Blueprint('images', __name__)


@images_bp.route("/static", methods=['GET', 'POST'])
def static():
    try:
        fn = request.args['filename']
        return app.send_static_file(os.path.join('images', fn))
    except FileNotFoundError:
        flask.abort(404)


@images_bp.route("/user_profile", methods=['GET', 'POST'])
def user_profile():
    try:
        user_id = request.args['user_id']
        user = app.dm.get_user_by(id=user_id)

        if user.profile_image is None:
            return app.send_static_file(os.path.join('images', 'user-icon.png'))

        return flask.send_from_directory(app.config["USER_IMAGES"],
                                         user.profile_image)
    except FileNotFoundError:
        flask.abort(404)


@images_bp.route("/extra", methods=['GET', 'POST'])
def extra():
    """ Allow to access images in the 'extra' folder as an extension
    to the existing images in EMhub. """
    try:
        name = os.path.basename(request.args['path'])
        path = os.path.join(app.instance_path, 'extra', 'images')
        attachment = bool(int(request.args.get('attachment', 0)))
        return flask.send_from_directory(path, name, as_attachment=attachment)
    except FileNotFoundError:
        flask.abort(404)


@images_bp.route("/entry", methods=['GET', 'POST'])
@flask_login.login_required
def entry():
    """ Allow to access images in the 'extra' folder as an extension
    to the existing images in EMhub. """
    try:
        if request.is_json:
            args = request.get_json()
        elif request.form:
            args = request.form.to_dict()
        else:
            args = request.args.to_dict()

        dm = app.dm
        entry_id = int(args['entry'])
        entry = dm.get_entry_by(id=entry_id)
        path, name = os.path.split(app.dm.get_entry_path(entry, args['file']))
        attachment = bool(int(request.args.get('attachment', 0)))
        return flask.send_from_directory(path, name, as_attachment=attachment)
    except FileNotFoundError:
        flask.abort(404)


@images_bp.route("/tomo_otf_thumbnail", methods=['GET'])
@flask_login.login_required
def tomo_otf_thumbnail():
    """ Serve a tilt jpeg, or CTF fit profile json, that emwrap wrote under a
    'thumbnails' folder of a tomo_processing project.  The path comes from
    the browser, so only those files are served, and send_from_directory
    refuses anything outside the project root.  The browser caches them
    across refreshes; the dashboard adds the file's modification time to
    the URL (v=), so a file emwrap rewrites gets a new URL. """
    from emhub.data.content.dc_tomo_otf import resolve_tomo_otf_source
    rel = request.args.get('path', '')
    parts = rel.split('/')
    if (not rel.endswith(('.jpg', '_ctf.json')) or len(parts) < 2
            or parts[-2] != 'thumbnails'):
        flask.abort(404)
    # The dashboard source: a tomo_processing entry ('entry_id', or 'entry'
    # in older URLs) or a session whose OTF folder is a tomo OTF project
    args = {k: request.args[k] for k in ('entry_id', 'session_id') if request.args.get(k)}
    if not args and request.args.get('entry'):
        args['entry_id'] = request.args['entry']
    try:
        root = resolve_tomo_otf_source(app.dm, app.user, **args)['path'] if args else None
    except Exception:
        flask.abort(404)
    if not root:
        flask.abort(404)
    response = flask.send_from_directory(root, rel, max_age=3600)
    # Behind a login: the browser may cache it, shared proxies may not
    response.cache_control.public = False
    response.cache_control.private = True
    return response


@images_bp.route("/get_mic_data", methods=['POST'])
@flask_login.login_required
def get_mic_data():
    """ Load micrograph data from a given micId.
    There are two ways where to retrieve micrograph data:
    1) From a session, where info from multiple runs.
        Input: micId, sessionId
    2) From a project, where info is taken from a run.
        Input: micId, projectId, runId
    """
    kwargs = request.form.to_dict()
    micId = int(kwargs['mic_id'])
    run = get_processing_project(**kwargs)['run']
    mic = run.get_micrograph_data(micId)

    if 'coordinates' in mic:
        if not isinstance(mic['coordinates'], list):  # numpy arrays
            mic['coordinates'] = mic['coordinates'].tolist()
    else:
        mic['coordinates'] = []

    return send_json_data(mic)


@images_bp.route("/get_micrograph_gridsquare", methods=['POST'])
@flask_login.login_required
def get_micrograph_gridsquare():
    kwargs = request.form.to_dict()
    project = get_processing_project(**kwargs)['project']
    data = project.get_micrograph_gridsquare(**kwargs)
    return send_json_data(data)


@images_bp.route("/get_volume_data", methods=['POST'])
@flask_login.login_required
def get_volume_data():
    """ Load volume data from a given run and output name.
    Input: projectId, runId, volName
    """
    dm = app.dm
    kwargs = request.form.to_dict()
    volName = kwargs['volName']
    axis = kwargs.get('axis', 'z')
    run = get_processing_project(**kwargs)['run']
    vol = run.get_volume_data(volName, volume_data='slices', axis=axis)

    return send_json_data(vol)


@images_bp.route("/get_image", methods=['POST'])
@flask_login.login_required
def get_image():
    """ Load volume data from a given run and output name.
    Input: projectId, runId, volName
    """
    kwargs = request.form.to_dict()
    # Only images inside processing folders (any file for managers)
    filepath = _readable_file(kwargs['file_path'])
    max_size = int(kwargs.get('max_size', 1024))
    thumb = Thumbnail(output_format='base64', max_size=(max_size, max_size))
    image = {'src': 'data:image/%s;base64, ' + thumb.from_path(filepath)}

    return send_json_data(image)
