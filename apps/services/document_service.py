from datetime import date, timedelta
from typing import Tuple, Optional, List, Dict, Any

from apps.models import (
    db, Document, DocumentPRJ, DocumentSVC, DocumentXPRJ, MasterProject, ClientSite, PRJItem, PRJTechnicianTask,
    ScheduleBlock, WorkReport, wib_now,
    STATUS_ONLINE, STATUS_PENDING, STATUS_DONE, STATUS_VOID, STATUS_HOLD, FINAL_STATUSES, HO_APPROVED,
)
from apps.core.registry import (
    get_next_sequence_number, compute_doc_period, format_document_number, get_doc_label,
)
from apps.models import client_values
from apps.services import svc_chain
from apps.services.document_values import clean_value

SETTABLE_STATUSES = (STATUS_ONLINE, STATUS_PENDING, STATUS_DONE, STATUS_VOID, STATUS_HOLD)
# Documents may link across clients (one site is often entered as several clients).
# An XPRJ hangs under any PRJ but a Void one (extra work often follows a finished PRJ);
# a PRJ joins an Online or Hold Master Project.
PARENT_PRJ_STATUSES = (STATUS_ONLINE, STATUS_PENDING, STATUS_HOLD, STATUS_DONE)
ASSIGNABLE_PROJECT_STATUSES = (STATUS_ONLINE, STATUS_HOLD)
# Hold only pauses Online work; a held document is resumed (Online), finished (Completed) or
# cancelled (Void), never sent to Pending Approval.
STATUSES_AFTER_HOLD = (STATUS_ONLINE, STATUS_DONE, STATUS_VOID)


def own_values(client, doc_type, **given):
    """(values, error): a new document's own address, PIC, phone and (SVC) type.

    A value given as None is copied from the client; any other value (even '') is the
    document's own and is kept as it is.
    """
    values = client_values(client, doc_type)
    for field, raw in given.items():
        if raw is None or field not in values:
            continue
        value, error = clean_value(field, raw)
        if error:
            return None, error
        values[field] = value
    return values, ''


def take_client_values(doc: Document, client: ClientSite) -> None:
    """A document moved to another client takes that client's address, PIC, phone and type."""
    for field, value in client_values(client, doc.document_type).items():
        setattr(doc, field, value)


def parse_prj_items(raw_items) -> List[Dict[str, Any]]:
    """PRJ work items from a list of {description, qty, uom}; empty rows are skipped.

    Raises ValueError with a user-readable message.
    """
    if not isinstance(raw_items, list) or not all(isinstance(raw, dict) for raw in raw_items):
        raise ValueError('Invalid PRJ work item data.')
    items = []
    for index, raw in enumerate(raw_items):
        description = str(raw.get('description', '')).strip()
        if not description:
            continue
        try:
            qty = int(raw.get('qty', 1))
            if qty < 1:
                raise ValueError
        except (ValueError, TypeError):
            raise ValueError(f'The quantity of work item #{index + 1} must be a number of at least 1.')
        uom = str(raw.get('uom', 'Unit')).strip() or 'Unit'
        items.append({'description': description, 'qty': qty, 'uom': uom, 'display_order': len(items) + 1})
    if not items:
        raise ValueError('At least one work item description is required.')
    return items


def parse_prj_tasks(raw_tasks) -> List[Dict[str, Any]]:
    """PRJ technician tasks from a list of {description} (or plain strings); empty rows are skipped."""
    if not isinstance(raw_tasks, list):
        raise ValueError('Invalid PRJ technician task data.')
    tasks = []
    for raw in raw_tasks:
        description = str(raw.get('description', '') if isinstance(raw, dict) else raw or '').strip()
        if description:
            tasks.append({'description': description, 'display_order': len(tasks) + 1})
    return tasks


def _one_line(value) -> str:
    return ' '.join(str(value if value is not None else '').split())


def _int_or_none(value) -> Optional[int]:
    try:
        return int(value) if value not in (None, '') else None
    except (TypeError, ValueError):
        return None


