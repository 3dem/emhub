#!/usr/bin/env python
# **************************************************************************
# *
# * Authors:     J.M. De la Rosa Trevin
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 2 of the License, or
# * (at your option) any later version.
# *
# * This program is distributed in the hope that it will be useful,
# * but WITHOUT ANY WARRANTY; without even the implied warranty of
# * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# * GNU General Public License for more details.
# *
# **************************************************************************

"""
Data updates for the release of Jan 27, 2027 (prepared in Dec 2026).

1. Sample form: add the 'sample' project entry (Sample Description: sample
   intake and biosafety declaration). Its status goes In preparation ->
   Ready -> Approved. Once it is 'Ready', the entry is locked (see the
   'lock' option in the form config): only managers can modify or delete it.
   'Approved' is set by managers when the review is done (see 9.). It creates (or updates) the form 'entry_form:sample'
   and registers the 'sample' entry type in 'config:projects'
   (entries and entries_menu).

2. Request-based instruments: users request these instruments from a project
   with a 'Request Microscope Access' entry. Only the resources listed in
   'config.request_resources' of 'entry_form:access_microscopes' can be
   selected there, with their default number of requested days. This adds
   REQUEST_RESOURCES below to that config, keeping entries for other
   resources.

3. Dashboards: replace the 'dashboards' of 'config:resources' (the
   instruments shown in the Dashboard page, selected in its 'Dashboard'
   menu) with DASHBOARDS below: TEM, FIBSEM and Ancillary. The first one
   is the default. 'status' lists the instruments in the Status card and
   'roles' limits who can see the dashboard (empty: everybody; managers
   see all of them).

4. FIB-SEM booking: Aquilos2, Arctis and Hydra are tagged only 'fibsem'
   (RESOURCE_TAGS below), dropping 'coescb' (booking restricted to
   'staff-coescb'), 'aquilos' (direct booking by users) and 'microscope'.
   Booking permissions in 'config:permissions' go by resource tag: 'fibsem'
   is manager-only (as 'microscope' for Krios02), so users book these
   instruments with a 'Request Microscope Access' entry in their projects
   (see 2.) and the staff create the booking. The permission keys of the
   tags no longer used by any resource are removed.

5. News: the Dashboard banner asking to request Krios02 or Aquilos2
   through Projects (news entry whose title starts with NEWS_TITLE_PREFIX)
   now lists all the request-based instruments (REQUEST_RESOURCES).

6. Cancellation: bookings of the TEM and FIB-SEM instruments (TEM + FIBSEM
   of the dashboards) can only be cancelled by users up to
   LATEST_CANCELLATION hours before they start (resource extra
   'latest_cancellation'; managers are not restricted).

7. Instrument Help (issue reports): users report instrument problems from
   the 'Instrument Help' page, as 'issue_report' entries in the logbook of
   the instrument, and the staff follow them up in the Logbooks page.
   - 'config:issues' is created from 20261204_release_issues.json
     (severities, instrument types, problem areas, symptoms and safe checks,
     from 3dem/emhub#190). If it exists, that content is replaced but the
     facility settings (ISSUES_FACILITY_KEYS: staff phone, excluded
     resources, resource types) are kept; the notification emails move to
     'config:notifications' (see 10.). 'resource_types' maps
     each resource to an instrument type (from its name and tags, see
     ISSUES_TYPE_TAGS), only resources not mapped yet are added.
   - 'entry_form:issue_report' is created or updated (ISSUE_REPORT_FORM).
     In the Logbooks page issues open in their own dialog (config 'dialog'):
     the report on the left, the history on the right, where staff add
     updates (status, comment and picture). Staff also log issues there.
   - 'logbook_microscope' entries are merged into issues: each one becomes
     an 'issue_report' logged by staff (data 'origin': 'staff', no email is
     sent), keeping its id, history and files (stored by entry id). Then
     'entry_form:logbook_microscope' is deleted. Back up the database (or
     the logbook entries, 20260512_backup_logbook_entries.py) before.
   - Logbooks: the instruments of the dashboards get a logbook if they do
     not have one (only instruments with a logbook accept reports; staff can
     also create them in the Logbooks page), and the menu of every logbook
     is set to LOGBOOK_ENTRIES_MENU in place of 'logbook_microscope'.

8. Reports: the Microscopes Usage report now shows the instruments of the
   dashboards (3.), selected in its 'Dashboard' menu, so the 'resources'
   list of 'config:reports' is removed (the other keys are kept). Without
   it, the reports use the instruments of the dashboards; the Sessions
   Overview only the microscopes and FIB-SEMs among them (tags 'microscope'
   and 'fibsem', i.e. TEM + FIBSEM).

9. Project workflow (St. Jude extras, project_workflow.py): projects start
   'in preparation' and become 'active' when the facility approves their
   first sample; microscope (TEM and FIB-SEM) bookings and sessions need an
   active project, and sessions an approved sample.
   - Existing 'active' user projects get the 'legacy' flag: they keep
     working as before (microscope bookings, and sessions without a sample)
     until the cut-off. 'inactive' projects become 'closed'.
   - 'workflow' in 'config:projects' is set to WORKFLOW below: enabled, not
     enforced. The cut-off is done later by setting 'enforce' to true in
     the config:projects form (Devel > Raw Tables > Forms, as admin); from
     then on, legacy projects without an approved sample are 'in
     preparation' and sessions need an approved sample. Setting it back to
     false undoes it.
   Deploy the code (emhub and the St. Jude extras) before this step.

10. Notifications: emails are configured in the new 'config:notifications'
   form (Notifications page, managers), see emhub/notifications.py. If the
   form does not exist it is created with NOTIFICATIONS; existing settings
   are kept. The issue recipients move from 'config:issues' (notify) to it:
   notify.email -> extra emails of 'issue.created', each
   notify.resources[instrument] -> a rule of 'issue.created' for that
   instrument, notify.reporter_updates -> 'issue.updated' enabled. Then
   'notify' is removed from 'config:issues' (done in 7. after this step).

11. User accounts (only user ids are used here):
   - USER_MERGES {old: new}: every reference to the old user is moved to
     the new one (lab members, bookings as owner/operator/creator and
     slot users, session operators, projects, entries, transactions and
     applications as creator, PI or representative). Then the old user is
     deleted.
   - USERS_TO_DELETE: duplicated users without any data. They are only
     deleted if nothing references them.
   - PI_USERS get the 'pi' role.
   - USER_CENTERS {user id: center}: the center shown in place of the PI
     name in the reports ('centers' of 'config:sessions', keyed by the
     email of the user, which is read from the server).
   A user is only deleted when no reference is left (checked again on the
   server right before deleting). Running it again skips what was done.

Every resource name and user id used here is checked on the server before
changing anything.

The server is taken from the usual EMHUB_SERVER_URL / EMHUB_USER /
EMHUB_PASSWORD environment variables (see emhub.client.open_client).
Use --dry-run to only print what would be changed.
"""

