"""The ✏️ rows of a document: the left side of the preview popup (before Issue) and of the
detail page (after).  One list for both, so a document is edited the same way everywhere.

Each row is {key, label, value, edit}:
- ``value`` is what is shown: text, or a list for the PRJ items and technician tasks;
- ``edit`` is None when the row cannot be changed, else how the ✏️ changes it:
  {type: text|textarea|number|select|items|tasks, value, required, maxlength, min,
   options: [{value, label, confirm}], search, confirm}.
  A ``confirm`` ({title, message, confirmText, danger}) is asked before the change is kept.

The keys are the ones DocumentService.update_field saves and the Create Document form uses.
"""
from apps.core.dates import format_date
from apps.models import (
    ClientSite, DocumentPRJ, MasterProject, STATUS_HOLD,
    CLIENT_TYPE_MAX, CONTINUATION_NOTE_MAX, PIC_NAME_MAX, PIC_PHONE_MAX,
)
from apps.services import svc_chain
from apps.services.document_service import ASSIGNABLE_PROJECT_STATUSES, PARENT_PRJ_STATUSES
from apps.system.routes import get_all_client_types

DOC_LABELS = {'svc': 'SVC', 'xprj': 'XPRJ', 'prj': 'PRJ'}
TEXT_MAX = 200


def active_master_projects():
    """Master Projects a PRJ may join: Online or Hold, of any client."""
    return (MasterProject.query.filter(MasterProject.status.in_(ASSIGNABLE_PROJECT_STATUSES))
            .order_by(MasterProject.name).all())


def parent_prj_choices():
    """PRJs an XPRJ may hang under: any PRJ but a Void one, of any client."""
    return (DocumentPRJ.query.filter(DocumentPRJ.status.in_(PARENT_PRJ_STATUSES))
            .order_by(DocumentPRJ.id.desc()).all())


def _text(value):
    return str(value if value is not None else '').strip() or '-'


def _with_client(doc):
    client = doc.client
    return f'{doc.display_no} ({client.company_name})' if client else doc.display_no


def _project_label(project):
    label = project.name
    if project.client:
        label += f' ({project.client.company_name})'
    if project.status == STATUS_HOLD:
        label += ' · Hold'
    return label


def _row(key, label, value, edit=None):
    return {'key': key, 'label': label, 'value': value, 'edit': edit}


def _days(count):
    return f'{count} day' if count == 1 else f'{count} days'


# ---------- dropdown options ----------
def _client_options():
    return [{'value': client.id,
             'label': f'{client.company_name} ({client.client_type})' if client.client_type else client.company_name}
            for client in ClientSite.query.order_by(ClientSite.company_name).all()]


def _client_type_options(current):
    types = list(get_all_client_types())
    if current and current not in types:
        types.append(current)
    return [{'value': '', 'label': '-'}] + [{'value': name, 'label': name} for name in types]


def _continuation_options(doc, preview):
    """SVC this SVC may continue: the same candidates as Create Document and the link popup."""
    candidates = svc_chain.parent_candidates() if preview else svc_chain.parent_candidates(for_svc=doc)
    empty = {'value': '', 'label': '-'}
    if not preview and doc.continues is not None:
        parent = doc.continues
        empty['confirm'] = {
            'title': 'Remove the follow-up link?',
            'message': f'This SVC will no longer be a follow-up of SVC {parent.display_no}.',
            'note': (f'SVC {parent.display_no} is no longer labelled Not Completed and goes back to '
                     f'its own status ({parent.status}).'),
            'confirmText': 'Yes, Remove Link', 'danger': True,
        }
    return [empty] + [{'value': svc.id, 'label': _with_client(svc)} for svc in candidates]


def _parent_prj_options(current):
    choices = parent_prj_choices()
    if current is not None and current not in choices:
        choices.insert(0, current)
    return [{'value': prj.id, 'label': _with_client(prj)} for prj in choices]


def _project_options(current, preview):
    projects = active_master_projects()
    if current is not None and current not in projects:
        projects.insert(0, current)
    options = [{'value': '', 'label': 'No Master Project'}]
    for project in projects:
        option = {'value': project.id, 'label': _project_label(project)}
        if not preview and project.status == STATUS_HOLD and project is not current:
            option['confirm'] = {
                'title': 'Move to a Master Project on Hold?',
                'message': f'This PRJ will join Master Project "{project.name}", which is on Hold.',
                'itemsTitle': 'Good to know:',
                'items': ['The PRJ disappears from Scheduling and the technician app until the project is Online again.',
                          "This PRJ's schedule from today on is deleted; past schedules are kept."],
                'confirmText': 'Yes, Save',
            }
        options.append(option)
    return options