# A document's ✏️ rows that take a short single-line text: key -> (label, max length, required, types).
TEXT_FIELDS = {
    'reference': ('Reference Number', 200, False, ('svc', 'xprj')),
    'so_number': ('SO Number', 200, True, ('prj',)),
    'title': ('Description / Title', 200, True, ('prj',)),
}
# Multi-line texts: key -> (label, required, types).
LONG_TEXT_FIELDS = {
    'customer_complaint': ('Customer Complaint / Request', True, ('svc', 'xprj')),
    'task_description': ('Task Description', True, ('svc', 'xprj')),
    'notes': ('Notes', False, ('svc', 'xprj', 'prj')),
}


def parse_positive_int(value, field_label, default=None):
    """Parse a form value into an int >= 1, raising a user-readable ValueError."""
    if value in (None, '') and default is not None:
        return default
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(f'{field_label} must be a whole number.')
    if number < 1:
        raise ValueError(f'{field_label} must be at least 1.')
    return number


def resolve_parent_prj(prj_id_val, current_prj_id=None) -> Tuple[bool, Optional[int], str]:
    """Validate the optional parent PRJ of an XPRJ: any PRJ but a Void one, of any client.
    An XPRJ keeps the parent it already has whatever its status."""
    if prj_id_val in (None, ''):
        return True, None, ''
    try:
        prj_id = int(prj_id_val)
    except (TypeError, ValueError):
        return False, None, 'Invalid parent PRJ.'
    if prj_id == current_prj_id:
        return True, prj_id, ''
    prj = db.session.get(DocumentPRJ, prj_id)
    if not prj:
        return False, None, 'Parent PRJ not found.'
    if prj.status not in PARENT_PRJ_STATUSES:
        return False, None, f'Parent PRJ "{prj.display_no}" is {prj.status} and cannot be chosen.'
    return True, prj_id, ''