import os
import re
import json
import argparse

from emtools.utils import Pretty, Color
from emhub.client import open_client


# ---------------------------- Sample form --------------------------------
ENTRY_TYPE = 'sample'
SAMPLE_FORM_NAME = f'entry_form:{ENTRY_TYPE}'
ENTRY_CONFIG = {
    "label": "Sample Description",
    "group": 1,
    "iconClass": "fas fa-vial fa-inverse",
    "imageClass": "img--picture"
}
MENU_ITEM = [ENTRY_TYPE, "Sample Description"]

# Definition of the entry form (sample intake and biosafety declaration)
FORM_SAMPLE = """
{
    "title": "Sample Description",
    "config": {
        "show_title": false,
        "show_desc": false,
        "show_date": false,
        "lock": {"param": "status", "value": "Ready"}
    },
    "sections": [
        {
            "label": "General",
            "params": [
                {"id": "name", "label": "Name"},
                {"id": "status", "label": "Status", "default": "In preparation",
                 "enum": {"display": "radio", "choices": ["In preparation", "Ready", "Approved"]}},
                {"id": "status_note", "label": "", "type": "label", "layout": "wide",
                 "default": "In preparation: the sample information can still be edited and saved. Ready: the sample is waiting for the facility review; it can no longer be modified or deleted (the facility can ask for changes and set it back to 'In preparation'). Approved: reviewed by the facility, the project can be used for microscope bookings and sessions; the sample can not be modified anymore."},
                {
                    "id": "instruments", "label": "Requested Instruments and Workflows",
                    "type": "custom", "template": "param_checkboxes_columns.html",
                    "layout": "full", "columns": 3, "help": "Select all that apply",
                    "options": [
                        {"id": "inst_plunge_freezing", "label": "Plunge freezing / grid preparation"},
                        {"id": "inst_hpf", "label": "High-pressure freezing"},
                        {"id": "inst_negative_stain", "label": "Negative stain (Talos)"},
                        {"id": "inst_cryo_ultramicrotomy", "label": "Cryo-ultramicrotomy / sectioning"},
                        {"id": "inst_screening", "label": "Sample screening (Talos)"},
                        {"id": "inst_cryoem_spa", "label": "Cryo-EM single-particle (Krios)"},
                        {"id": "inst_cryoet", "label": "Cryo-ET (Krios)"},
                        {"id": "inst_clem", "label": "Cryo-fluorescence / CLEM (Cryo-FLM)"},
                        {"id": "inst_rt_tem", "label": "Room-temperature TEM"},
                        {"id": "inst_fib_milling", "label": "Cryo-FIB milling (Aquilos 2)"},
                        {"id": "inst_cryo_pfib", "label": "Cryo-PFIB (Hydra / Arctis)"},
                        {"id": "inst_volume_em", "label": "Volume EM / FIB-SEM (Hydra)"},
                        {"id": "inst_rt_sem", "label": "Room-temperature SEM / FIB-SEM"},
                        {"id": "inst_other", "label": "Other (specify below)"}
                    ]
                },
                {"id": "instruments_other", "label": "Instrument(s), if known / other"},
                {"id": "samples_number", "label": "No. of samples / grids", "type": "int"},
                {"id": "planned_session_date", "label": "Planned session date", "type": "date"}
            ]
        },
        {
            "label": "Sample",
            "params": [
                {
                    "id": "sample_type", "label": "Sample type",
                    "type": "custom", "template": "param_checkboxes_columns.html",
                    "layout": "full", "columns": 3, "help": "Select all that apply",
                    "options": [
                        {"id": "type_cell_line", "label": "Mammalian cell line"},
                        {"id": "type_primary_cells", "label": "Primary cells"},
                        {"id": "type_tissue", "label": "Tissue / biopsy"},
                        {"id": "type_organoid", "label": "Organoid"},
                        {"id": "type_clinical", "label": "Clinical specimen (patient-derived)"},
                        {"id": "type_biofluid", "label": "Biofluid (blood, serum, CSF, etc.)"},
                        {"id": "type_bacteria", "label": "Bacteria / archaea"},
                        {"id": "type_yeast", "label": "Yeast / fungi"},
                        {"id": "type_virus", "label": "Virus / viral particles"},
                        {"id": "type_protein", "label": "Purified protein / complex"},
                        {"id": "type_nanoparticle", "label": "Nanoparticle / lipid / synthetic"},
                        {"id": "type_other", "label": "Other (specify below)"}
                    ]
                },
                {"id": "sample_type_other", "label": "Other sample type"},
                {"id": "sample_source", "label": "Cell line / organism / tissue source"},
                {"id": "sample_description", "label": "Brief description of sample", "type": "text"},
                {
                    "id": "sample_state", "label": "Sample state at drop-off",
                    "type": "custom", "template": "param_checkboxes.html", "layout": "wide",
                    "options": [
                        {"id": "state_live", "label": "Live"},
                        {"id": "state_chemically_fixed", "label": "Chemically fixed"},
                        {"id": "state_inactivated", "label": "Inactivated"},
                        {"id": "state_plunge_frozen", "label": "Plunge-frozen on grids"},
                        {"id": "state_hpf", "label": "High-pressure frozen"},
                        {"id": "state_resin_embedded", "label": "Resin-embedded"},
                        {"id": "state_solution", "label": "In solution / pellet"},
                        {"id": "state_other", "label": "Other"}
                    ]
                },
                {"id": "fixatives", "label": "Fixatives / chemicals present",
                 "help": "e.g., glutaraldehyde, PFA, osmium tetroxide, uranyl acetate"},
                {
                    "id": "storage", "label": "Storage / transport condition",
                    "type": "custom", "template": "param_checkboxes.html", "layout": "wide",
                    "options": [
                        {"id": "storage_ln2", "label": "LN2 / dry shipper"},
                        {"id": "storage_minus80", "label": "−80 °C"},
                        {"id": "storage_4c", "label": "4 °C"},
                        {"id": "storage_rt", "label": "Room temperature"},
                        {"id": "storage_other", "label": "Other"}
                    ]
                }
            ]
        },
        {
            "label": "Biosafety",
            "params": [
                {"id": "biosafety_level", "label": "Biosafety level of the sample as handled in your lab", "layout": "wide",
                 "enum": {"display": "radio", "choices": [
                     "BSL-1", "BSL-2 (contact Center first)", "BSL-2 enhanced (contact Center first)",
                     "BSL-3 or higher (currently cannot be supported)"]}},
                {
                    "id": "hazards", "label": "Does the sample contain or potentially contain any of the following?",
                    "type": "custom", "template": "param_checkboxes_columns.html",
                    "layout": "full", "columns": 3, "help": "Select all that apply",
                    "options": [
                        {"id": "hz_human_derived", "label": "Human-derived material"},
                        {"id": "hz_primary_human", "label": "Primary human cells or tissue"},
                        {"id": "hz_clinical", "label": "Clinical / patient-derived specimen"},
                        {"id": "hz_infectious", "label": "Infectious or potentially infectious material"},
                        {"id": "hz_bloodborne", "label": "Bloodborne pathogens (HIV, HBV, HCV) or unscreened human material"},
                        {"id": "hz_viral_vectors", "label": "Viral vectors (lentivirus, AAV, adenovirus, etc.)"},
                        {"id": "hz_recombinant", "label": "Recombinant / genetically modified organisms or cells"},
                        {"id": "hz_pathogens", "label": "Pathogenic microorganisms"},
                        {"id": "hz_prions", "label": "Prions or prion-susceptible tissue"},
                        {"id": "hz_select_agents", "label": "Select agents or toxins"},
                        {"id": "hz_toxins", "label": "Other toxins or hazardous biological agents"},
                        {"id": "hz_chemicals", "label": "Hazardous chemicals or radioactive material"},
                        {"id": "hz_none", "label": "None of the above"}
                    ]
                },
                {"id": "hazards_description", "label": "If yes, describe agent(s) and risk group"},
                {"id": "replication_competent", "label": "Replication competent?",
                 "enum": {"display": "radio", "choices": ["Yes", "No", "Not applicable"]}},
                {"id": "fixed_before_arrival", "label": "Fixed / inactivated before arrival?",
                 "enum": {"display": "radio", "choices": ["Yes", "No", "Not applicable"]}},
                {"id": "inactivation_method", "label": "Fixation / inactivation method",
                 "help": "Agent, concentration, time, temperature, date"},
                {"id": "inactivation_verified", "label": "How was inactivation verified?", "layout": "wide",
                 "enum": {"display": "radio", "choices": [
                     "Validated protocol / SOP", "Viability or infectivity assay", "Not verified", "Not applicable"]}},
                {"id": "containment", "label": "Containment needed while in the facility",
                 "enum": {"display": "radio", "choices": ["BSL-1", "BSL-2", "Other"]}}
            ]
        },
        {
            "label": "Clinical",
            "params": [
                {"id": "clinical_note", "label": "", "type": "label", "layout": "full",
                 "default": "Complete this section if any human-derived material or clinical specimen is selected in Biosafety. Human material is handled with universal precautions regardless of screening results."},
                {
                    "id": "human_source", "label": "Source of material",
                    "type": "custom", "template": "param_checkboxes.html", "layout": "wide",
                    "options": [
                        {"id": "source_patient", "label": "Patient / clinical collection"},
                        {"id": "source_biobank", "label": "Biobank / repository"},
                        {"id": "source_vendor", "label": "Commercial vendor"},
                        {"id": "source_collaborator", "label": "Collaborator"},
                        {"id": "source_other", "label": "Other"}
                    ]
                },
                {"id": "irb_protocol", "label": "IRB protocol number / determination (if applicable)"},
                {"id": "consent", "label": "Consent covers research use and transfer to the Center?", "layout": "wide",
                 "enum": {"display": "radio", "choices": ["Yes", "No", "Waiver of consent", "Not applicable"]}},
                {"id": "mta_needed", "label": "Material transfer / data use agreement needed?", "layout": "wide",
                 "enum": {"display": "radio", "choices": ["Yes, in place", "Yes, pending", "No", "Not applicable"]}},
                {"id": "deidentified", "label": "Coded / de-identified (no direct identifiers)?",
                 "enum": {"display": "radio", "choices": ["Yes", "No"]}},
                {"id": "patient_identifiers", "label": "Do any labels or file names contain patient identifiers?", "layout": "wide",
                 "enum": {"display": "radio", "choices": ["No", "Yes (must be corrected before submission)"]}},
                {"id": "bloodborne_screening", "label": "Bloodborne pathogen screening", "layout": "wide",
                 "enum": {"display": "radio", "choices": [
                     "Screened negative", "Not screened", "Known positive (describe in Biosafety)", "Not applicable"]}}
            ]
        },
        {
            "label": "Handling",
            "params": [
                {"id": "ibc_approval", "label": "Covered by institutional biosafety (IBC) approval?",
                 "enum": {"display": "radio", "choices": ["Yes", "No", "Not required"]}},
                {"id": "special_handling", "label": "Special handling, PPE, transport, storage, or decontamination?",
                 "enum": {"display": "radio", "choices": ["No", "Yes"]}},
                {"id": "special_handling_description", "label": "If yes, describe requirements", "type": "text"},
                {"id": "unused_sample", "label": "Unused sample after the session", "layout": "wide",
                 "enum": {"display": "radio", "choices": [
                     "User retrieves", "Users should take any residual sample back", "Other"]}},
                {"id": "unused_sample_other", "label": "If Other, please describe"}
            ]
        },
        {
            "label": "Training",
            "params": [
                {"id": "training_note", "label": "", "type": "label", "layout": "full",
                 "default": "The primary researcher must complete the annual mandatory training below, and any other training recommended by EHS, before starting experiments at the Center. Training must be current. Center staff training is verified by the Center."},
                {
                    "id": "training_table", "label": "Required training", "type": "table", "min_rows": 4,
                    "columns": [
                        {"id": "training", "label": "Required training"},
                        {"id": "provided_via", "label": "Provided via"},
                        {"id": "current", "label": "Current", "type": "bool"},
                        {"id": "completion_date", "label": "Completion date", "type": "date"}
                    ],
                    "default": [
                        {"training": "Bloodborne Pathogens (annual)", "provided_via": "Workday"},
                        {"training": "NAC PIM Awareness (annual)", "provided_via": "Workday"},
                        {"training": "Biosafety Level 2 (BSL-2)", "provided_via": "Workday"},
                        {"training": "Other EHS-recommended training (specify)", "provided_via": "EHS / Workday"}
                    ]
                },
                {
                    "id": "ppe", "label": "Personal protective equipment (PPE)",
                    "type": "custom", "template": "param_checkboxes.html", "layout": "wide",
                    "options": [
                        {"id": "ppe_own", "label": "I will bring my own PPE (lab coat, gloves, eye protection, and any other PPE required for this sample)"}
                    ]
                },
                {"id": "declaration_text", "label": "User Declaration", "type": "label", "layout": "full",
                 "default": "I confirm that the information provided above is accurate and complete. I have disclosed all known and potential biological, chemical, and radiological hazards associated with this sample, and the work is covered by the appropriate institutional approvals (IBC, IRB, IACUC, and others where required). The sample is labeled appropriately and will be transported in appropriate containment. I understand that samples may not be accepted, or may be stopped, until biosafety requirements and handling procedures have been confirmed by the Cryo-EM and Tomography Center and, where required, Biosafety/EHS."},
                {
                    "id": "declaration", "label": "Declaration",
                    "type": "custom", "template": "param_checkboxes.html", "layout": "wide",
                    "options": [
                        {"id": "declaration_researcher", "label": "Confirmed by User / Researcher"},
                        {"id": "declaration_pi", "label": "Confirmed by Principal Investigator"}
                    ]
                }
            ]
        },
        {
            "label": "Center Use",
            "params": [
                {"id": "center_note", "label": "", "type": "label", "layout": "full",
                 "default": "Facility records only. This form does not replace St. Jude institutional biosafety, IBC, IRB, EHS, or other required approvals."},
                {"id": "received_by", "label": "Date received / received by"},
                {"id": "sample_id", "label": "Sample ID assigned"},
                {"id": "decision", "label": "Decision", "layout": "wide",
                 "enum": {"display": "radio", "choices": [
                     "Approved", "Approved with restrictions", "Not approved", "Additional biosafety review required"]}},
                {"id": "ehs_consulted", "label": "Biosafety / EHS consulted?",
                 "enum": {"display": "radio", "choices": ["Yes", "No", "Not required"]}},
                {"id": "training_verified", "label": "Researcher training and PPE verified",
                 "enum": {"display": "radio", "choices": ["Yes", "No", "Not applicable"]}},
                {"id": "staff_training_current", "label": "Center staff training current (BBP, NAC PIM, BSL-2, EHS-recommended)",
                 "enum": {"display": "radio", "choices": ["Yes", "No"]}},
                {
                    "id": "approved_instruments", "label": "Approved instruments / workflows",
                    "type": "custom", "template": "param_checkboxes.html", "layout": "wide",
                    "options": [
                        {"id": "approved_grid_prep", "label": "Grid prep"},
                        {"id": "approved_hpf", "label": "HPF"},
                        {"id": "approved_cryoem_spa", "label": "Cryo-EM (SPA)"},
                        {"id": "approved_cryoet", "label": "Cryo-ET"},
                        {"id": "approved_fib", "label": "Cryo-FIB / PFIB"},
                        {"id": "approved_volume_em", "label": "Volume EM"},
                        {"id": "approved_cryo_flm", "label": "Cryo-FLM"},
                        {"id": "approved_rt_em", "label": "Room-temp EM / SEM"},
                        {"id": "approved_other", "label": "Other"}
                    ]
                },
                {
                    "id": "required_handling", "label": "Required handling",
                    "type": "custom", "template": "param_checkboxes.html", "layout": "wide",
                    "options": [
                        {"id": "handling_dedicated_consumables", "label": "Dedicated or disposable consumables"},
                        {"id": "handling_decontaminate", "label": "Decontaminate after use"},
                        {"id": "handling_restricted_instruments", "label": "Restricted to specific instrument(s)"},
                        {"id": "handling_other", "label": "Other"}
                    ]
                },
                {"id": "reviewed_by", "label": "Reviewed by / date"},
                {"id": "center_comments", "label": "Comments / restrictions", "type": "text"}
            ]
        }
    ]
}
"""

