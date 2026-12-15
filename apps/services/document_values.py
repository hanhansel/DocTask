"""A document's own address, PIC, phone and (SVC) client type.

The client only gives the starting values: a document copies them when it is made
(models.give_new_documents_their_client_values) and afterwards they change only on that
document.  Editing a client never changes its documents, and editing a document never
changes its client or any other document.
"""
from apps.models import (
    db, ClientSite, Document, DocumentSVC, SystemSetting,
    CLIENT_TYPE_MAX, PIC_NAME_MAX, PIC_PHONE_MAX,
)

# Set once every document that had no values of its own has been given its client's values.
FILLED_SETTING = 'document_client_values_filled'

# Field -> (label, maximum length or None).
VALUE_FIELDS = {
    'site_address': ('Address', None),
    'pic_name': ('PIC', PIC_NAME_MAX),
    'pic_phone': ('PIC Phone', PIC_PHONE_MAX),
    'client_type': ('Client Type', CLIENT_TYPE_MAX),
}


def clean_value(field, raw):
    """(value, error) for one of the document's own values: '' when left empty."""
    if field == 'site_address':
        value = str(raw or '').strip()
    else:
        value = ' '.join(str(raw or '').split())
    label, limit = VALUE_FIELDS[field]
    if limit and len(value) > limit:
        return None, f'{label} must be at most {limit} characters.'
    return value, ''


def fill_existing_documents():
    """Once: give documents without values of their own their client's values.

    Runs at startup.  Imported data without the setting is filled at the next start; after
    that, values that were emptied on purpose are left alone.
    """
    if SystemSetting.get_val(FILLED_SETTING, '') == '1':
        return False
    documents = Document.__table__
    clients = ClientSite.__table__
    svc = DocumentSVC.__table__

    def from_client(column):
        return db.func.coalesce(
            db.select(column).where(clients.c.id == documents.c.client_id).scalar_subquery(), '')

    db.session.execute(documents.update().where(documents.c.pic_name.is_(None))
                       .values(pic_name=from_client(clients.c.pic_name)))
    db.session.execute(documents.update().where(documents.c.pic_phone.is_(None))
                       .values(pic_phone=from_client(clients.c.pic_phone)))
    # An empty address is filled from the client too, so every document prints an address.
    db.session.execute(documents.update()
                       .where(db.or_(documents.c.site_address.is_(None), documents.c.site_address == ''))
                       .values(site_address=from_client(clients.c.address)))
    svc_client_type = (
        db.select(clients.c.client_type)
        .select_from(documents.join(clients, clients.c.id == documents.c.client_id))
        .where(documents.c.id == svc.c.id)
        .scalar_subquery()
    )
    db.session.execute(svc.update().where(svc.c.client_type.is_(None))
                       .values(client_type=db.func.coalesce(svc_client_type, '')))
    SystemSetting.set_val(FILLED_SETTING, '1', category='system',
                          description='Documents have their own address, PIC and client type.')
    db.session.commit()
    return True
