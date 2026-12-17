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
REST API: files of the processing projects (listing, preview, browser).
"""

import os
import traceback

import flask
import flask_login
from flask import current_app as app, request

from emhub.data.processing import project_file_path
from emhub.utils import send_json_data
from emtools.datatypes import VOLUME
from emtools.image import Image, Thumbnail
from emtools.utils import Path, Pretty

from .common import _handle_item, api_bp
from .proc_common import _readable_file, _readable_root, get_processing_project


def _em_image_listing_fields(file_path):
    """Return optional EM image metadata fields for directory listings."""
    if not Path.isEmImage(file_path):
        return {}
    try:
        meta = Image.get_metadata(file_path)
        return meta or {}
    except Exception as e:
        app.logger.debug("Could not read EM image metadata for %s: %s",
                         file_path, e)
        return {}


def _em_image_preview_meta(file_path):
    """Return concise preview metadata for EM image files."""
    if not Path.isEmImage(file_path):
        return {}, None
    try:
        meta = Image.get_metadata(file_path)
    except Exception as e:
        app.logger.debug("Could not read EM image metadata for %s: %s",
                         file_path, e)
        return {}, None
    if not meta:
        return {}, None

    preview_meta = {}
    if meta.get('dataType'):
        preview_meta['dataType'] = meta['dataType']
    if meta.get('info'):
        preview_meta['info'] = meta['info']

    preview_kind = ('volume' if meta.get('dataType') == VOLUME
                    else 'image')
    return preview_meta, preview_kind


def _dir_listing(full_path, path, skip_hidden=False, max_entries=None):
    """ Entries of the folder full_path for the file browser (path is the
    folder path given by the browser, joined to the entry names). """
    items = []
    for fn in os.listdir(full_path):
        if skip_hidden and fn.startswith('.'):
            continue
        fn_path = os.path.join(full_path, fn)
        item = {
            'name': fn,
            'path': os.path.join(path, fn),
            'isDir': False,
            'size': 0,
            'mime': None
        }
        if os.path.exists(fn_path):
            if os.path.isdir(fn_path):
                item['isDir'] = True
            else:
                item['size'] = os.path.getsize(fn_path)
                if Path.isText(fn):
                    item['mime'] = "text"
                item.update(_em_image_listing_fields(fn_path))
        items.append(item)
        if max_entries and len(items) >= max_entries:
            break
    return items


@api_bp.route('/list_project_dir', methods=['POST'])
@flask_login.login_required
def list_project_dir():
    def _handle(**attrs):
        root = _readable_root(attrs['root'])
        path = attrs['path']
        return _dir_listing(project_file_path(root, path), path)

    return _handle_item(_handle, 'items')


def _file_preview(full_path, path):
    """ Preview of the file full_path for the file browser (path is the
    name shown). """
    s = os.stat(full_path)

    info = {
        "kind": "none",
        "mime": "text/plain",
        "meta": {
            "name": path,
            "size": Pretty.size(s.st_size),
            "modified": Pretty.modified(full_path)
        },
        "truncated": False,
        "note": "Cannot preview this file type."
    }
    try:

        if Path.isText(path):
            with open(full_path) as f:
                info.update({
                    'text': f.read(),
                    'mime': "text/plain",
                    'kind': "text"
                })
        elif Path.isImage(path) or Path.isEmImage(path):
            preview_meta, preview_kind = _em_image_preview_meta(full_path)
            info['meta'].update(preview_meta)
            info.update({
                "mime": "image/png",
                "kind": preview_kind or "image",
                "source": {
                    "sourceType": "base64",
                    "dataBase64": Thumbnail.Preview(full_path)
                }
            })
    except Exception as e:
        app.logger.error(f"Error generating preview for {full_path}: {e}")
        info.update({
            "note": "ERROR: %s" % traceback.format_exc(),
            "error": str(e)
        })

    return info


@api_bp.route('/get_file_preview', methods=['POST'])
@flask_login.login_required
def get_file_preview():
    def _handle(**attrs):
        root = _readable_root(attrs['root'])
        path = attrs['path']
        return _file_preview(project_file_path(root, path), path)

    return _handle_item(_handle, 'preview')


@api_bp.route('/get_pdf_file', methods=['GET'])
@flask_login.login_required
def get_pdf_file():
    """ PDF file of a processing project (e.g. a Relion logfile.pdf), shown
    inline by the browser (in emflow's PDF viewer dialog). A GET request,
    since it is the src of an iframe. args: root and path (relative to
    root or absolute inside the project, see project_file_path). Only PDF
    files are served. """
    root = request.args.get('root', '')
    path = request.args.get('path', '')
    try:
        if not path.lower().endswith('.pdf'):
            raise ValueError(f"Not a PDF file: {path}")
        full_path = project_file_path(_readable_root(root), path)
        if not os.path.isfile(full_path):
            raise FileNotFoundError(f"File not found: {path}")
    except Exception as e:
        return flask.Response(str(e), status=404, mimetype='text/plain')

    return flask.send_file(full_path, mimetype='application/pdf',
                           as_attachment=False, conditional=True,
                           download_name=os.path.basename(full_path))


@api_bp.route('/get_file_chunks', methods=['POST'])
@flask_login.login_required
def get_file_chunks():
    """ Read file content in chunks base on offsets for one or more files."""
    def _handle(**attrs):
        chunks = attrs['chunks']
        for ch in chunks:
            # Only files inside processing folders (any file for managers)
            ch['path'] = _readable_file(ch['path'])
            if os.path.exists(ch['path']):
                with open(ch['path']) as f:
                    f.seek(ch['offset'])
                    ch['content'] = f.read() 
                    ch['offset'] = f.tell()
            else:
                ch['content'] = "File does not exist"
                ch['offset'] = 0

        return chunks
    return _handle_item(_handle, 'chunks')    


def _project_browser_root():
    """ (root, label) of the folder browser of the new project dialog:
    EMWRAP_CONFIG['projects_root'] if it is an existing folder, else the
    home folder (of the user running EMhub, as ~ in the project paths). """
    from emwrap.base import ProcessingConfig
    if root := ProcessingConfig.get_projects_root():
        return root, 'projects_root'
    return os.path.expanduser('~'), 'Home'


@api_bp.route('/get_project_browser_root', methods=['POST'])
@flask_login.login_required
def get_project_browser_root():
    """ Root folder of the folder browser of the new tomo project dialog
    (see _project_browser_root): {root, label}. """
    def _handle(**attrs):
        root, label = _project_browser_root()
        return {'root': root, 'label': label}

    return _handle_item(_handle, 'browser')


def _project_browser_path(path):
    """ (root, label, full path, path relative to root) of a path of the
    project folder browser: relative to its root ('' is the root) or
    absolute inside it. Raise if it is outside (links are resolved). """
    root, label = _project_browser_root()
    real_root = os.path.realpath(root)
    path = str(path or '').strip()
    if '..' in path.replace('\\', '/').split('/'):
        raise Exception(f"Invalid path, '..' is not allowed: {path}")
    full = os.path.normpath(os.path.join(root, os.path.expanduser(path)))
    real = os.path.realpath(full)
    if real != real_root and not real.startswith(real_root + os.sep):
        raise Exception(f"'{path}' is outside of the browser root ({root})")
    rel = os.path.relpath(real, real_root)
    return root, label, full, '' if rel == '.' else rel


@api_bp.route('/list_project_browser_dir', methods=['POST'])
@flask_login.login_required
def list_project_browser_dir():
    """ Entries of a folder of the project folder browser (path relative to
    its root, or absolute inside it), as list_project_dir: paths relative to
    the root, plus absPath and isProject (a folder with
    default_pipeline.star). Hidden entries are skipped. """
    MAX_ENTRIES = 2000

    def _handle(**attrs):
        root, label, full, rel = _project_browser_path(attrs.get('path'))
        if not os.path.isdir(full):
            raise Exception(f"'{full}' is not a folder")
        items = _dir_listing(full, rel, skip_hidden=True,
                             max_entries=MAX_ENTRIES)
        for item in items:
            item['absPath'] = os.path.join(full, item['name'])
            item['isProject'] = item['isDir'] and os.path.exists(
                os.path.join(item['absPath'], 'default_pipeline.star'))
        items.sort(key=lambda e: (not e['isDir'], e['name'].lower()))
        return items

    return _handle_item(_handle, 'items')


@api_bp.route('/get_project_browser_preview', methods=['POST'])
@flask_login.login_required
def get_project_browser_preview():
    """ Preview of a file of the project folder browser (as
    get_file_preview), path relative to its root or absolute inside it. """
    def _handle(**attrs):
        root, label, full, rel = _project_browser_path(attrs.get('path'))
        if not os.path.isfile(full):
            raise Exception(f"'{full}' is not a file")
        return _file_preview(full, rel)

    return _handle_item(_handle, 'preview')


@api_bp.route("/get_file_info", methods=['POST'])
@flask_login.login_required
def get_file_info():
    """ Load 2d classification data. """
    kwargs = request.form.to_dict()
    project = get_processing_project(**kwargs)['project']
    file_info = project.get_file_info(kwargs['path'])
    return send_json_data(file_info)