# ---------------------- Request-based instruments ------------------------
ACCESS_FORM_NAME = 'entry_form:access_microscopes'

# Resource name -> default days of a request
REQUEST_RESOURCES = {
    'Krios02': {'days': 2},
    'Krios03': {'days': 2},
    'Aquilos2': {'days': 1},
    'Arctis': {'days': 1},
    'Hydra': {'days': 1},
}


# ------------------------------ Dashboards -------------------------------
TEM = ['Krios01', 'Krios02', 'Krios03', 'Arctica01', 'TalosL120C']
FIBSEM = ['Aquilos2', 'Arctis', 'Hydra']
# The LSM resource name has a trailing space on the server, names are
# compared after stripping (see check_resources)
ANCILLARY = ['Vitrobot01', 'Vitrobot02', 'CryoCapCell HPF', 'LSM 900 Airyscan 2 ']

DASHBOARDS = [
    {'id': 'tem', 'name': 'TEM', 'roles': [],
     'instruments': TEM, 'status': TEM},
    {'id': 'fibsem', 'name': 'FIBSEM', 'roles': [],
     'instruments': FIBSEM, 'status': FIBSEM},
    {'id': 'ancillary', 'name': 'Ancillary', 'roles': [],
     'instruments': ANCILLARY, 'status': ANCILLARY},
]


