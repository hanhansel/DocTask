"""SVC follow-up: one SVC continues an earlier one, forming a chain X <- Y <- Z.

Rules:
- A link never changes a status.  "Not Completed" is a label derived from the link:
  an SVC that a live (non-Void) SVC continues (DocumentSVC.is_continued).
- A new link may point at an Online or Pending Approval SVC of any client (a client may
  be registered twice) that no live SVC continues yet, so a chain is one line.
- A chain is finished from its newest SVC only: Completed or Approve there finishes every
  earlier unfinished SVC too, Hold ones included, after a confirmation popup.  An
  SVC that is continued cannot be finished on its own.
- Void never spreads: it cuts the voided SVC out of the chain.  The SVC it continued
  loses its label, the SVC continuing it stands alone; their statuses stay.
- Hold and Pending Approval stay per SVC.
"""
from typing import List, Optional, Tuple

from apps.models import (
    db, Document, DocumentSVC, CONTINUATION_NOTE_MAX,
    STATUS_ONLINE, STATUS_PENDING, STATUS_VOID, FINAL_STATUSES,
)

# Statuses of an SVC a new link may point at.
CONTINUABLE_STATUSES = (STATUS_ONLINE, STATUS_PENDING)


def later_svc(svc: DocumentSVC) -> List[DocumentSVC]:
    """Every live SVC that continues ``svc``, directly or further down the chain."""
    found, queue, seen = [], list(svc.continued_by), {svc.id}
    while queue:
        current = queue.pop(0)
        if current.id in seen or current.status == STATUS_VOID:
            continue
        seen.add(current.id)
        found.append(current)
        queue.extend(current.continued_by)
    return found


def earlier_svc(svc: DocumentSVC) -> List[DocumentSVC]:
    """The SVC ``svc`` continues, then the one that one continues, and so on (nearest first)."""
    found, seen, current = [], {svc.id}, svc.continues
    while current is not None and current.id not in seen:
        seen.add(current.id)
        found.append(current)
        current = current.continues
    return found


def chain_of(svc: DocumentSVC) -> List[DocumentSVC]:
    """The whole chain ``svc`` belongs to, oldest first; just [svc] when it has no links."""
    head = (earlier_svc(svc) or [svc])[-1]
    return [head] + later_svc(head)


def unfinished_earlier_svc(svc: DocumentSVC) -> List[DocumentSVC]:
    """The earlier SVC that are not Completed or Void yet: they finish together with ``svc``."""
    return [member for member in earlier_svc(svc) if member.status not in FINAL_STATUSES]


def continued_lock_message(svc: DocumentSVC) -> str:
    """Why ``svc`` cannot be finished on its own, or '' when nothing continues it."""
    if not getattr(svc, 'is_continued', False):
        return ''
    newest = chain_of(svc)[-1]
    return (f'SVC {svc.display_no} is continued by SVC {svc.continuation.display_no}; '
            f'it is completed together with SVC {newest.display_no}.')


def continued_ids_select():
    """SELECT of the ids of SVC that a live SVC continues (the Not Completed ones).

    Built on aliased tables so it never gets correlated with an outer query on the same tables.
    """
    child_svc = DocumentSVC.__table__.alias('continuing_svc')
    child_doc = Document.__table__.alias('continuing_doc')
    return (
        db.select(child_svc.c.continues_svc_id)
        .select_from(child_svc.join(child_doc, child_doc.c.id == child_svc.c.id))
        .where(child_svc.c.continues_svc_id.isnot(None), child_doc.c.status != STATUS_VOID)
    )


def continued_ids(ids) -> set:
    """Which of ``ids`` are continued by a live SVC (one query for a page of a list)."""
    ids = [doc_id for doc_id in ids if doc_id]
    if not ids:
        return set()
    sub = continued_ids_select().subquery()
    return {doc_id for (doc_id,) in db.session.query(sub.c.continues_svc_id).filter(sub.c.continues_svc_id.in_(ids))}


def parent_candidates(for_svc: Optional[DocumentSVC] = None) -> List[DocumentSVC]:
    """SVC a new link may point at: Online or Pending Approval and not continued yet, newest first.

    For an existing SVC its own later SVC are left out (no loops) and its current
    parent stays listed, so the popup can keep it while changing the note.
    """
    query = DocumentSVC.query.filter(
        DocumentSVC.status.in_(CONTINUABLE_STATUSES),
        DocumentSVC.id.notin_(continued_ids_select()),
    )
    if for_svc is not None:
        query = query.filter(DocumentSVC.id != for_svc.id)
    candidates = query.order_by(DocumentSVC.id.desc()).all()
    if for_svc is not None:
        excluded = {member.id for member in later_svc(for_svc)}
        candidates = [svc for svc in candidates if svc.id not in excluded]
        current = for_svc.continues
        if current is not None and current not in candidates:
            candidates.insert(0, current)
    return candidates


def clean_note(raw) -> Tuple[Optional[str], str]:
    """(note or None, error) for the optional short note of a link."""
    note = ' '.join(str(raw or '').split())
    if len(note) > CONTINUATION_NOTE_MAX:
        return None, f'The follow-up note must be at most {CONTINUATION_NOTE_MAX} characters.'
    return note or None, ''


def resolve_parent(parent_id_val, child: Optional[DocumentSVC] = None) -> Tuple[bool, Optional[DocumentSVC], str]:
    """Validate the SVC a new or existing SVC continues: (ok, parent or None, error)."""
    if parent_id_val in (None, ''):
        return True, None, ''
    try:
        parent_id = int(parent_id_val)
    except (TypeError, ValueError):
        return False, None, 'The SVC to continue is not valid.'
    parent = db.session.get(DocumentSVC, parent_id)
    if parent is None:
        return False, None, 'The SVC to continue was not found.'
    if child is not None:
        if parent.id == child.id:
            return False, None, 'An SVC cannot continue itself.'
        if parent.id == child.continues_svc_id:
            return True, parent, ''  # same link, only the note changes
        if parent.id in {member.id for member in later_svc(child)}:
            return False, None, f'SVC {parent.display_no} is a follow-up of this SVC; choose another SVC.'
    if parent.status not in CONTINUABLE_STATUSES:
        return False, None, (f'SVC {parent.display_no} is {parent.status}; '
                             'only Online or Pending Approval SVC can be continued.')
    other = parent.continuation
    if other is not None and (child is None or other.id != child.id):
        return False, None, f'SVC {parent.display_no} is already continued by SVC {other.display_no}.'
    return True, parent, ''
