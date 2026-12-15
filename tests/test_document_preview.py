"""Create Document shows a preview (form on the left, printout on the right) before Issue."""

import json
import os
import tempfile
import unittest

from werkzeug.security import generate_password_hash

from run import create_app
from print_helpers import use_test_print_templates
from apps.models import (
    db, User, Role, ClientSite, MasterProject, Document, DocumentSVC, DocumentPRJ, HO, wib_now,
    ALL_MENUS, ROLE_STAFF,
)
from apps.services import svc_chain
from apps.services.document_service import DocumentService


class DocumentPreviewTests(unittest.TestCase):
    def setUp(self):
        self.original_env = {key: os.environ.get(key) for key in ('DATABASE_URL', 'APP_ENV')}
        os.environ['DATABASE_URL'] = 'sqlite:///:memory:'
        os.environ['APP_ENV'] = 'testing'
        self.app = create_app()
        if not self.app.config['SQLALCHEMY_DATABASE_URI'].startswith('sqlite'):
            raise RuntimeError('Tests must use SQLite, not the server database (doctask_db).')
        self.app.config['TESTING'] = True
        self.app.config['WTF_CSRF_ENABLED'] = False
        self.upload_dir = tempfile.TemporaryDirectory()
        self.app.config['UPLOAD_FOLDER'] = self.upload_dir.name
        self.client = self.app.test_client()
        self.today = wib_now().date()
        with self.app.app_context():
            db.create_all()
            self.admin_id = self._user('admin@example.test', menus=ALL_MENUS)
            self.outsider_id = self._user('outsider@example.test', menus=[])
            site = ClientSite(company_name='Site X', address='Jl. A', client_type='On-Call')
            db.session.add(site)
            db.session.commit()
            self.client_id = site.id
        self._login(self.admin_id)

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
        for key, value in self.original_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.upload_dir.cleanup()

    # ---------- helpers ----------
    def _user(self, email, menus):
        role = Role.query.filter_by(code=ROLE_STAFF).one()
        user = User(name=email.split('@')[0], email=email, username=email.split('@')[0],
                    password=generate_password_hash('rahasia123'), role_id=role.id, menus=menus)
        db.session.add(user)
        db.session.commit()
        return user.id

    def _login(self, user_id):
        with self.client.session_transaction() as session:
            session['user_id'] = user_id

    def _svc_form(self, **overrides):
        form = {
            'doc_type': 'svc', 'client_id': str(self.client_id), 'doc_date': self.today.isoformat(),
            'doc_no': '', 'customer_complaint': 'AC bocor', 'task_description': 'Cek freon',
            'estimated_calendar_days': '2', 'reference': 'REF-1', 'notes': '',
        }
        form.update(overrides)
        return form

    def _prj_form(self, **overrides):
        form = {
            'doc_type': 'prj', 'client_id': str(self.client_id), 'doc_date': self.today.isoformat(),
            'doc_no': '', 'prj_title': 'Pasang CCTV', 'prj_so_number': 'SO-1',
            'prj_estimated_calendar_days': '3', 'prj_urgency_level': '2',
            'prj_notes': '', 'master_project_id': '',
            'prj_items_json': json.dumps([{'description': 'Kamera Outdoor', 'qty': 4, 'uom': 'Unit'}]),
            'prj_tasks_json': json.dumps([{'description': 'Pasang kamera'}]),
        }
        form.update(overrides)
        return form

    def _preview(self, form):
        response = self.client.post('/documents/generator/preview', data=form)
        self.assertEqual(response.status_code, 200)
        return response.get_json()

    @staticmethod
    def _row(data, label):
        return next(row['value'] for row in data['rows'] if row['label'] == label)

    def _make_svc(self):
        ok, svc, error = DocumentService.create_svc(
            client_id=self.client_id, doc_date=self.today, custom_no='', customer_complaint='AC mati',
            task_description='Cek', estimated_days=2, reference='', site_address='', notes='')
        self.assertTrue(ok, error)
        return svc

    # ---------- tests ----------
    def test_generator_page_has_the_preview_popup(self):
        page = self.client.get('/documents/generator').get_data(as_text=True)
        self.assertIn('id="documentPreviewModal"', page)
        self.assertIn('/documents/generator/preview', page)
        self.assertIn('Back to Edit', page)

    def test_svc_preview_shows_form_and_printout_without_saving(self):
        self.addCleanup(use_test_print_templates(self.app).cleanup)
        data = self._preview(self._svc_form())
        self.assertTrue(data['ok'], data)
        with self.app.app_context():
            self.assertEqual(Document.query.count(), 0)
        number = self._row(data, 'Document Number')
        self.assertIn(number, data['title'])
        self.assertEqual(self._row(data, 'Document Type'), 'SVC')
        self.assertEqual(self._row(data, 'Client / Site'), 'Site X')
        self.assertEqual(self._row(data, 'Client Type'), 'On-Call')
        self.assertEqual(self._row(data, 'Client / Site Address'), 'Jl. A')
        self.assertEqual(self._row(data, 'Reference Number'), 'REF-1')
        self.assertEqual(self._row(data, 'Follow-up of SVC'), '-')
        self.assertEqual(self._row(data, 'Customer Complaint / Request'), 'AC bocor')
        self.assertIn(number, data['html'])
        self.assertIn('AC bocor', data['html'])
        self.assertEqual(data['print_error'], '')

    def test_preview_number_is_the_number_issue_gives(self):
        data = self._preview(self._svc_form())
        response = self.client.post('/documents/generator', data=self._svc_form())
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            svc = DocumentSVC.query.one()
            self.assertEqual(svc.display_no, self._row(data, 'Document Number'))
            self.assertEqual(svc.client_id, self.client_id)

    def test_preview_refuses_what_issue_refuses(self):
        data = self._preview(self._svc_form(client_id=''))
        self.assertFalse(data['ok'])
        self.assertIn('please choose a valid client', data['error'])

        data = self._preview(self._svc_form(customer_complaint='  '))
        self.assertFalse(data['ok'])
        self.assertIn('Customer Complaint is required', data['error'])

        with self.app.app_context():
            self._make_svc()
        data = self._preview(self._svc_form(doc_no='1'))
        self.assertFalse(data['ok'])
        self.assertIn('cannot be used', data['error'])

        data = self._preview(self._prj_form(prj_items_json='[]'))
        self.assertFalse(data['ok'])
        self.assertIn('At least one work', data['error'])

    def test_svc_follow_up_preview_prints_the_line_and_leaves_the_parent_alone(self):
        self.addCleanup(use_test_print_templates(self.app).cleanup)
        with self.app.app_context():
            parent = self._make_svc()
            parent_id, parent_no = parent.id, parent.display_no
        data = self._preview(self._svc_form(continues_svc_id=str(parent_id), continuation_note='Ganti kompresor'))
        self.assertTrue(data['ok'], data)
        self.assertEqual(self._row(data, 'Follow-up of SVC'), f'{parent_no} (Site X)')
        self.assertEqual(self._row(data, 'Follow-up Note'), 'Ganti kompresor')
        self.assertIn(f'##Follow-up of SVC {parent_no} - Ganti kompresor##', data['html'])
        with self.app.app_context():
            self.assertEqual(DocumentSVC.query.count(), 1)
            self.assertEqual(svc_chain.continued_ids([parent_id]), set())
            self.assertFalse(db.session.get(DocumentSVC, parent_id).is_continued)

    def test_prj_preview_lists_items_and_saves_no_prj_or_ho(self):
        self.addCleanup(use_test_print_templates(self.app).cleanup)
        with self.app.app_context():
            project = MasterProject(name='Gedung Baru', client_id=self.client_id, status='Hold')
            db.session.add(project)
            db.session.commit()
            project_id = project.id
        data = self._preview(self._prj_form(master_project_id=str(project_id)))
        self.assertTrue(data['ok'], data)
        self.assertEqual(self._row(data, 'Work Items'), ['Kamera Outdoor — 4 Unit'])
        self.assertEqual(self._row(data, 'Technician Tasks'), ['Pasang kamera'])
        self.assertEqual(self._row(data, 'Urgency'), 'Urgent')
        self.assertEqual(self._row(data, 'Master Project'), 'Gedung Baru (Site X) · Hold')
        self.assertIn('Pasang CCTV', data['html'])
        self.assertIn('Kamera Outdoor', data['html'])
        with self.app.app_context():
            self.assertEqual(DocumentPRJ.query.count(), 0)
            self.assertEqual(HO.query.count(), 0)
            self.assertEqual(db.session.get(MasterProject, project_id).prjs, [])

    def test_xprj_preview_shows_its_parent_prj(self):
        self.addCleanup(use_test_print_templates(self.app).cleanup)
        with self.app.app_context():
            ok, prj, error = DocumentService.create_prj(
                client_id=self.client_id, title='Induk', so_number='SO-9', doc_date=self.today,
                estimated_days=2, master_project_id=None, custom_no='', urgency_level='1', notes='',
                items_data=[{'description': 'Kabel', 'qty': 1, 'uom': 'Roll', 'display_order': 1}],
                tasks_data=[])
            self.assertTrue(ok, error)
            prj_id, prj_no = prj.id, prj.display_no
        data = self._preview(self._svc_form(doc_type='xprj', prj_id=str(prj_id), xprj_reference='REF-T',
                                            reference='', estimated_calendar_days_xprj='1'))
        self.assertTrue(data['ok'], data)
        self.assertEqual(self._row(data, 'Document Type'), 'XPRJ')
        self.assertEqual(self._row(data, 'Parent PRJ'), f'{prj_no} (Site X)')
        self.assertEqual(self._row(data, 'Reference Number'), 'REF-T')
        self.assertEqual(self._row(data, 'Estimated Days'), '1 day')
        self.assertIn(prj_no, data['html'])
        with self.app.app_context():
            self.assertEqual(Document.query.filter_by(document_type='xprj').count(), 0)
            self.assertEqual(db.session.get(DocumentPRJ, prj_id).xprj_children, [])

    def test_preview_needs_the_documents_menu(self):
        self._login(self.outsider_id)
        response = self.client.post('/documents/generator/preview', data=self._svc_form())
        self.assertIn(response.status_code, (302, 403))
        self.assertIsNone(response.get_json(silent=True))


if __name__ == '__main__':
    unittest.main()