# ---------------------------- FIB-SEM booking ----------------------------
# Resource name -> new tags
RESOURCE_TAGS = {
    'Aquilos2': 'fibsem',
    'Arctis': 'fibsem',
    'Hydra': 'fibsem',
}
# Permission key -> {tag: roles} set in 'config:permissions'
PERMISSIONS = {
    'create_booking': {'fibsem': ['manager']},
    'delete_booking': {'fibsem': ['manager', 'admin']},
}
# Tags whose permissions are removed if no resource uses them anymore
REMOVED_TAGS = ['coescb', 'aquilos']


# ------------------------------ Cancellation -----------------------------
# Hours before the start of a booking after which users can not cancel it
LATEST_CANCELLATION = 48
CANCELLATION_RESOURCES = TEM + FIBSEM

# --------------------------------- News ----------------------------------
NEWS_TITLE_PREFIX = 'Please submit a booking request through Projects'

# ---------------------- Instrument Help (issue reports) ------------------
ISSUES_CONFIG_NAME = 'config:issues'
ISSUES_CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  '20261204_release_issues.json')
ISSUE_FORM_NAME = 'entry_form:issue_report'

# Settings that the facility edits, kept when updating config:issues
ISSUES_FACILITY_KEYS = ['facility_name', 'staff_phone', 'exclude_resources',
                        'resource_types']

# Map resource names and tags to an instrument type, first match wins
# (from 3dem/emhub#190). Only used to fill config:issues.resource_types,
# which the facility can edit later in the Forms page.
ISSUES_TYPE_TAGS = [
    ('fib', {'fibsem', 'fib', 'aquilos', 'aquilos2', 'hydra', 'arctis', 'crossbeam'}),
    ('screen', {'talosl120c', 'l120c', 'l120', 'spirit', 'tecnai', 'screening'}),
    ('tem', {'krios', 'arctica', 'talos', 'glacios', 'tem', 'tundra'}),
    ('light', {'confocal', 'airyscan', 'lsm', 'light', 'clem', 'thunder'}),
    ('hpf', {'hpf', 'cryocapcell', 'pressure', 'em-ice', 'hpm'}),
    ('plunge', {'vitrobot', 'plunge', 'gp2', 'chameleon', 'evoblot'}),
    ('uv', {'uv', 'ozone', 'procleaner', 'uvo', 'uvozone'}),
    ('coater', {'coater', 'ace600', 'ace', 'solarus', 'plasma', 'glow',
                'easiglow', 'sputter', 'pelco'}),
    ('pattern', {'primo', 'micropatterning', 'patterning'}),
    ('bench', {'negativestain', 'bench', 'stain'}),
    ('prep', {'prep', 'leica', 'preparation', 'freezer'}),
]

