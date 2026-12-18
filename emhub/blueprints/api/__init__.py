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

""" This package contains the functions of the EMhub's REST API.

The REST API allows to operate with the underlying database entities.
There are functions to create, update, delete and retrieve existing elements.

All the routes are added to the same blueprint (``api_bp``, endpoints
``api.<name>``, urls ``/api/<name>``), from one module per area. The extras
add theirs to it with ``extend_api(api_bp)``.
"""

from .common import api_bp

# Modules with the routes: importing them adds their routes to api_bp
from . import (common, users, booking, sessions, projects, admin, workers,
               notifications, proc_common, proc_files, proc_jobs,
               proc_projects, workflows, emwrap_config, viewers)

# Every name is still found here (e.g. ``api.handle_puck``, ``api._get_project``
# or ``api.PROJECT_USER_STATUS``), as when this package was a single module:
# the extras, the docs and other modules of emhub use them.
for _module in (common, users, booking, sessions, projects, admin, workers,
                proc_common, proc_files, proc_jobs, proc_projects, workflows,
                emwrap_config, viewers):
    globals().update({_name: _value for _name, _value in vars(_module).items()
                      if not _name.startswith('__')})
del _module