class DocumentService:
    @staticmethod
    def generate_number_and_validate(doc_type: str, doc_date: date, custom_no: str) -> Tuple[bool, int, str]:
        """Return the document's sequence number: the next free one, or a custom one after it.

        Numbers are never reused (Void documents keep theirs), so a custom
        number must be greater than the highest number already issued in the period.
        """
        next_no = get_next_sequence_number(doc_type, doc_date)
        if custom_no:
            try:
                doc_no = int(custom_no)
            except ValueError:
                return False, 0, 'The document sequence number must be a whole number.'
            if doc_no < next_no:
                return False, 0, (
                    f'Sequence number {doc_no} cannot be used. A custom number must be greater than '
                    f'the last number in this period (at least {next_no}).'
                )
        else:
            doc_no = next_no

        doc_period = compute_doc_period(doc_date)
        sequence_types = ['svc', 'xprj'] if doc_type in ['svc', 'xprj'] else [doc_type]
        if Document.query.filter(
            Document.document_type.in_(sequence_types),
            Document.doc_no == doc_no,
            Document.doc_period == doc_period,
        ).first():
            return False, 0, f'Document number "{doc_no}" is already used in period {doc_period}.'

        return True, doc_no, ''

    @staticmethod
    def build_prj(
        client_id: int,
        title: str,
        so_number: str,
        doc_date: date,
        estimated_days: int,
        master_project_id: Optional[int],
        custom_no: str,
        urgency_level: str,
        notes: str,
        items_data: List[Dict[str, Any]],
        tasks_data: List[Dict[str, Any]],
        site_address: Optional[str] = None,
        pic_name: Optional[str] = None,
        pic_phone: Optional[str] = None,
    ) -> Tuple[bool, Optional[DocumentPRJ], str]:
        """Check a new PRJ and build it without saving it: (success, prj, error_message).

        Address, PIC and phone are this PRJ's own (see document_values): None takes the client's.

        Shared by create_prj and the preview of Create Document, so both check the same things.
        """
        if not title or not so_number:
            return False, None, 'Title and SO Number are required.'

        client = db.session.get(ClientSite, client_id)
        if not client:
            return False, None, 'Client/Site is required.'

        if estimated_days < 1:
            return False, None, 'Estimated days must be at least 1.'

        project = db.session.get(MasterProject, master_project_id) if master_project_id else None
        if master_project_id and (not project or project.status not in ASSIGNABLE_PROJECT_STATUSES):
            return False, None, 'The chosen Master Project was not found or is already Completed/Void.'

        own, own_err = own_values(client, 'prj', site_address=site_address, pic_name=pic_name, pic_phone=pic_phone)
        if own_err:
            return False, None, own_err

        success, doc_no, err_msg = DocumentService.generate_number_and_validate('prj', doc_date, custom_no)
        if not success:
            return False, None, err_msg

        urgency = 2 if urgency_level == '2' else 1

        prj = DocumentPRJ(
            doc_no=doc_no,
            doc_period=compute_doc_period(doc_date),
            doc_number_text=format_document_number('prj', doc_no, doc_date),
            date=doc_date,
            client=client,
            title=title,
            so_number=so_number,
            master_project=project,
            urgency_level=urgency,
            estimated_calendar_days=estimated_days,
            notes=notes,
            status=STATUS_ONLINE,
            **own,
        )

        for item in items_data:
            prj.items.append(PRJItem(**item))

        for task in tasks_data:
            prj.technician_tasks.append(PRJTechnicianTask(**task))

        return True, prj, ''

    @staticmethod
    def create_prj(*args, **fields) -> Tuple[bool, Optional[DocumentPRJ], str]:
        """Create a new PRJ and its HO (same arguments as build_prj): (success, prj, error_message)."""
        success, prj, err_msg = DocumentService.build_prj(*args, **fields)
        if not success:
            return False, None, err_msg
        db.session.add(prj)
        # Its HO is created on flush (see models.give_every_new_prj_its_ho).
        db.session.commit()
        return True, prj, ''

    @staticmethod
    def edit_prj(
        prj: DocumentPRJ,
        client_id: int,
        title: str,
        so_number: str,
        site_address: str,
        estimated_days: int,
        master_project_id: Optional[int],
        urgency_level: str,
        notes: str,
        items_data: List[Dict[str, Any]],
        tasks_data: List[Dict[str, Any]]
    ) -> Tuple[bool, str]:
        """
        Handles the business logic for editing an existing PRJ.
        Returns: (success: bool, error_message: str)
        """
        if not title or not so_number:
            return False, 'SO Number, title and client/site are required.'

        client = db.session.get(ClientSite, client_id)
        if not client:
            return False, 'Client/Site not found.'

        if estimated_days < 1:
            return False, 'Estimated days must be at least 1.'

        project = db.session.get(MasterProject, master_project_id) if master_project_id else None
        if master_project_id and not project:
            return False, 'Master Project not found.'
        moving = project is not None and project.id != prj.master_project_id
        # A PRJ moves only into an Online or Hold project; it may keep the one it is in.
        if moving and project.status not in ASSIGNABLE_PROJECT_STATUSES:
            return False, f'Master Project "{project.name}" is {project.status}; the PRJ cannot be moved into it.'
        if moving and project.status == STATUS_HOLD:
            # Joining a held project pauses the PRJ like holding the project does.
            DocumentService.clear_schedule_from_today(prj)

        prj.title = title
        prj.so_number = so_number
        if client.id != prj.client_id:
            take_client_values(prj, client)
        prj.client_id = client.id
        prj.site_address = site_address or client.address or ''
        prj.master_project = project
        prj.urgency_level = 2 if urgency_level == '2' else 1
        prj.estimated_calendar_days = estimated_days
        prj.notes = notes

        for existing_item in list(prj.items):
            db.session.delete(existing_item)
        for item in items_data:
            prj.items.append(PRJItem(**item))

        for task in list(prj.technician_tasks):
            db.session.delete(task)
        for task in tasks_data:
            prj.technician_tasks.append(PRJTechnicianTask(**task))

        db.session.commit()
        return True, ''

    @staticmethod
    def build_svc(
        client_id: int,
        doc_date: date,
        custom_no: str,
        customer_complaint: str,
        task_description: str,
        estimated_days: int,
        reference: str,
        site_address: str,
        notes: str,
        continues_svc_id: Optional[str] = None,
        continuation_note: str = '',
        pic_name: Optional[str] = None,
        pic_phone: Optional[str] = None,
        client_type: Optional[str] = None,
    ) -> Tuple[bool, Optional[DocumentSVC], str]:
        """Check a new SVC and build it without saving it: (success, svc, error_message).

        Address, PIC, phone and client type are this SVC's own (see document_values): None
        takes the client's, '' is left empty.
        """
        if not customer_complaint:
            return False, None, 'Failed: Customer Complaint is required.'
        if not task_description:
            return False, None, 'Failed: Task Description is required.'

        client = db.session.get(ClientSite, client_id)
        if not client:
            return False, None, 'Client/Site not found.'

        parent_ok, parent, parent_err = svc_chain.resolve_parent(continues_svc_id)
        if not parent_ok:
            return False, None, parent_err
        note, note_err = svc_chain.clean_note(continuation_note)
        if note_err:
            return False, None, note_err
        own, own_err = own_values(client, 'svc', site_address=site_address, pic_name=pic_name,
                                  pic_phone=pic_phone, client_type=client_type)
        if own_err:
            return False, None, own_err

        success, doc_no, err_msg = DocumentService.generate_number_and_validate('svc', doc_date, custom_no)
        if not success:
            return False, None, err_msg

        svc = DocumentSVC(
            doc_no=doc_no,
            doc_period=compute_doc_period(doc_date),
            doc_number_text=format_document_number('svc', doc_no, doc_date),
            reference=reference,
            date=doc_date,
            client=client,
            customer_complaint=customer_complaint,
            task_description=task_description,
            notes=notes,
            estimated_calendar_days=estimated_days,
            status=STATUS_ONLINE,
            continues=parent,
            continuation_note=note if parent else None,
            **own,
        )
        return True, svc, ''

    @staticmethod
    def create_svc(*args, **fields) -> Tuple[bool, Optional[DocumentSVC], str]:
        """Create a new SVC (same arguments as build_svc): (success, svc, error_message)."""
        success, svc, err_msg = DocumentService.build_svc(*args, **fields)
        if not success:
            return False, None, err_msg
        db.session.add(svc)
        db.session.commit()
        return True, svc, ''

    @staticmethod
    def set_continuation(svc: DocumentSVC, parent_id_val: Optional[str], note_val: str) -> Tuple[bool, str]:
        """Link an active SVC to the SVC it continues, change the note, or remove the link."""
        if svc.status in FINAL_STATUSES:
            return False, f'An SVC that is {svc.status} cannot be changed.'
        parent_ok, parent, parent_err = svc_chain.resolve_parent(parent_id_val, child=svc)
        if not parent_ok:
            return False, parent_err
        note, note_err = svc_chain.clean_note(note_val)
        if note_err:
            return False, note_err
        svc.continues_svc_id = parent.id if parent else None
        svc.continuation_note = note if parent else None
        db.session.commit()
        if parent is None:
            return True, f'The follow-up link of SVC {svc.display_no} was removed.'
        return True, f'SVC {svc.display_no} is now a follow-up of SVC {parent.display_no}.'

    @staticmethod
    def build_xprj(
        client_id: int,
        doc_date: date,
        custom_no: str,
        customer_complaint: str,
        task_description: str,
        estimated_days: int,
        prj_id_val: Optional[str],
        reference: str,
        site_address: Optional[str],
        notes: str,
        pic_name: Optional[str] = None,
        pic_phone: Optional[str] = None,
    ) -> Tuple[bool, Optional[DocumentXPRJ], str]:
        """Check a new XPRJ and build it without saving it: (success, xprj, error_message).

        Address, PIC and phone are this XPRJ's own (see document_values): None takes the client's.
        """
        if not customer_complaint:
            return False, None, 'Failed: Customer Complaint is required.'
        if not task_description:
            return False, None, 'Failed: Task Description is required.'

        parent_ok, parent_prj_id, parent_err = resolve_parent_prj(prj_id_val)
        if not parent_ok:
            return False, None, parent_err

        client = db.session.get(ClientSite, client_id)
        if not client:
            return False, None, 'Client/Site not found.'
        own, own_err = own_values(client, 'xprj', site_address=site_address, pic_name=pic_name, pic_phone=pic_phone)
        if own_err:
            return False, None, own_err

        success, doc_no, err_msg = DocumentService.generate_number_and_validate('xprj', doc_date, custom_no)
        if not success:
            return False, None, err_msg

        xprj = DocumentXPRJ(
            doc_no=doc_no,
            doc_period=compute_doc_period(doc_date),
            doc_number_text=format_document_number('xprj', doc_no, doc_date),
            date=doc_date,
            client=client,
            reference=reference,
            prj_parent=db.session.get(DocumentPRJ, parent_prj_id) if parent_prj_id else None,
            customer_complaint=customer_complaint,
            task_description=task_description,
            notes=notes,
            estimated_calendar_days=estimated_days,
            status=STATUS_ONLINE,
            **own,
        )
        return True, xprj, ''

    @staticmethod
    def create_xprj(*args, **fields) -> Tuple[bool, Optional[DocumentXPRJ], str]:
        """Create a new XPRJ (same arguments as build_xprj): (success, xprj, error_message)."""
        success, xprj, err_msg = DocumentService.build_xprj(*args, **fields)
        if not success:
            return False, None, err_msg
        db.session.add(xprj)
        db.session.commit()
        return True, xprj, ''

    @staticmethod
    def edit_doc(
        doc: Document,
        doc_type: str,
        client_id: Optional[int],
        site_address: str,
        customer_complaint: str,
        task_description: str,
        estimated_days: str,
        reference: str,
        prj_id_val: Optional[str],
        notes: str
    ) -> Tuple[bool, str]:
        if not customer_complaint:
            return False, 'Failed: Customer Complaint is required and cannot be empty.'
        if not task_description:
            return False, 'Failed: Task Description is required and cannot be empty.'

        try:
            estimated = parse_positive_int(estimated_days, 'Estimated days', default=doc.estimated_calendar_days or 2)
        except ValueError as exc:
            return False, str(exc)

        parent_prj_id = None
        if doc_type.lower() == 'xprj':
            parent_ok, parent_prj_id, parent_err = resolve_parent_prj(prj_id_val, current_prj_id=doc.prj_id)
            if not parent_ok:
                return False, parent_err

        if client_id:
            client = db.session.get(ClientSite, client_id)
            if client:
                if client.id != doc.client_id:
                    take_client_values(doc, client)
                doc.client_id = client.id
                doc.site_address = site_address or client.address or ''
            else:
                return False, 'Client not found.'

        doc.customer_complaint = customer_complaint
        doc.task_description = task_description
        doc.notes = notes
        doc.estimated_calendar_days = estimated

        if doc_type.lower() == 'svc':
            doc.reference = reference
        elif doc_type.lower() == 'xprj':
            doc.reference = reference
            doc.prj_id = parent_prj_id

        db.session.commit()
        return True, ''

    # ------------------------------------------------------------------
    # Status workflow
    # ------------------------------------------------------------------
    @staticmethod
    def update_field(doc: Document, key: str, value: Any) -> Tuple[bool, str]:
        """Save one ✏️ row of an issued document at once: (success, error).

        Only this document changes: never its client and never another document.  The keys are
        the ones apps/documents/panel.py offers; anything else is refused.
        """
        doc_type = doc.document_type
        if doc.status in FINAL_STATUSES:
            return False, f'A document that is {doc.status} cannot be changed.'

        if key == 'client_id':
            client = db.session.get(ClientSite, _int_or_none(value)) if _int_or_none(value) else None
            if client is None:
                return False, 'Client/Site not found.'
            if client.id != doc.client_id:
                doc.client = client
                take_client_values(doc, client)
        elif key in ('site_address', 'pic_name', 'pic_phone') or (key == 'client_type' and doc_type == 'svc'):
            cleaned, error = clean_value(key, value)
            if error:
                return False, error
            setattr(doc, key, cleaned)
        elif key == 'estimated_calendar_days':
            try:
                doc.estimated_calendar_days = parse_positive_int(value, 'Estimated days')
            except ValueError as exc:
                return False, str(exc)
        elif key in TEXT_FIELDS and doc_type in TEXT_FIELDS[key][3]:
            label, limit, required, _types = TEXT_FIELDS[key]
            cleaned = _one_line(value)
            if required and not cleaned:
                return False, f'{label} is required.'
            if len(cleaned) > limit:
                return False, f'{label} must be at most {limit} characters.'
            setattr(doc, key, cleaned)
        elif key in LONG_TEXT_FIELDS and doc_type in LONG_TEXT_FIELDS[key][2]:
            label, required, _types = LONG_TEXT_FIELDS[key]
            cleaned = str(value if value is not None else '').strip()
            if required and not cleaned:
                return False, f'{label} is required.'
            setattr(doc, key, cleaned)
        elif doc_type == 'svc' and key in ('continues_svc_id', 'continuation_note'):
            # The link keeps its own rules (svc_chain); set_continuation saves it.
            parent_val = value if key == 'continues_svc_id' else doc.continues_svc_id
            note_val = value if key == 'continuation_note' else (doc.continuation_note or '')
            if key == 'continuation_note' and doc.continues_svc_id is None:
                return False, 'This SVC does not continue another SVC.'
            ok, message = DocumentService.set_continuation(doc, parent_val, note_val)
            return (True, '') if ok else (False, message)
        elif doc_type == 'xprj' and key == 'prj_id':
            ok, parent_id, error = resolve_parent_prj(value, current_prj_id=doc.prj_id)
            if not ok:
                return False, error
            if parent_id is None:
                return False, 'A parent PRJ is required.'
            doc.prj_id = parent_id
        elif doc_type == 'prj' and key == 'urgency_level':
            doc.urgency_level = 2 if str(value) == '2' else 1
        elif doc_type == 'prj' and key == 'master_project_id':
            project_id = _int_or_none(value)
            project = db.session.get(MasterProject, project_id) if project_id else None
            if project_id and project is None:
                return False, 'Master Project not found.'
            moving = project is not None and project.id != doc.master_project_id
            if moving and project.status not in ASSIGNABLE_PROJECT_STATUSES:
                return False, (f'Master Project "{project.name}" is {project.status}; '
                               'the PRJ cannot be moved into it.')
            if moving and project.status == STATUS_HOLD:
                # Joining a held project pauses the PRJ like holding the project does.
                DocumentService.clear_schedule_from_today(doc)
            doc.master_project = project
        elif doc_type == 'prj' and key in ('items', 'tasks'):
            try:
                rows = parse_prj_items(value) if key == 'items' else parse_prj_tasks(value)
            except ValueError as exc:
                return False, str(exc)
            if key == 'items':
                for existing in list(doc.items):
                    db.session.delete(existing)
                for row in rows:
                    doc.items.append(PRJItem(**row))
            else:
                for existing in list(doc.technician_tasks):
                    db.session.delete(existing)
                for row in rows:
                    doc.technician_tasks.append(PRJTechnicianTask(**row))
        else:
            return False, 'This field cannot be changed.'

        db.session.commit()
        return True, ''

    @staticmethod
    def _pending_final_report(doc: Document) -> Optional[WorkReport]:
        return WorkReport.query.filter_by(
            document_id=doc.id, report_type='final', status='Pending',
        ).order_by(WorkReport.uploaded_at.desc()).first()

    @staticmethod
    def blocks_from_today(doc: Document) -> List[ScheduleBlock]:
        """Schedule blocks of the document that have not ended yet (today included)."""
        today = wib_now().date()
        return [
            block for block in ScheduleBlock.query.filter_by(document_id=doc.id).all()
            if block.start_date + timedelta(days=block.days_duration) > today
        ]

    @staticmethod
    def status_change_impacts(doc: Document, target: str) -> Dict[str, Any]:
        """JSON-safe summary for the confirmation popup shown before Completed/Void/Hold.

        Lists what is still missing (Completed only) and what changes with it (the
        HO of a PRJ, the schedule removed by Hold).  The Master Project is
        never changed here: it is closed on the Master Project page.
        XPRJ documents are independent and are never part of a PRJ's impacts.
        For an SVC follow-up the other SVC of its chain are listed too (see svc_chain);
        ``blocked`` is the reason the popup may not be confirmed, or ''.
        """
        is_prj = doc.document_type == 'prj'
        is_svc = doc.document_type == 'svc'
        impacts = {
            'doc_label': get_doc_label(doc.document_type),
            'doc_no': doc.display_no,
            'target': target,
            'missing': [],
            'cascade': [],
            'blocked': '',
        }
        if target == STATUS_DONE:
            impacts['missing'] = DocumentService._missing_reports(doc)
            if is_prj:
                if not doc.ho.photos:
                    impacts['missing'].append(f'The signed HO {doc.ho.display_no} photo has not been uploaded yet.')
                impacts['cascade'].append(f'HO {doc.ho.display_no} becomes Approved as well.')
            if is_svc:
                impacts['blocked'] = svc_chain.continued_lock_message(doc)
                for member in svc_chain.unfinished_earlier_svc(doc):
                    held = ', on Hold' if member.status == STATUS_HOLD else ''
                    impacts['missing'] += [f'SVC {member.display_no}: {line}'
                                           for line in DocumentService._missing_reports(member)]
                    impacts['cascade'].append(
                        f'SVC {member.display_no} (earlier SVC{held}) becomes Completed as well.')
        elif target == STATUS_VOID and is_prj:
            impacts['cascade'].append(f'HO {doc.ho.display_no} becomes Void as well.')
        elif target == STATUS_VOID and is_svc:
            # Void never spreads: it only cuts this SVC out of its chain.
            if doc.continues is not None:
                impacts['cascade'].append(
                    f'The link to SVC {doc.continues.display_no} is cut; that SVC is no longer labelled Not Completed.')
            if doc.continuation is not None:
                impacts['cascade'].append(
                    f'SVC {doc.continuation.display_no} is no longer a follow-up and stands alone; '
                    'its status does not change.')
        elif target == STATUS_HOLD:
            upcoming = len(DocumentService.blocks_from_today(doc))
            if upcoming:
                impacts['cascade'].append(
                    f'{upcoming} technician schedule blocks from today on are deleted; past schedules are kept.')
            if is_prj:
                impacts['cascade'].append(f'HO {doc.ho.display_no} becomes Hold as well.')
        return impacts

    @staticmethod
    def _missing_reports(doc: Document) -> List[str]:
        report_types = {
            report_type for (report_type,) in
            db.session.query(WorkReport.report_type).filter_by(document_id=doc.id).distinct()
        }
        missing = []
        if 'daily' not in report_types:
            missing.append('No daily report from a technician yet.')
        if 'final' not in report_types:
            missing.append('The final report has not been uploaded yet.')
        return missing

    @staticmethod
    def _complete(doc: Document, approver_id: Optional[int]) -> None:
        now = wib_now()
        WorkReport.query.filter_by(document_id=doc.id, report_type='final', status='Pending').update(
            {'status': 'Approved'}, synchronize_session=False
        )
        doc.status = STATUS_DONE
        if hasattr(doc, 'actual_completion'):
            doc.actual_completion = now.date()
        if doc.document_type == 'prj':
            doc.ho.status = HO_APPROVED
            doc.ho.approved_at = now
            doc.ho.approved_by = approver_id
            doc.ho.completion_date = now.date()

    @staticmethod
    def _void(doc: Document) -> None:
        doc.status = STATUS_VOID
        if hasattr(doc, 'actual_completion') and not doc.actual_completion:
            doc.actual_completion = wib_now().date()
        ScheduleBlock.query.filter_by(document_id=doc.id).delete()
        if doc.document_type == 'prj':
            doc.ho.status = STATUS_VOID
        if doc.document_type == 'svc':
            # A Void SVC keeps no link: the SVC it continued may be continued again,
            # and the SVC continuing it stands alone with its own status.
            doc.continues_svc_id = None
            doc.continuation_note = None
            for child in list(doc.continued_by):
                child.continues_svc_id = None
                child.continuation_note = None

    @staticmethod
    def clear_schedule_from_today(doc: Document) -> None:
        """Remove the document's schedule from today on; days already worked stay as history."""
        today = wib_now().date()
        for block in DocumentService.blocks_from_today(doc):
            if block.start_date >= today:
                db.session.delete(block)
            else:
                block.days_duration = (today - block.start_date).days

    @staticmethod
    def _hold(doc: Document) -> None:
        """Pause the document: its schedule from today on is removed, days already worked stay as history."""
        DocumentService.clear_schedule_from_today(doc)
        doc.status = STATUS_HOLD
        if doc.document_type == 'prj':
            doc.ho.status = STATUS_HOLD

    @staticmethod
    def review_doc(
        doc: Document, action: str, new_status: str,
        approver_id: Optional[int] = None,
    ) -> Tuple[bool, str, str]:
        """Apply an approval (``action='approve'``) or a status change.

        Completed and Void are final.  Approval requires the pending final report (and,
        for a PRJ, the HO photo); choosing Completed from the status dropdown is
        an override the admin confirmed in the popup.
        Returns: (success: bool, status_msg: str, flash_category: str)
        """
        if doc.status in FINAL_STATUSES:
            return False, f'Document {doc.display_no} is {doc.status}, which is final; its status can no longer change.', 'warning'

        is_prj = doc.document_type == 'prj'
        if action == 'approve':
            if not DocumentService._pending_final_report(doc):
                return False, 'The document has no final report awaiting approval.', 'warning'
            if is_prj and not doc.ho.photos:
                return False, 'The photo of the signed HO has not been uploaded yet. A PRJ cannot be approved without it.', 'warning'
            new_status = STATUS_DONE
        elif action:
            return False, 'Invalid action.', 'danger'

        if new_status not in SETTABLE_STATUSES:
            return False, 'Invalid document status.', 'danger'
        if new_status == doc.status:
            return True, f'The status of document {doc.display_no} did not change ({doc.status}).', 'info'
        if new_status == STATUS_HOLD and doc.status != STATUS_ONLINE:
            return False, f'Only Online documents can be put on Hold (current status: {doc.status}).', 'warning'
        if doc.status == STATUS_HOLD and new_status not in STATUSES_AFTER_HOLD:
            return False, 'A held document can only be set back to Online, completed or voided.', 'warning'

        # SVC follow-up: a chain is finished from its newest SVC, which finishes the earlier ones too.
        chain_members = []
        if doc.document_type == 'svc' and new_status == STATUS_DONE:
            refusal = svc_chain.continued_lock_message(doc)
            if refusal:
                return False, refusal, 'warning'
            chain_members = svc_chain.unfinished_earlier_svc(doc)  # Hold ones finish too

        if new_status == STATUS_DONE:
            DocumentService._complete(doc, approver_id)
            for member in chain_members:
                DocumentService._complete(member, approver_id)
        elif new_status == STATUS_VOID:
            DocumentService._void(doc)
        elif new_status == STATUS_HOLD:
            DocumentService._hold(doc)
        else:
            doc.status = new_status
            if is_prj:
                doc.ho.status = new_status

        ho_suffix = ''
        if is_prj and new_status in FINAL_STATUSES + (STATUS_HOLD,):
            ho_suffix = f' HO {doc.ho.display_no} is {doc.ho.status} as well.'
        if chain_members:
            numbers = ', '.join(member.display_no for member in chain_members)
            ho_suffix += f' SVC {numbers} are {new_status} as well.'

        db.session.commit()
        return True, f'Document {doc.display_no} is now "{doc.status}".{ho_suffix}', 'success'