ISSUE_REPORT_FORM = {
    "title": "Issue Report",
    "params": [
        {"id": "tags", "label": "Tags", "type": "custom",
         "template": "param_select_tags.html"},
        {"id": "severity", "label": "Urgency",
         "enum": {"choices": ["stop", "blocked", "degraded", "question"],
                  "display": "combo"}},
        {"id": "problem_area", "label": "Problem area (id)"},
        {"id": "symptoms", "label": "Symptoms (ids, comma separated)"},
        {"id": "session_id", "label": "EMhub session id"},
        {"id": "booking_id", "label": "EMhub booking id"},
        {"id": "contact", "label": "Where to find the reporter"},
        {"id": "tried", "label": "Checks done by the reporter", "type": "text"},
        {"id": "photo1_file", "label": "Photo 1", "type": "file_image"},
        {"id": "photo2_file", "label": "Photo 2", "type": "file_image"},
        {"id": "photo3_file", "label": "Photo 3", "type": "file_image"},
        {"id": "actions", "label": "History", "type": "table",
         "columns": [
             {"id": "date", "label": "Date", "type": "date"},
             {"id": "status", "label": "Status",
              "enum": {"choices": ["critical", "high", "medium", "low", "solved"],
                       "display": "combo"}},
             {"id": "user", "label": "By", "type": "custom",
              "template": "param_select_user.html"},
             {"id": "action", "label": "Action", "type": "text"},
             {"id": "image_file", "label": "Image File", "type": "file_image"}
         ],
         "min_rows": 1}
    ],
    "config": {
        "show_title": True,
        "show_desc": True,
        "user_create": True,
        "validate_func": "issue_report_validate",
        "report": "issue_report_view",
        "dialog": "issue_report_entry",
        "notify_func": "issue_report_notify",
        "lock": {"param": "status", "value": "solved"}
    },
    "content": [{"func": "issue_report_form_content"}]
}

# Instruments that get a logbook if they do not have one
LOGBOOK_RESOURCES = TEM + FIBSEM + ANCILLARY
# Entry types of the menu of the instrument logbooks
LOGBOOK_ENTRIES_MENU = [["issue_report", "Issue Report"]]
# Old entry type merged into the issues (see migrate_logbook_entries)
OLD_LOGBOOK_TYPE = 'logbook_microscope'
OLD_LOGBOOK_FORM = f'entry_form:{OLD_LOGBOOK_TYPE}'

# -------------------------------- Reports --------------------------------
# Its 'resources' list is replaced by the instruments of the dashboards
REPORTS_CONFIG_NAME = 'config:reports'


# ----------------------------- Notifications -----------------------------
NOTIFICATIONS_CONFIG_NAME = 'config:notifications'
NOTIFICATIONS = {
    "enabled": True,
    "subject_prefix": "[EMhub] ",
    "footer": "",
    "events": {},
    "rules": []
}


def _rule_id(text):
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-') or 'rule'


def build_notifications(current, issues_notify):
    """ config:notifications: the current one (or NOTIFICATIONS) with the
    issue recipients of config:issues 'notify' (only what is not set yet). """
    config = json.loads(json.dumps(current or NOTIFICATIONS))
    events = config.setdefault('events', {})
    rules = config.setdefault('rules', [])
    notify = issues_notify or {}
    if notify:
        if 'issue.created' not in events and notify.get('email'):
            events['issue.created'] = {'recipients': {'extra': 'to'},
                                       'extra': list(notify['email'])}
        if 'issue.updated' not in events and 'reporter_updates' in notify:
            events['issue.updated'] = {'enabled': bool(notify['reporter_updates'])}
        ids = {r.get('id') for r in rules if r.get('event') == 'issue.created'}
        for name, emails in (notify.get('resources') or {}).items():
            rid = _rule_id(name)
            if rid in ids or not emails:
                continue
            rules.append({'id': rid, 'event': 'issue.created',
                          'label': f'{name.strip()} issues', 'enabled': True,
                          'when': [{'field': 'resource.name', 'op': 'eq',
                                    'value': name.strip()}],
                          'recipients': {'extra': 'to'}, 'extra': list(emails)})
            ids.add(rid)
    return config


def update_notifications(dc, forms, dry_run):
    current = (forms.get(NOTIFICATIONS_CONFIG_NAME) or {}).get('definition')
    issues = (forms.get(ISSUES_CONFIG_NAME) or {}).get('definition') or {}
    config = build_notifications(current, issues.get('notify'))
    if config == current:
        log(f"'{NOTIFICATIONS_CONFIG_NAME}' is up to date")
        return
    print(json.dumps(config, indent=4))
    if not ((config.get('events') or {}).get('issue.created') or {}).get('extra'):
        log(Color.warn("No staff emails for new issues, set them in the "
                       "Notifications page"))
    save_form(dc, forms, NOTIFICATIONS_CONFIG_NAME, config, dry_run)


# ---------------------------- Project workflow ---------------------------
PROJECTS_CONFIG_NAME = 'config:projects'
WORKFLOW = {'enabled': True, 'enforce': False,
            'booking_tags': ['microscope', 'fibsem']}


# ---------------------------- User accounts ------------------------------
USER_MERGES = {247: 237}
USERS_TO_DELETE = [131, 195]
PI_USERS = [237]
USER_CENTERS = {237: 'CryoEM'}
SESSIONS_CONFIG_NAME = 'config:sessions'


def log(message):
    print(f"{Pretty.now()}: {message}", flush=True)


def update_sample_form(dc, forms, dry_run):
    definition = json.loads(FORM_SAMPLE)

    # 1. Create or update the entry form
    if form := forms.get(SAMPLE_FORM_NAME):
        log(Color.bold(f"Updating form '{SAMPLE_FORM_NAME}' (id={form['id']})"))
        form['definition'] = definition
        if not dry_run:
            dc.request('update_form', jsonData={'attrs': form})
    else:
        log(Color.bold(f"Creating form '{SAMPLE_FORM_NAME}'"))
        if not dry_run:
            dc.request('create_form', jsonData={
                'attrs': {'name': SAMPLE_FORM_NAME, 'definition': definition}})

    # 2. Register the entry type in config:projects
    form = forms['config:projects']
    config = form['definition']
    config.setdefault('entries', {})[ENTRY_TYPE] = ENTRY_CONFIG
    menu = config.setdefault('entries_menu', [])
    index = next((i for i, item in enumerate(menu)
                  if item and item[0] == ENTRY_TYPE), None)
    if index is None:
        menu.insert(0, MENU_ITEM)
    else:
        menu[index] = MENU_ITEM  # Update the label if changed
    log(Color.bold("Updating 'config:projects'"))
    print(json.dumps({'entries.sample': ENTRY_CONFIG,
                      'entries_menu': menu}, indent=4))
    if not dry_run:
        dc.request('update_form', jsonData={'attrs': form})