# ---------- rows ----------
def document_rows(doc_type, doc, preview=False, editable=True):
    """The ✏️ rows of ``doc``: one built in memory for the preview, or a saved one.

    preview: before Issue, so the number can still change.  editable False: no ✏️ at all
    (a Completed or Void document, or read-only access).
    """
    def edit(kind, value, **extra):
        if not editable:
            return None
        spec = {'type': kind, 'value': value}
        spec.update({name: setting for name, setting in extra.items() if setting not in (None, False)})
        return spec

    svc = doc_type == 'svc'
    client = doc.client
    replaced = 'address, PIC, PIC phone' + (' and client type' if svc else '')
    rows = [
        _row('doc_type', 'Document Type', DOC_LABELS[doc_type]),
        _row('doc_no', 'Document Number', doc.display_no,
             edit('number', doc.doc_no, required=True, min=1) if preview else None),
        _row('date', 'Date', format_date(doc.date, include_day=True)),
        _row('client_id', 'Client / Site', client.company_name if client else '-',
             edit('select', client.id if client else '', required=True, search=True, options=_client_options(),
                  confirm={'title': 'Change the client?', 'confirmText': 'Yes, Change',
                           'message': f"This document's {replaced} will be replaced by the new client's data."})),
        _row('site_address', 'Client / Site Address', _text(doc.site_address),
             edit('textarea', doc.site_address or '')),
        _row('pic_name', 'PIC', _text(doc.pic_name), edit('text', doc.pic_name or '', maxlength=PIC_NAME_MAX)),
        _row('pic_phone', 'PIC Phone', _text(doc.pic_phone),
             edit('text', doc.pic_phone or '', maxlength=PIC_PHONE_MAX)),
    ]
    if svc:
        rows.append(_row('client_type', 'Client Type', _text(doc.client_type),
                         edit('select', doc.client_type or '', maxlength=CLIENT_TYPE_MAX,
                              options=_client_type_options(doc.client_type))))

    if doc_type == 'prj':
        project = doc.master_project
        items = sorted(doc.items, key=lambda item: item.display_order or 0)
        tasks = sorted(doc.technician_tasks, key=lambda task: task.display_order or 0)
        rows += [
            _row('so_number', 'SO Number', _text(doc.so_number),
                 edit('text', doc.so_number or '', required=True, maxlength=TEXT_MAX)),
            _row('urgency_level', 'Urgency', 'Urgent' if doc.urgency_level == 2 else 'Normal',
                 edit('select', '2' if doc.urgency_level == 2 else '1',
                      options=[{'value': '1', 'label': 'Normal'}, {'value': '2', 'label': 'Urgent'}])),
            _row('estimated_calendar_days', 'Estimated Days', _days(doc.estimated_calendar_days),
                 edit('number', doc.estimated_calendar_days, required=True, min=1)),
            _row('title', 'Description / Title', _text(doc.title),
                 edit('text', doc.title or '', required=True, maxlength=TEXT_MAX)),
            _row('master_project_id', 'Master Project',
                 _project_label(project) if project else 'No Master Project',
                 edit('select', project.id if project else '', search=True,
                      options=_project_options(project, preview))),
            _row('items', 'Work Items', [f'{item.description} — {item.qty} {item.uom}' for item in items],
                 edit('items', [{'description': item.description, 'qty': item.qty, 'uom': item.uom}
                                for item in items])),
            _row('tasks', 'Technician Tasks', [task.description for task in tasks] or '-',
                 edit('tasks', [task.description for task in tasks])),
            _row('notes', 'Notes', _text(doc.notes), edit('text', doc.notes or '')),
        ]
        return rows

    rows.append(_row('reference', 'Reference Number', _text(doc.reference),
                     edit('text', doc.reference or '', maxlength=TEXT_MAX)))
    if svc:
        parent = doc.continues
        rows.append(_row('continues_svc_id', 'Follow-up of SVC', _with_client(parent) if parent else '-',
                         edit('select', parent.id if parent else '', search=True,
                              options=_continuation_options(doc, preview))))
        if parent is not None:
            rows.append(_row('continuation_note', 'Follow-up Note', _text(doc.continuation_note),
                             edit('text', doc.continuation_note or '', maxlength=CONTINUATION_NOTE_MAX)))
    else:
        parent = doc.prj_parent
        rows.append(_row('prj_id', 'Parent PRJ', _with_client(parent) if parent else '-',
                         edit('select', parent.id if parent else '', required=True, search=True,
                              options=_parent_prj_options(parent))))
    rows += [
        _row('estimated_calendar_days', 'Estimated Days', _days(doc.estimated_calendar_days),
             edit('number', doc.estimated_calendar_days, required=True, min=1)),
        _row('customer_complaint', 'Customer Complaint / Request', _text(doc.customer_complaint),
             edit('textarea', doc.customer_complaint or '', required=True)),
        _row('task_description', 'Task Description', _text(doc.task_description),
             edit('textarea', doc.task_description or '', required=True)),
        _row('notes', 'Notes', _text(doc.notes), edit('text', doc.notes or '')),
    ]
    return rows
