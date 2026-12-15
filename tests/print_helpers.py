"""A plain print template for tests that look at a printout.

The app has no built-in printouts (an uploaded template is required), so tests that check
what a document prints activate this one first.  It prints every value those tests look for.
"""
import tempfile
from pathlib import Path

from apps.models import db, SystemSetting

DOCUMENT_TEMPLATE = (
    "<div>{{ doc.display_no }}|{{ doc.client.company_name }}|{{ doc.client.address }}|"
    "{{ doc.client.pic_name }}|{{ doc.client.pic_phone }}|{{ doc.client.client_type }}|"
    "{{ doc.site_address }}|{{ doc.customer_complaint }}|{{ doc.task_description }}|"
    "{{ doc.title }}|{{ doc.so_number }}|"
    "{% if doc.prj_parent %}{{ doc.prj_parent.display_no }}{% endif %}|"
    "{% for item in doc.items %}{{ item.description }} {{ item.qty }} {{ item.uom }};{% endfor %}</div>"
)
HO_TEMPLATE = (
    "<div>{{ ho.display_no }}|{{ ho.prj.display_no }}|{{ ho.prj.site_address }}|"
    "{{ ho.prj.client.company_name }}|{{ ho.prj.client.address }}</div>"
)


def use_test_print_templates(app):
    """Activate the test template for every document type; returns the folder to clean up."""
    folder = tempfile.TemporaryDirectory()
    app.config['PRINT_TEMPLATE_FOLDER'] = folder.name
    with app.app_context():
        for doc_type in ('svc', 'xprj', 'prj', 'ho'):
            name = f'test_{doc_type}.html'
            source = HO_TEMPLATE if doc_type == 'ho' else DOCUMENT_TEMPLATE
            (Path(folder.name) / name).write_text(source, encoding='utf-8')
            SystemSetting.set_val(f'print_template_{doc_type}', name, category='print_template')
        db.session.commit()
    return folder