def update_request_resources(dc, forms, dry_run):
    if not (form := forms.get(ACCESS_FORM_NAME)):
        raise Exception(f"Form '{ACCESS_FORM_NAME}' not found")

    config = form['definition'].setdefault('config', {})
    current = config.setdefault('request_resources', {})
    log(f"Current request_resources: {json.dumps(current)}")
    current.update(REQUEST_RESOURCES)
    log(Color.bold(f"Updating '{ACCESS_FORM_NAME}' (id={form['id']})"))
    print(json.dumps({'request_resources': current}, indent=4))
    if not dry_run:
        dc.request('update_form', jsonData={'attrs': form})


def update_dashboards(dc, forms, dry_run):
    form = forms['config:resources']
    config = form['definition']
    current = [(d.get('id'), d.get('name')) for d in config.get('dashboards', [])]
    log(f"Current dashboards: {current}")
    config['dashboards'] = DASHBOARDS
    log(Color.bold(f"Updating 'config:resources' dashboards (id={form['id']})"))
    print(json.dumps({'dashboards': DASHBOARDS}, indent=4))
    if not dry_run:
        dc.request('update_form', jsonData={'attrs': form})


def update_fibsem_booking(dc, forms, resources, dry_run):
    for name, tags in RESOURCE_TAGS.items():
        r = resources[name]
        if r['tags'] == tags:
            log(f"Resource '{name}' already has tags '{tags}'")
            continue
        log(Color.bold(f"Updating resource '{name}' (id={r['id']}) "
                       f"tags: '{r['tags']}' -> '{tags}'"))
        r['tags'] = tags  # Used below to check the tags still in use
        if not dry_run:
            dc.request('update_resource', jsonData={
                'attrs': {'id': r['id'], 'tags': tags}})

    used_tags = {t for r in resources.values() for t in r['tags'].split()}
    form = forms['config:permissions']
    config = form['definition']
    for key, perms in PERMISSIONS.items():
        tag_roles = config.setdefault(key, {})
        for tag in REMOVED_TAGS:
            if tag in tag_roles and tag not in used_tags:
                log(f"Removing unused tag '{tag}' from '{key}'")
                del tag_roles[tag]
        tag_roles.update(perms)
    log(Color.bold(f"Updating 'config:permissions' (id={form['id']})"))
    print(json.dumps({k: config[k] for k in PERMISSIONS}, indent=4))
    if not dry_run:
        dc.request('update_form', jsonData={'attrs': form})


def update_news(dc, dry_run):
    names = list(REQUEST_RESOURCES)
    title = (f"{NEWS_TITLE_PREFIX} for "
             f"{', '.join(names[:-1])} or {names[-1]}")
    entries = [e for e in dc.request('get_entries', jsonData={
               'condition': "type='news'"}).json()
               if e['title'].startswith(NEWS_TITLE_PREFIX)]
    if not entries:
        log(Color.warn(f"News '{NEWS_TITLE_PREFIX}...' not found, skipping"))
    for e in entries:
        log(Color.bold(f"Updating news (id={e['id']}): "
                       f"'{e['title']}' -> '{title}'"))
        if not dry_run:
            dc.request('update_entry', jsonData={
                'attrs': {'id': e['id'], 'title': title,
                          # Required by update_entry (unchanged)
                          'extra': e['extra'], 'validate': False}})


def update_cancellation(dc, resources, dry_run):
    for name in CANCELLATION_RESOURCES:
        r = resources[name]
        current = r.get('extra', {}).get('latest_cancellation')
        if current == LATEST_CANCELLATION:
            log(f"Resource '{name}' already has latest_cancellation "
                f"{LATEST_CANCELLATION}")
            continue
        log(Color.bold(f"Updating resource '{name}' (id={r['id']}) "
                       f"latest_cancellation: {current} -> "
                       f"{LATEST_CANCELLATION}"))
        if not dry_run:
            # The extra dict is merged with the existing one
            dc.request('update_resource', jsonData={
                'attrs': {'id': r['id'], 'extra': {
                    'latest_cancellation': LATEST_CANCELLATION}}})


def instrument_type(resource):
    """ Instrument type of a resource (dict with name and tags). """
    words = set(re.split(r'[\s,]+', f"{resource.get('tags') or ''} "
                                    f"{resource.get('name', '')}".lower()))
    for itype, keys in ISSUES_TYPE_TAGS:
        if words & keys:
            return itype
    return 'tem' if 'microscope' in words else 'other'


def build_issues_config(current, resources):
    """ config:issues from ISSUES_CONFIG_FILE, keeping the facility settings
    of the current one (if any) and mapping the resources without a type. """
    with open(ISSUES_CONFIG_FILE) as f:
        config = json.load(f)
    for key in ISSUES_FACILITY_KEYS:
        if current and key in current:
            config[key] = current[key]
    config.pop('notify', None)  # now in config:notifications (see 10.)
    types = dict(config.get('resource_types') or {})
    for r in resources:
        types.setdefault(r['name'], instrument_type(r))
    config['resource_types'] = types
    return config


def save_form(dc, forms, name, definition, dry_run):
    if form := forms.get(name):
        log(Color.bold(f"Updating form '{name}' (id={form['id']})"))
        form['definition'] = definition
        if not dry_run:
            dc.request('update_form', jsonData={'attrs': form})
    else:
        log(Color.bold(f"Creating form '{name}'"))
        if not dry_run:
            dc.request('create_form', jsonData={
                'attrs': {'name': name, 'definition': definition}})


