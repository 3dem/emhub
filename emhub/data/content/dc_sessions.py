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
Register content functions related to Sessions
"""
import os
import json
import base64
from glob import glob
import datetime as dt
import numpy as np


import mrcfile

from emtools.utils import Pretty, Path, Timer
from emtools.metadata import Bins, TsBins, EPU, StarFile
from emtools.image import Thumbnail

from .dc_tomo_otf import is_tomo_otf_session
from .project_activity import split_days
from .report_sessions import session_people
from emhub.utils import shortname


def register_content(dc):

    @dc.content
    def session_form(**kwargs):
        dm = dc.app.dm
        tdata = {}

        if session_id := int(kwargs.get('session_id', 0)):
            session = dm.get_session_by(id=session_id)
            b = session.booking
            load_form = True

        else:
            load_form = False
            booking_id = int(kwargs['booking_id'])
            b = dm.get_booking_by(id=booking_id)
            session = dm.Session(booking_id=booking_id,
                                 status='active',
                                 data_path='')

        definition = None
        use_editor = 1

        if form := dm.get_session_form(b.resource.name):
            definition = form.definition
            use_editor = 0
            if load_form:
                dc.set_form_values(form, session.extra.get('data', {}))
                dc.load_form_content(form, tdata)

        dateStr = Pretty.date(b.start).replace('-', '')

        tdata.update({
            'booking': b,
            'session': session.json(),
            'definition': definition,
            'new_session': session.id is None,
            'use_editor': use_editor,
            'session_name_prefix': f'{dateStr}{b.resource.name}:',
        })

        return tdata

    @dc.content
    def sessions_overview(**kwargs):
        sessions = dc.app.dm.get_sessions(condition=dc._get_display_condition(),
                                          orderBy='resource_id')
        return {'sessions': sessions}

    @dc.content
    def session_default(**kwargs):
        session = dc.app.dm.get_session_by(id=kwargs['session_id'])
        dc.app.dm.check_session_access(session)
        otf_status = session.otf_status

        if not session.otf_path or not otf_status or otf_status == 'created':
            kwargs['content_id'] = 'session_details'
            data = dc.get(**kwargs)
            data['session_default'] = 'session_details.html'
        else:
            data = session_live(**kwargs)
            data['session_default'] = 'session_live.html'

        return data

    @dc.content
    def session_live(**kwargs):
        session = dc.app.dm.get_session_by(id=kwargs['session_id'])
        dc.app.dm.check_session_access(session)
        otf = session.extra['otf']
        if not session.data_path:
            raise Exception(f"Session '{session.name}' has no OTF project yet "
                            f"(OTF workflow: {otf.get('workflow', 'None')}, "
                            f"status: {otf.get('status') or 'not created'}).")
        data = {'s': session}

        if 'tomo' in otf:
            data['tomo'] = True
            data['tomo_session'] = {
                'path': otf['path'],
                'tomograms': "External/job001/warp_tomostar",
                'reconstruction': "External/job001/warp_tiltseries/reconstruction",
                'picking': "External/job002"
            }
            data.update(dc.get_data('tomo_session_content',
                                    tomo_session=json.dumps(data['tomo_session'])))
        elif is_tomo_otf_session(session):
            # Tomo OTF from emwrap (session.json with otf_type = 'tomo'),
            # shown with the on-the-fly CryoET dashboard
            data['tomo_live'] = True
            data.update(dc.get_data('tomo_otf_dashboard', **kwargs))
        else:
            data.update(dc.get_session_data(session))

        return data

    @dc.content
    def session_content(**kwargs):
        return session_details(**kwargs)

    @dc.content
    def session_details(**kwargs):
        session_id = kwargs['session_id']
        dm = dc.app.dm  # shortcut
        session = dm.get_session_by(id=session_id)
        dm.check_session_access(session)
        session_extra_form = None

        if b := session.booking:
            rname = b.resource.name
            session_extra_form = dm.get_session_form(rname)
            if session_extra_form:
                dc.set_form_values(session_extra_form, session.extra.get('data', {}))
                #dc.load_form_content(session_extra_form, tdata)

        # Try to get deletion days (used in SLL based on session name code)
        days = dm.get_session_data_deletion(session.name[:3])
        td = (session.start + dt.timedelta(days=days)) - dm.now()
        errors = []
        # TODO: We might check other type of errors in the future
        status_info = session.extra.get('status_info', '')
        if status_info.lower().startswith('error:'):
            errors.append(status_info)

        return {
            'session': session,
            'deletion_days': td.days,
            'errors': errors,
            'session_extra_form': session_extra_form
        }

    @dc.content
    def session_hourly_plots(**kwargs):
        project = dc.app.dm.get_processing_project(**kwargs)['project']

        plot = kwargs['plot']
        data = {'plot_data': [],
                'plot_labels': [],
                'plot_key': plot
                }

        if project.exists():
            if plot == 'imported':
                items = sorted(({'ts': ts} for ts in project.importTimestamps()),
                               key=lambda item: item['ts'])

            elif plot == 'aligned':
                items = []
                # The micrograph .mrc might be removed, keeping its thumbnail
                cache = Thumbnail.MicrographCache(project.path)
                for mic in project.get_micrographs():
                    if (ts := cache.mtime(mic['micrograph'])) is not None:
                        items.append({'ts': ts})
                items.sort(key=lambda item: item['ts'])
            else:
                raise Exception('Unknown plot type: ' + plot)

            if items:
                counts = TsBins(items).bins
                if len(counts) > 1 and counts[-1] == 0:
                    counts = counts[:-1]  # the bin after the last delimiter
                # One bin per hour from the first movie
                first = dt.datetime.fromtimestamp(items[0]['ts'])
                last = dt.datetime.fromtimestamp(items[-1]['ts'])
                hours = [first + dt.timedelta(hours=i) for i in range(len(counts))]
                data.update({
                    'plot_data': counts,
                    'plot_labels': [h.strftime('%H:%M') if i and h.day == hours[i - 1].day
                                    else h.strftime('%b %d, %H:%M')
                                    for i, h in enumerate(hours)],
                    'plot_total': len(items),
                    'plot_start': first.strftime('%b %d, %H:%M'),
                    'plot_end': last.strftime('%b %d, %H:%M'),
                    'plot_peak': max(counts),
                    'plot_mean': round(len(items) / len(counts))
                })

        return data

    @dc.content
    def session_data_card(**kwargs):
        return session_details(**kwargs)

    @dc.content
    def session_micrographs(**kwargs):
        data = session_live(**kwargs)
        # Same parameters as the session micrograph card: the micrographs
        # are loaded from the CTF run (cached JPEG thumbnails when available).
        # The dialog shows pages of 8 micrographs, numbered 1..total in the
        # micrographs table; mic_ids maps each number to the id to load it.
        total = len(data.get('defocus', []))
        return {'micrographs_total': total,
                'mic_ids': data.get('micIds') or list(range(1, total + 1)),
                'page_size': min(8, total),
                'session_id': int(kwargs['session_id']),
                'ctfs_run_id': data.get('ctfs_run_id', '')}

    @dc.content
    def session_gridsquares(**kwargs):
        project = dc.app.dm.get_processing_project(**kwargs)['project']
        return {'gridsquares': project.get_gridsquares()}

    @dc.content
    def sessions_list(**kwargs):
        """ All sessions visible to the user, or only the ones of the
        last 'days' days if that parameter is given.

        Sessions are returned as a list of plain dicts ('rows'), that the
        template groups by month and renders with JS (HTML for each row
        was too slow with all sessions). Dates, data and microscope days
        are computed as in the Projects list (and its sessions dialog).
        """
        user = dc.app.user
        show_extra = 'extra' in kwargs and user.is_admin
        dm = dc.app.dm  # shortcut
        all_sessions = dm.get_sessions()
        if days := int(kwargs.get('days', 0)):
            now = dm.now()
            d30 = dt.timedelta(days=days)
            recent = [s for s in all_sessions
                      if s.start is None or now - s.start <= d30]
        else:
            recent = all_sessions

        # Set s.booking for these sessions at once (instead of a query each)
        if booking_ids := {s.booking_id for s in recent if s.booking_id}:
            ids_str = ','.join(str(int(i)) for i in booking_ids)
            bookings = dm.get_bookings(condition=f"id IN ({ids_str})")
            dm.preload_bookings_sessions(bookings, all_sessions)

        sessions = []
        is_manager = user.is_manager
        for s in recent:
            if b := s.booking:
                a = b.application
                if a is None or a.allows_access(user):
                    # Non-managers only see the sessions of their lab
                    # (booking owner's lab or the session owner's lab)
                    if (is_manager or user.same_pi(b.owner.get_pi())
                            or user.same_pi(s.owner)):
                        sessions.append(s)

        # Project of each session (same as s.project), resolved from ids
        projects = {p.id: p for p in dm.get_projects()}
        session_projects = dm.get_session_project_ids(sessions)
        resources = {r.id: r for r in dm.get_resources()}

        # Microscope days as in the Projects list: units of 24h of the
        # booking (only resources with the days tag), split between all
        # its sessions in half-day units, so the shares add up
        display_table = dm.get_config('projects').get('display_table', {})
        days_tag = display_table.get('resource_days_tag', 'instrument')
        day_shares = {}
        for b in {s.booking.id: s.booking for s in sessions}.values():
            r = resources.get(b.resource_id)
            b_days = (b.units(hours=24)
                      if r is not None and days_tag in r.tags else 0)
            day_shares.update(split_days(b_days, {bs.id: 1 for bs in b.session}))

        pairname = dc.app.jinja_env.filters['pairname']

        # Labs (PIs) with sessions, for the lab selector of managers
        labs = {}
        rows = []
        for s in sessions:
            b = s.booking
            p = projects.get(session_projects[s.id])
            r = resources.get(s.resource_id)
            extra = s.extra or {}
            exp = b.experiment or {}
            date = s.start or b.start
            local = dm.dt_as_local(date) if date else None
            share = day_shares.get(s.id, 0)
            owner = s.owner
            pi = owner.get_pi() if owner else None
            owner, staff = session_people(b)
            if pi is not None and is_manager:
                labs.setdefault(pi.id, {'name': pi.name, 'count': 0})
                labs[pi.id]['count'] += 1
            row = {
                'id': s.id,
                'shortname': s.shortname,
                'tomo': 'Tomography' in (extra.get('session_type', ''),
                                         exp.get('session_type', '')),
                'bsl2': bool(exp.get('bsl2', False)),
                'date': local.isoformat() if local else '',
                'month': local.strftime('%Y-%m') if local else '',
                'month_label': local.strftime('%B %Y') if local else 'No date',
                'day': local.strftime('%b %d') if local else '',
                'time': local.strftime('%H:%M') if local else '',
                'resource': r.name if r else '',
                'project_id': p.id if p else None,
                'project_active': p.status == 'active' if p else False,
                'owner': pairname(owner),
                'owner_title': (owner.name + (f" · PI: {pi.name}" if pi and pi != owner else '')) if owner else '',
                'staff': shortname(staff) if staff else '',
                'staff_title': staff.name if staff else '',
                'pi_id': pi.id if pi else None,
                'booking_id': b.id,
                'days': int(share) if share == int(share) else share,
                'otf': s.otf_status,
                'images': s.images or 0,
                'size': s.size or 0,
            }
            if show_extra:
                row['extra'] = str(s.extra)
            rows.append(row)

        rows.sort(key=lambda row: (row['date'], row['id']), reverse=True)

        # URL templates, the JS replaces __ID__ with the item id
        url_for_content = dc.app.jinja_env.globals['url_for_content']
        urls = {
            'session': url_for_content('session_default', session_id='__ID__'),
            'session_live': url_for_content('session_live', session_id='__ID__'),
            'project': url_for_content('project_details', project_id='__ID__'),
        }

        return {
            'rows': rows,
            'urls': urls,
            'days': days,
            'show_extra': show_extra,
            'is_admin': user.is_admin,
            # Lab selector (managers): {pi_id: {'name', 'count'}} by name,
            # and the lab selected at load (pid parameter, 0 for all)
            'labs': dict(sorted(labs.items(),
                                key=lambda kv: kv[1]['name'].lower())),
            'pid': int(kwargs.get('pid', 0) or 0) if is_manager else 0
        }

    @dc.content
    def create_session_form(**kwargs):
        # session_id = int(kwargs['session_id'])
        dm = dc.app.dm  # shortcut
        user = dc.app.user
        booking_id = int(kwargs['booking_id'])
        b = dm.get_booking_by(id=booking_id)
        can_edit = b.project and user.can_edit_project(b.project)

        if not (user.is_manager or user.same_pi(b.owner) or can_edit):
            raise Exception("You can not create Sessions for this Booking. "
                            "Only members of the same lab can do it.")

        sconfig = dm.get_config('sessions')

        # load default acquisition params for the given microscope
        micName = b.resource.name
        acq = sconfig['acquisition'][micName]
        dateStr = Pretty.date(b.start).replace('-', '')

        data = {
            'booking': b,
            'acquisition': acq,
            'session_name_prefix': f'{dateStr}{b.resource.name}:',
            'session_extra_form': dm.get_session_form(b.resource.name)
        }
        data.update(dc.get_user_projects(b.owner, status='active'))
        return data

    @dc.content
    def processing_content(**kwargs):
        ppDict = dc.app.dm.get_processing_project(**kwargs)
        pp = ppDict['project']

        return {
            'processing_project': pp,
            'workflow': pp.get_workflow(),
            'get_project_args': ppDict['args']
        }

    @dc.content
    def processing_flowchart(**kwargs):
        return processing_content(**kwargs)

    @dc.content
    def computing_summary(**kwargs):
        """ Computing resources used by the jobs of a processing project
        (entry_id, session_id or path), all or the ones in job_ids (comma
        separated), e.g. from the widget 'Workflow > Computing Summary'. """
        ppDict = dc.app.dm.get_processing_project(**kwargs)
        pp = ppDict['project']
        if not hasattr(pp, 'get_computing_summary'):
            raise Exception("Computing summary is only available for "
                            "Relion/emwrap projects.")
        job_ids = [j for j in kwargs.get('job_ids', '').split(',') if j.strip()]
        data = pp.get_computing_summary(job_ids)

        def _hms(seconds):
            return Pretty.delta(dt.timedelta(seconds=int(seconds or 0)))

        def _short(seconds):
            """ e.g. '1d 19:58' or '3:05:12' (header) """
            d, rest = divmod(int(seconds or 0), 86400)
            h, rest = divmod(rest, 3600)
            m, sec = divmod(rest, 60)
            return f"{d}d {h:02d}:{m:02d}" if d else f"{h}:{m:02d}:{sec:02d}"

        for row in data['jobs']:
            row['elapsed_str'] = _hms(row['elapsed'])
        data['totals']['elapsed_str'] = _hms(data['totals']['elapsed'])
        data['totals']['elapsed_short'] = _short(data['totals']['elapsed'])
        # The project selector, to inspect a job from its row (job dialog)
        project_args = {k: v for k, v in (ppDict.get('args') or {}).items()
                        if k in ('session_id', 'entry_id', 'path')}
        data.update(processing_path=pp.path, selected=bool(job_ids),
                    project_args=project_args)
        return data

    @dc.content
    def session_flowchart(**kwargs):
        session = dc.app.dm.get_session_by(id=kwargs['session_id'])
        dc.app.dm.check_session_access(session)
        data = processing_content(**kwargs)
        data['session'] = session
        return data

    def get_processing_run_func(funcName, kwargs):
        ppDict = dc.app.dm.get_processing_project(**kwargs)
        pp = ppDict['project']
        run = ppDict['run']
        func = getattr(run, funcName)
        result = func(**kwargs)
        data = {
            'processing_project': pp,
            'get_project_args': ppDict['args'],
            'run': run,
            'template': result['template']
        }
        data.update(result['data'])
        return data

    @dc.content
    def processing_run_summary(**kwargs):
        return get_processing_run_func('getSummary', kwargs)

    @dc.content
    def processing_run_overview(**kwargs):
        return get_processing_run_func('getOverview', kwargs)

    @dc.content
    def processing_textfile_overview(**kwargs):
        textfile = kwargs['file_path']
        known_modes = ['xml', 'json']
        ext = Path.getExt(textfile)[1:]
        config = {
            'mode': ext if ext in known_modes else ''
        }

        with open(textfile) as f:
            if ext == 'json':
                content = json.dumps(json.load(f), indent=4)  # pretty display of json content
            else:
                content = f.read()

        return {
            'title': config['mode'],
            'file_path': textfile,
            'file_content': content,
            'editor_config': config
        }

    @dc.content
    def processing_star_overview(**kwargs):
        starFile = kwargs['file_path']
        data = {'file_path': starFile}

        with StarFile(starFile) as sf:
            # load all tables info and default table rows
            tables = {}
            tableNames = sf.getTableNames()
            defaultTable = kwargs.get('default_table', tableNames[0])
            for tn in tableNames:
                ti = sf.getTableInfo(tn)
                tsize = sf.getTableSize(tn)
                tables[tn] = {
                    'columns': ti.getColumnNames(),
                    'rows': tsize
                }
                if tn == defaultTable:
                    data['default_table'] = defaultTable
                    limit = min(50, tsize)
                    rows_subset = f'(subset of {limit} rows)' if tsize > limit else ''
                    data['rows'] = [r._asdict() for r in sf.iterTable(tn, limit=limit, guessType=False)]
                    data['rows_subset'] = rows_subset

                data['tables'] = tables

        return data

    @dc.content
    def processing_star_card(**kwargs):
        starFile = kwargs['file_path']
        tn = kwargs['table_name']
        data = {}
        with StarFile(starFile) as sf:
            # only load rows for this table, not the all tables info
            ti = sf.getTableInfo(tn)
            tsize = sf.getTableSize(tn)
            limit = min(50, tsize)
            rows_subset = f'(subset of {limit} rows)' if tsize > limit else ''
            data.update({
                'default_table': tn,
                'columns': ti.getColumnNames(),
                'rows_subset': rows_subset,
                'rows': [r._asdict() for r in sf.iterTable(tn, limit=limit, guessType=False)]
            })
        return data

    @dc.content
    def processing_volume_card(**kwargs):
        volPath = kwargs['file_path']

        if not os.path.exists(volPath):
            raise Exception("Volume path %s does not exists." % volPath)

        volume_data = kwargs.get('volume_data', 'info')

        t = Timer()
        t.tic()
        # Memory-mapped: the header gives the dimensions without reading the data
        mrc = mrcfile.mmap(volPath, permissive=True)
        t.toc("Loaded MRC file")
        
        zdim, ydim, xdim = mrc.data.shape
        vox = [float(mrc.voxel_size.x), float(mrc.voxel_size.y), float(mrc.voxel_size.z)]
        slice_dim = int(kwargs.get('slice_dim', 128))
        slice_step = int(kwargs.get('slice_step', 1))

        data = {
            'file_path': volPath,
            'dimensions': [xdim, ydim, zdim],
            'voxel_size': vox if all(v > 0 for v in vox) else None,
            'slice_dim': slice_dim,
            'card_view': kwargs.get('card_view', 'cards')
        }
        if 'card_id' in kwargs:
            data['card_id'] = kwargs['card_id']

        if volume_data == "info":
            return data

        if "slices" in volume_data:
            t.tic()
            axis = kwargs.get('axis', 'z')

            # volThumb = Thumbnail(max_size=(slice_dim, slice_dim),
            #                      output_format='base64',
            #                      contrast_factor=0.1)
            args = {
                'output_format': 'base64',
                'contrast_factor': 0.1
            }
            if min_max := kwargs.get('min_max', None):
                if min_max == 'auto':
                    print(">>> Auto min/max", flush=True)
                    args['min_max'] = (mrc.data.min(), mrc.data.max())
                else:
                    args['min_max'] = (min_max[0], min_max[1])
            
            volThumb = Thumbnail(**args)

            # volThumb = Thumbnail(output_format='base64',
            #                      contrast_factor=0.1)
                                 #min_max=(mrc.data.min(), mrc.data.max()))
                                 
            # if slice_number := int(kwargs.get('slice_number', 0)):
            #     # Do not take slices from star/end since they are usually empty
            #     n4 = np.round(xdim / 4)
            #     idx = np.round(np.linspace(n4, xdim - n4, slice_number)).astype(int)
            #     pass
            # else:
            #     slice_number = min(xdim, slice_dim)
            #     idx = np.round(np.linspace(0, xdim - 1, slice_number)).astype(int)

            slices = {}
            if 'x' in axis:
                slices['x'] = {int(i): volThumb.from_array(mrc.data[:, :, i].transpose())
                               for i in range(0, xdim, slice_step)}
            if 'y' in axis:
                slices['y'] = {int(i): volThumb.from_array(mrc.data[:, i, :])
                               for i in range(0, ydim, slice_step)}

            if 'z' in axis:
                slices['z'] = {int(i): volThumb.from_array(mrc.data[i, :, :])
                               for i in range(0, zdim, slice_step)}

            print(slices.keys())

            data.update({
                'slices': slices,
                'axis': axis
            })
            t.toc("Loaded slices")

        if 'array' in volume_data:
            t.tic()
            iMax = mrc.data.max()  # min(imean + 10 * isd, imageArray.max())
            iMin = mrc.data.min()  # max(imean - 10 * isd, imageArray.min())
            im255 = ((mrc.data - iMin) / (iMax - iMin) * 255).astype(np.uint8)
            data['array'] = base64.b64encode(im255).decode("utf-8")
            t.toc("Loaded array")

        return data

    @dc.content
    def processing_population_content(**kwargs):
        """Content for WarpPopulation view: list .mrc and .star files in a directory."""
        population_path = kwargs.get('population_path') or kwargs.get('file_path', '')

        from emtools.metadata import WarpPopulation
        wp = WarpPopulation(population_path)
        population_dir = os.path.dirname(population_path)
        species_path = os.path.join(population_dir, os.path.dirname(wp.Species[0]['path']))
        default_star = ''
        default_mrc = ''
        allowed_suffixes = ('.mrc', '.mrcs', '.star')
        files = []
        for name in sorted(os.listdir(species_path)):
            if name.startswith('.'):
                continue
            path = os.path.join(species_path, name)
            if not os.path.isfile(path):
                continue
            low = name.lower()
            if low.endswith('.mrc') or low.endswith('.mrcs'):
                t = 'mrc'   
            elif low.endswith('.star'):
                t = 'star'
            else:
                t = 'unknown'
            
            if name.endswith('fsc.star'):
                default_star = path
            elif name.endswith('filtsharp.mrc'):
                default_mrc = path

            files.append({'name': name, 'path': path, 'type': t})

        return {
            'population_path': species_path,
            'files': files,
            'default_star': default_star,
            'default_mrc': default_mrc
        }

    @dc.content
    def processing_tomogram_card(**kwargs):
        if kwargs.get('aligned_stack'):
            # Same stack viewer content as the OTF dashboard
            from emhub.blueprints.api_viewers import build_aligned_stack_slider_pane_content
            pane = build_aligned_stack_slider_pane_content(
                kwargs['project_path'], kwargs['file_path'])
            data = {
                'file_path': kwargs['file_path'],
                'slices': pane['slices'],
                'slice_prefix': pane['sliderPrefix'],
                'dimensions': pane['dimensions'],
                'slice_dim': 512,
                'coordinates': {'x': [], 'y': [], 'z': []}
            }
        else:
            # Same slice builder as the OTF dashboard viewer, so both
            # show identical images; this view keeps its slice step.
            from emhub.blueprints.api_viewers import _volume_axis_slices
            info_kwargs = dict(kwargs, volume_data='info')
            data = processing_volume_card(**info_kwargs)

            if 'slices' in kwargs.get('volume_data', 'info'):
                axis = kwargs.get('axis', 'z')
                step = int(kwargs.get('slice_step', 1))
                with mrcfile.open(data['file_path'], permissive=True) as mrc:
                    data['slices'] = {
                        a: _volume_axis_slices(
                            mrc, a, 0, int(data['slice_dim']),
                            step=step, upright=True)[0]
                        for a in 'xyz' if a in axis}
                data['axis'] = axis

            data['coordinates'] = {'x': [], 'y': [], 'z': []}

            coords_set = kwargs.get('coords_set') or kwargs.get('output_path')
            project_path = kwargs.get('project_path') or kwargs.get('root')
            tomo_name = kwargs.get('tomo_name')

            if coords_set and project_path and tomo_name:
                from emhub.data.coords3d import load_tomogram_card_coordinates

                data['coordinates'] = load_tomogram_card_coordinates(
                    project_path,
                    coords_set,
                    tomo_name=tomo_name,
                )

        return data

    @dc.content
    def processing_dashboard(**kwargs):
        from emhub.data.processing import get_processing_type
        colors = {'relion': '#caf0f8', 'scipion': '#fcd9d9'}
        workspaces = []
        for p in dc.app.dm.get_projects():
            if p.status == 'special:processing':
                p.project_path = p
                p.label = p.title or os.path.basename(p.project_path)
                p.projects = []
                for e in p.entries:
                    if e.type == 'data_processing':
                        data = e.extra['data']
                        pp = data['project_path']
                        ptype = get_processing_type(pp)
                        pcolor = colors.get(ptype, 'gray')
                        p.projects.append({
                            'id': e.id,
                            'label': e.title or os.path.basename(pp),
                            'type': ptype,
                            'color': pcolor,
                            'description': e.description,
                            'project_path': pp
                        })
                workspaces.append(p)

        return {
            'workspaces': workspaces,
            'mode': kwargs.get('mode', 'table')
        }

    @dc.content
    def processing_dashboard_content(**kwargs):
        return processing_dashboard(**kwargs)

    @dc.content
    def processing_workspace_form(**kwargs):
        kwargs['content_id'] = 'project_form'
        return dc.get(**kwargs)