def update_issues(dc, forms, resources, dry_run):
    # 1. Problem areas and settings, and the entry form
    current = (forms.get(ISSUES_CONFIG_NAME) or {}).get('definition')
    config = build_issues_config(current, list(resources.values()))
    log(f"Problem areas: {len(config['problem_areas'])}, resource types: "
        + ', '.join(f"{k.strip()}={v}" for k, v in config['resource_types'].items()))
    save_form(dc, forms, ISSUES_CONFIG_NAME, config, dry_run)
    save_form(dc, forms, ISSUE_FORM_NAME, ISSUE_REPORT_FORM, dry_run)

    # 2. Old logbook entries become issues
    migrate_logbook_entries(dc, forms, dry_run)

    # 3. Instrument logbooks
    menu_items = LOGBOOK_ENTRIES_MENU
    logbooks = {}
    for p in dc.request('get_projects', jsonData={
            'condition': 'status="special:logbook"'}).json():
        if rid := int((p.get('extra') or {}).get('resource_id', 0) or 0):
            logbooks[rid] = p

    # Every logbook (also the general ones): no more 'logbook_microscope'
    for p in dc.request('get_projects', jsonData={
            'condition': 'status="special:logbook"'}).json():
        menu = [m for m in (p.get('extra') or {}).get('entries_menu') or [] if m]
        rid = int((p.get('extra') or {}).get('resource_id', 0) or 0)
        new_menu = [m for m in menu if m[0] != OLD_LOGBOOK_TYPE]
        if rid or len(new_menu) < len(menu):
            types = {m[0] for m in new_menu}
            new_menu += [m for m in menu_items if m[0] not in types]
        if new_menu != menu:
            log(Color.bold(f"Menu of logbook '{p['title']}' (id={p['id']}): "
                           f"{', '.join(m[1] for m in menu) or '-'} -> "
                           f"{', '.join(m[1] for m in new_menu) or '-'}"))
            if not dry_run:
                # The extra dict is merged with the existing one
                dc.request('update_project', jsonData={'attrs': {
                    'id': p['id'], 'extra': {'entries_menu': new_menu}}})

    for name in LOGBOOK_RESOURCES:
        r = resources[name.strip()]
        if r['id'] in logbooks:
            continue
        if r.get('status', 'active') != 'active':
            log(f"Resource '{name}' is not active, no logbook created")
            continue
        log(Color.bold(f"Creating logbook for '{name}' (resource id={r['id']})"))
        if not dry_run:
            dc.request('create_project', jsonData={'attrs': {
                'status': 'special:logbook', 'title': r['name'], 'description': '',
                'extra': {'entries_menu': menu_items, 'resource_id': r['id'],
                          'user_can_edit': False}}})


def migrate_logbook_entries(dc, forms, dry_run):
    """ Each 'logbook_microscope' entry becomes an 'issue_report' logged by
    staff, with its history (the same 'actions' table) and files (stored by
    entry id, so they stay). The entry type can only be changed by admins.
    No email is sent for issues logged by staff. """
    entries = dc.request('get_entries', jsonData={
        'condition': f"type='{OLD_LOGBOOK_TYPE}'"}).json()
    log(Color.bold(f"Merging {len(entries)} '{OLD_LOGBOOK_TYPE}' entries "
                   f"into issues"))
    for e in entries:
        data = dict((e.get('extra') or {}).get('data') or {})
        actions = [a for a in data.get('actions') or [] if isinstance(a, dict)]
        data.update(origin='staff', actions=actions,
                    status=actions[-1].get('status', '') if actions else '')
        if not isinstance(data.get('tags'), list):
            data['tags'] = [t.strip() for t in str(data.get('tags') or '').split(',')
                            if t.strip()]
        log(f"   #{e['id']} {e['title']!r}: {len(actions)} rows, "
            f"status '{data['status']}'")
        if not dry_run:
            dc.request('update_entry', jsonData={'attrs': {
                'id': e['id'], 'type': 'issue_report',
                'extra': {'data': data}, 'validate': False}})

    if form := forms.get(OLD_LOGBOOK_FORM):
        log(Color.bold(f"Deleting form '{OLD_LOGBOOK_FORM}' (id={form['id']})"))
        if not dry_run:
            dc.request('delete_form', jsonData={'attrs': {'id': form['id']}})


def update_reports(dc, forms, dry_run):
    form = forms.get(REPORTS_CONFIG_NAME)
    config = form['definition'] if form else {}
    if 'resources' not in config:
        log(f"No 'resources' in '{REPORTS_CONFIG_NAME}', nothing to remove")
        return
    log(Color.bold(f"Removing 'resources' from '{REPORTS_CONFIG_NAME}' "
                   f"(id={form['id']}): {config['resources']}"))
    del config['resources']
    if not dry_run:
        dc.request('update_form', jsonData={'attrs': form})


def update_project_workflow(dc, forms, dry_run):
    # 1. Existing projects: active -> legacy flag, inactive -> closed
    legacy, closed = [], []
    for p in dc.request('get_projects', jsonData={}).json():
        status = p.get('status') or ''
        extra = p.get('extra') or {}
        if status == 'active' and not extra.get('legacy'):
            attrs = {'id': p['id'], 'status': status,
                     'extra': dict(extra, legacy=True)}
            legacy.append(p['id'])
        elif status == 'inactive':
            attrs = {'id': p['id'], 'status': 'closed'}
            closed.append(p['id'])
        else:
            continue
        if not dry_run:
            r = dc.request('update_project', jsonData={'attrs': attrs}).json()
            if 'error' in r:
                raise Exception(f"Project {p['id']}: {r['error']}")
    log(Color.bold(f"Projects: {len(legacy)} active -> legacy, "
                   f"{len(closed)} inactive -> closed"))

    # 2. Workflow config: enabled, not enforced (keep the current values)
    form = forms[PROJECTS_CONFIG_NAME]
    config = form['definition']
    current = config.get('workflow')
    workflow = {**WORKFLOW, **(current or {}), 'enabled': True}
    log(f"Current workflow: {json.dumps(current)}")
    if workflow == current:
        log(f"'{PROJECTS_CONFIG_NAME}' workflow is up to date")
        return
    config['workflow'] = workflow
    log(Color.bold(f"Updating '{PROJECTS_CONFIG_NAME}' workflow (id={form['id']})"))
    print(json.dumps({'workflow': workflow}, indent=4))
    if not dry_run:
        dc.request('update_form', jsonData={'attrs': form})


def _get(dc, method, condition=None):
    data = {'condition': condition} if condition else {}
    return dc.request(method, jsonData=data).json()


def _request(dc, method, attrs):
    r = dc.request(method, jsonData={'attrs': attrs}).json()
    if 'error' in r:
        raise Exception(f"{method} {attrs.get('id')}: {r['error']}")
    return r


def user_references(dc, uid):
    """ Return the items referencing the user uid, as a list of
    (method to update it, item, fields with uid). """
    refs = []

    def _add(method, items, *fields):
        for item in items:
            if found := [f for f in fields if item.get(f) == uid]:
                refs.append((method, item, found))

    _add('update_user', _get(dc, 'get_users', f"pi_id={uid}"), 'pi_id')
    _add('update_booking', _get(dc, 'get_bookings',
         f"owner_id={uid} OR operator_id={uid} OR creator_id={uid}"),
         'owner_id', 'operator_id', 'creator_id')
    # Users allowed in slots (json, not a column)
    for b in _get(dc, 'get_bookings', "type='slot'"):
        if uid in ((b.get('slot_auth') or {}).get('users') or []):
            refs.append(('update_booking', b, ['slot_auth']))
    _add('update_session', _get(dc, 'get_sessions', f"operator_id={uid}"),
         'operator_id')
    _add('update_project', _get(dc, 'get_projects',
         f"user_id={uid} OR creation_user_id={uid} "
         f"OR last_update_user_id={uid}"),
         'user_id', 'creation_user_id', 'last_update_user_id')
    _add('update_entry', _get(dc, 'get_entries',
         f"creation_user_id={uid} OR last_update_user_id={uid}"),
         'creation_user_id', 'last_update_user_id')
    _add('update_transaction', _get(dc, 'get_transactions',
         f"user_id={uid}"), 'user_id')
    for a in _get(dc, 'get_applications'):
        fields = [f for f in ('creator_id',) if a.get(f) == uid]
        if uid in (a.get('pi_list') or []):
            fields.append('pi_list')
        if (a.get('extra') or {}).get('representative_id') == uid:
            fields.append('representative_id')
        if fields:
            refs.append(('update_application', a, fields))
    return refs


def _merge_attrs(method, item, fields, old, new):
    """ Attrs to update item, moving the fields from user old to new. """
    attrs = {'id': item['id']}
    for f in fields:
        if f == 'slot_auth':
            auth = dict(item['slot_auth'])
            auth['users'] = [new if u == old else u for u in auth['users']]
            attrs['slot_auth'] = auth
        elif f == 'pi_list':
            attrs['pi_to_remove'] = [old]
            if new not in item['pi_list']:
                attrs['pi_to_add'] = [new]
        elif f == 'representative_id':
            attrs['extra'] = {'representative_id': new}
        elif f == 'last_update_user_id':
            pass  # Set to the user running this script by the server
        else:
            attrs[f] = new
    if method == 'update_booking' and item.get('repeat_id'):
        # Updating one booking of a series detaches it from the series
        raise Exception(f"Booking {item['id']} is part of a repeating "
                        f"series, update it from the web")
    if method == 'update_entry':
        # Required by update_entry (unchanged)
        attrs.update(extra=item['extra'], validate=False)
    return attrs


def _print_refs(refs):
    for method, item, fields in refs:
        print(f"    {method.replace('update_', ''):12} {item['id']:>6}: "
              f"{', '.join(fields)}")


def delete_user(dc, uid, dry_run):
    if refs := user_references(dc, uid):
        log(Color.warn(f"User {uid} is still referenced, NOT deleted:"))
        _print_refs(refs)
        return False
    log(Color.bold(f"Deleting user {uid}"))
    if not dry_run:
        _request(dc, 'delete_user', {'id': uid})
    return True


def update_users(dc, forms, dry_run):
    ids = (set(USER_MERGES) | set(USER_MERGES.values()) |
           set(USERS_TO_DELETE) | set(PI_USERS) | set(USER_CENTERS))
    users = {u['id']: u for u in _get(
        dc, 'get_users', f"id IN ({', '.join(map(str, sorted(ids)))})")}
    # The new users must exist, the old ones might be already deleted
    required = set(USER_MERGES.values()) | set(PI_USERS) | set(USER_CENTERS)
    if missing := sorted(required - set(users)):
        raise Exception(f"Users not found: {missing}")

    # 1. Merge users: move all references from old to new, delete old
    for old, new in USER_MERGES.items():
        if old not in users:
            log(f"User {old} does not exist (already merged into {new})")
            continue
        refs = user_references(dc, old)
        log(Color.bold(f"Moving {len(refs)} references from user {old} "
                       f"to user {new}"))
        _print_refs(refs)
        for method, item, fields in refs:
            attrs = _merge_attrs(method, item, fields, old, new)
            if not dry_run and len(attrs) > 1:
                _request(dc, method, attrs)
        if dry_run:
            log(f"User {old} would be deleted after moving its references")
        else:
            delete_user(dc, old, dry_run)

    # 2. Duplicated users without data
    for uid in USERS_TO_DELETE:
        if uid not in users:
            log(f"User {uid} does not exist (already deleted)")
            continue
        delete_user(dc, uid, dry_run)

    # 3. PI role
    for uid in PI_USERS:
        roles = users[uid].get('roles') or []
        if 'pi' in roles:
            log(f"User {uid} already has the 'pi' role")
            continue
        log(Color.bold(f"Adding 'pi' role to user {uid}"))
        if not dry_run:
            _request(dc, 'update_user', {'id': uid, 'roles': roles + ['pi']})

    # 4. Centers shown in the reports in place of the PI name
    form = forms[SESSIONS_CONFIG_NAME]
    centers = form['definition'].setdefault('centers', {})
    changed = False
    for uid, center in USER_CENTERS.items():
        email = users[uid]['email']
        if centers.get(email) == center:
            log(f"User {uid} already in center '{center}'")
            continue
        log(Color.bold(f"User {uid} center: {centers.get(email)} -> "
                       f"{center}"))
        centers[email] = center
        changed = True
    if changed:
        log(Color.bold(f"Updating '{SESSIONS_CONFIG_NAME}' centers "
                       f"(id={form['id']})"))
        if not dry_run:
            dc.request('update_form', jsonData={'attrs': form})


def check_resources(dc):
    """ Check that all resources used in this script exist.
    Return the resources by name (stripped). """
    resources = {r['name'].strip(): r
                 for r in dc.request('get_resources', jsonData={}).json()}
    names = set(REQUEST_RESOURCES) | set(RESOURCE_TAGS)
    for d in DASHBOARDS:
        names.update(d['instruments'], d['status'])
    if missing := sorted(n for n in names if n.strip() not in resources):
        raise Exception(f"Resources not found: {', '.join(missing)}")
    return resources


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dry-run', action='store_true',
                   help="Do not modify anything, only print the changes.")
    args = p.parse_args()

    with open_client() as dc:
        resources = check_resources(dc)
        forms = {f['name']: f
                 for f in dc.request('get_forms', jsonData=None).json()}
        update_sample_form(dc, forms, args.dry_run)
        update_request_resources(dc, forms, args.dry_run)
        update_dashboards(dc, forms, args.dry_run)
        update_fibsem_booking(dc, forms, resources, args.dry_run)
        update_news(dc, args.dry_run)
        update_cancellation(dc, resources, args.dry_run)
        update_notifications(dc, forms, args.dry_run)  # before update_issues
        update_issues(dc, forms, resources, args.dry_run)
        update_reports(dc, forms, args.dry_run)
        update_project_workflow(dc, forms, args.dry_run)
        update_users(dc, forms, args.dry_run)

    log(Color.green("Done." if not args.dry_run else "Dry run, nothing changed."))


if __name__ == '__main__':
    main()
