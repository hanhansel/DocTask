"""A document's own address, PIC, phone and (SVC) client type, and the ✏️ rows that change them.

The client only gives the starting values: editing a document never changes its client or any
other document, and editing a client never changes the documents it already has.
"""

import json
import os
import tempfile
import unittest

from openpyxl import load_workbook
from werkzeug.security import generate_password_hash

from run import create_app
from print_helpers import use_test_print_templates
from apps.models import (
    db, User, Role, ClientSite, MasterProject, Document, DocumentSVC, DocumentPRJ, SystemSetting, wib_now,
    ALL_MENUS, MENU_STORAGE, ROLE_STAFF,
)
from apps.scheduling.engine_input import document_urgency
from apps.services import export_service
from apps.services.document_service import DocumentService
from apps.services.document_values import FILLED_SETTING, fill_existing_documents


class DocumentValuesTests(unittest.TestCase):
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
            self.admin_id = self._user('admin@example.test', ALL_MENUS)
            self.viewer_id = self._user('viewer@example.test', [MENU_STORAGE])
            mc = ClientSite(company_name='PT Gedung', address='Jl. A', client_type='Contract',
                            pic_name='Budi', pic_phone='0811')
            other = ClientSite(company_name='PT Lain', address='Jl. Lain', client_type='On-Call',
                               pic_name='Citra', pic_phone='0822')
            db.session.add_all([mc, other])
            db.session.commit()
            self.mc_id, self.other_id = mc.id, other.id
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

    def _svc(self, client_id=None, **own):
        ok, svc, error = DocumentService.create_svc(
            client_id=client_id or self.mc_id, doc_date=self.today, custom_no='', customer_complaint='AC mati',
            task_description='Cek', estimated_days=2, reference='', site_address=own.pop('site_address', None),
            notes='', **own)
        self.assertTrue(ok, error)
        return svc.id

    def _prj(self, project_id=None):
        ok, prj, error = DocumentService.create_prj(
            client_id=self.mc_id, title='Pasang CCTV', so_number='SO-1', doc_date=self.today, estimated_days=2,
            master_project_id=project_id, custom_no='', urgency_level='1', notes='',
            items_data=[{'description': 'Kamera', 'qty': 2, 'uom': 'Unit', 'display_order': 1}], tasks_data=[])
        self.assertTrue(ok, error)
        return prj.id

    def _save(self, doc_type, doc_id, key, value):
        response = self.client.post(f'/documents/{doc_type}/{doc_id}/field', data=json.dumps({'key': key, 'value': value}),
                                    content_type='application/json')
        return response.get_json()

    @staticmethod
    def _rows(data):
        return {row['key']: row for row in data['rows']}

    # ---------- a new document copies its client's values ----------
    def test_a_new_document_copies_the_client_and_keeps_its_copy(self):
        with self.app.app_context():
            svc_id = self._svc()
            svc = db.session.get(DocumentSVC, svc_id)
            self.assertEqual((svc.site_address, svc.pic_name, svc.pic_phone, svc.client_type),
                             ('Jl. A', 'Budi', '0811', 'Contract'))
            client = db.session.get(ClientSite, self.mc_id)
            client.pic_name, client.pic_phone, client.address = 'Dewi', '0899', 'Jl. Baru'
            db.session.commit()
            svc = db.session.get(DocumentSVC, svc_id)
            self.assertEqual((svc.site_address, svc.pic_name, svc.pic_phone), ('Jl. A', 'Budi', '0811'))

    def test_a_document_made_directly_still_gets_the_client_values(self):
        with self.app.app_context():
            doc = DocumentSVC(doc_no=90, doc_period='2026', date=self.today, client_id=self.other_id,
                              status='Online', customer_complaint='x', task_description='y')
            db.session.add(doc)
            db.session.commit()
            doc = db.session.get(DocumentSVC, doc.id)
            self.assertEqual((doc.site_address, doc.pic_name, doc.pic_phone, doc.client_type),
                             ('Jl. Lain', 'Citra', '0822', 'On-Call'))

    def test_issue_keeps_the_values_edited_in_the_preview_for_that_document_only(self):
        self.addCleanup(use_test_print_templates(self.app).cleanup)
        with self.app.app_context():
            earlier_id = self._svc()
        form = {
            'doc_type': 'svc', 'client_id': str(self.mc_id), 'doc_date': self.today.isoformat(), 'doc_no': '',
            'customer_complaint': 'AC bocor', 'task_description': 'Cek', 'estimated_calendar_days': '2',
            'reference': '', 'notes': '', 'site_address': 'Jl. B', 'pic_name': 'Andi', 'pic_phone': '0855',
            'client_type': 'On-Call',
        }
        preview = self.client.post('/documents/generator/preview', data=form).get_json()
        self.assertTrue(preview['ok'], preview)
        rows = self._rows(preview)
        self.assertEqual((rows['site_address']['value'], rows['pic_name']['value'], rows['client_type']['value']),
                         ('Jl. B', 'Andi', 'On-Call'))
        self.assertIn('Andi', preview['html'])
        self.assertEqual(self.client.post('/documents/generator', data=form).status_code, 302)
        with self.app.app_context():
            new = DocumentSVC.query.filter(DocumentSVC.id != earlier_id).one()
            self.assertEqual((new.site_address, new.pic_name, new.pic_phone, new.client_type),
                             ('Jl. B', 'Andi', '0855', 'On-Call'))
            client = db.session.get(ClientSite, self.mc_id)
            self.assertEqual((client.address, client.pic_name, client.pic_phone, client.client_type),
                             ('Jl. A', 'Budi', '0811', 'Contract'))
            earlier = db.session.get(DocumentSVC, earlier_id)
            self.assertEqual((earlier.pic_name, earlier.client_type), ('Budi', 'Contract'))

    def test_only_an_svc_has_its_own_client_type(self):
        with self.app.app_context():
            prj_id = self._prj()
        page = self.client.get(f'/documents/view/prj/{prj_id}').get_data(as_text=True)
        self.assertNotRegex(page, r'"key":\s*"client_type"')
        data = self._save('prj', prj_id, 'client_type', 'On-Call')
        self.assertFalse(data['ok'])

    # ---------- the ✏️ rows of the detail page ----------
    def test_a_pencil_saves_at_once_for_that_document_only(self):
        self.addCleanup(use_test_print_templates(self.app).cleanup)
        with self.app.app_context():
            svc_id, sibling_id = self._svc(), self._svc()
        page = self.client.get(f'/documents/view/svc/{svc_id}').get_data(as_text=True)
        self.assertIn('id="documentPanel"', page)
        self.assertRegex(page, r'"key":\s*"pic_name"')
        data = self._save('svc', svc_id, 'pic_name', '  Andi  Wijaya ')
        self.assertTrue(data['ok'], data)
        self.assertEqual(self._rows(data)['pic_name']['value'], 'Andi Wijaya')
        self.assertFalse(data['reload'])
        self.assertTrue(self._save('svc', svc_id, 'site_address', 'Jl. B\nLantai 2')['ok'])
        with self.app.app_context():
            svc = db.session.get(DocumentSVC, svc_id)
            self.assertEqual((svc.pic_name, svc.site_address), ('Andi Wijaya', 'Jl. B\nLantai 2'))
            self.assertEqual(db.session.get(DocumentSVC, sibling_id).pic_name, 'Budi')
            self.assertEqual(db.session.get(ClientSite, self.mc_id).pic_name, 'Budi')
        printout = self.client.get(f'/documents/print/svc/{svc_id}').get_data(as_text=True)
        self.assertIn('Andi Wijaya', printout)
        self.assertNotIn('Budi', printout)

    def test_a_new_client_brings_its_values(self):
        with self.app.app_context():
            svc_id = self._svc(pic_name='Andi')
        page = self.client.get(f'/documents/view/svc/{svc_id}').get_data(as_text=True)
        self.assertIn('Change the client?', page)
        data = self._save('svc', svc_id, 'client_id', self.other_id)
        self.assertTrue(data['ok'], data)
        with self.app.app_context():
            svc = db.session.get(DocumentSVC, svc_id)
            self.assertEqual((svc.client_id, svc.site_address, svc.pic_name, svc.pic_phone, svc.client_type),
                             (self.other_id, 'Jl. Lain', 'Citra', '0822', 'On-Call'))
        self.assertFalse(self._save('svc', svc_id, 'client_id', 9999)['ok'])

    def test_an_emptied_value_stays_empty(self):
        with self.app.app_context():
            svc_id = self._svc()
        self.assertTrue(self._save('svc', svc_id, 'site_address', '')['ok'])
        self.assertTrue(self._save('svc', svc_id, 'pic_phone', '')['ok'])
        with self.app.app_context():
            self.assertFalse(fill_existing_documents())  # already done once: it never refills
            svc = db.session.get(DocumentSVC, svc_id)
            self.assertEqual((svc.site_address, svc.pic_phone), ('', ''))
        printout = self.client.get(f'/documents/print/svc/{svc_id}').get_data(as_text=True)
        self.assertNotIn('Jl. A', printout)
        self.assertNotIn('0811', printout)

    def test_the_svc_type_decides_urgency_not_the_client(self):
        with self.app.app_context():
            svc_id = self._svc()
            self.assertEqual(document_urgency(db.session.get(DocumentSVC, svc_id)), 'urgent')
        self.assertTrue(self._save('svc', svc_id, 'client_type', 'On-Call')['ok'])
        with self.app.app_context():
            svc = db.session.get(DocumentSVC, svc_id)
            self.assertEqual(document_urgency(svc), 'normal')
            self.assertTrue(svc.client.is_contract)

    def test_wrong_values_are_refused(self):
        with self.app.app_context():
            svc_id, prj_id = self._svc(), self._prj()
        for key, value, message in [
            ('customer_complaint', '  ', 'is required'),
            ('estimated_calendar_days', '0', 'at least 1'),
            ('pic_phone', '9' * 60, 'at most 50'),
            ('doc_no', '5', 'cannot be changed'),
            ('status', 'Completed', 'cannot be changed'),
        ]:
            data = self._save('svc', svc_id, key, value)
            self.assertFalse(data['ok'], key)
            self.assertIn(message, data['error'])
        self.assertIn('At least one', self._save('prj', prj_id, 'items', [])['error'])
        self.assertIn('is required', self._save('prj', prj_id, 'so_number', '')['error'])

    def test_prj_items_and_tasks_are_replaced(self):
        with self.app.app_context():
            prj_id = self._prj()
        data = self._save('prj', prj_id, 'items', [{'description': 'NVR', 'qty': 1, 'uom': 'Unit'},
                                                    {'description': 'Kabel', 'qty': 50, 'uom': 'Meter'}])
        self.assertTrue(data['ok'], data)
        self.assertEqual(self._rows(data)['items']['value'], ['NVR — 1 Unit', 'Kabel — 50 Meter'])
        self.assertTrue(self._save('prj', prj_id, 'tasks', ['Tarik kabel', ''])['ok'])
        with self.app.app_context():
            prj = db.session.get(DocumentPRJ, prj_id)
            self.assertEqual(sorted(item.description for item in prj.items), ['Kabel', 'NVR'])
            self.assertEqual([task.description for task in prj.technician_tasks], ['Tarik kabel'])
            self.assertEqual(len(prj.ho.items), 2)

    def test_moving_into_a_held_project_asks_first_and_reloads(self):
        with self.app.app_context():
            held = MasterProject(name='Gedung Hold', client_id=self.mc_id, status='Hold')
            db.session.add(held)
            db.session.commit()
            held_id = held.id
            prj_id = self._prj()
        page = self.client.get(f'/documents/view/prj/{prj_id}').get_data(as_text=True)
        self.assertIn('Move to a Master Project on Hold?', page)
        data = self._save('prj', prj_id, 'master_project_id', held_id)
        self.assertTrue(data['ok'], data)
        self.assertTrue(data['reload'])
        with self.app.app_context():
            self.assertEqual(db.session.get(DocumentPRJ, prj_id).master_project_id, held_id)

    def test_finished_documents_and_read_only_users_get_no_pencils(self):
        with self.app.app_context():
            svc_id = self._svc()
            db.session.get(DocumentSVC, svc_id).status = 'Completed'
            db.session.commit()
            open_id = self._svc()
        page = self.client.get(f'/documents/view/svc/{svc_id}').get_data(as_text=True)
        self.assertIn('id="documentPanel"', page)
        self.assertNotRegex(page, r'"edit":\s*\{')
        self.assertIn('cannot be changed', self._save('svc', svc_id, 'pic_name', 'Andi')['error'])
        self._login(self.viewer_id)
        page = self.client.get(f'/documents/view/svc/{open_id}').get_data(as_text=True)
        self.assertNotRegex(page, r'"edit":\s*\{')
        response = self.client.post(f'/documents/svc/{open_id}/field', data=json.dumps({'key': 'pic_name', 'value': 'X'}),
                                    content_type='application/json')
        self.assertNotEqual(response.status_code, 200)
        with self.app.app_context():
            self.assertEqual(db.session.get(DocumentSVC, open_id).pic_name, 'Budi')

    def test_the_svc_link_is_changed_with_its_pencil(self):
        with self.app.app_context():
            parent_id, svc_id = self._svc(), self._svc()
        data = self._save('svc', svc_id, 'continues_svc_id', parent_id)
        self.assertTrue(data['ok'], data)
        self.assertTrue(data['reload'])
        self.assertIn('continuation_note', self._rows(data))
        self.assertTrue(self._save('svc', svc_id, 'continuation_note', 'Ganti kompresor')['ok'])
        page = self.client.get(f'/documents/view/svc/{svc_id}').get_data(as_text=True)
        self.assertIn('Remove the follow-up link?', page)
        self.assertTrue(self._save('svc', svc_id, 'continues_svc_id', '')['ok'])
        with self.app.app_context():
            svc = db.session.get(DocumentSVC, svc_id)
            self.assertEqual((svc.continues_svc_id, svc.continuation_note), (None, None))

    # ---------- documents from before this release ----------
    def test_old_documents_get_their_clients_values_once(self):
        with self.app.app_context():
            svc_id, prj_id = self._svc(), self._prj()
            documents = Document.__table__
            db.session.execute(documents.update().values(pic_name=None, pic_phone=None, site_address=''))
            db.session.execute(DocumentSVC.__table__.update().values(client_type=None))
            SystemSetting.query.filter_by(key=FILLED_SETTING).delete()
            db.session.commit()
            self.assertTrue(fill_existing_documents())
            db.session.expire_all()
            svc, prj = db.session.get(DocumentSVC, svc_id), db.session.get(DocumentPRJ, prj_id)
            self.assertEqual((svc.site_address, svc.pic_name, svc.pic_phone, svc.client_type),
                             ('Jl. A', 'Budi', '0811', 'Contract'))
            self.assertEqual((prj.site_address, prj.pic_name, prj.pic_phone), ('Jl. A', 'Budi', '0811'))
            self.assertFalse(fill_existing_documents())

    # ---------- printouts and exports ----------
    def test_the_ho_prints_its_prjs_address(self):
        self.addCleanup(use_test_print_templates(self.app).cleanup)
        with self.app.app_context():
            prj_id = self._prj()
        self.assertTrue(self._save('prj', prj_id, 'site_address', 'Gudang Timur')['ok'])
        with self.app.app_context():
            ho_id = db.session.get(DocumentPRJ, prj_id).ho.id
        printout = self.client.get(f'/documents/print/ho/{ho_id}').get_data(as_text=True)
        self.assertIn('Gudang Timur', printout)
        self.assertNotIn('Jl. A', printout)

    def test_the_export_shows_the_documents_own_values(self):
        with self.app.app_context():
            svc_id = self._svc(pic_name='Andi', pic_phone='0855', client_type='On-Call')
            sheet = load_workbook(export_service.svc_xprj_workbook([db.session.get(DocumentSVC, svc_id)])).active
            header = [cell.value for cell in sheet[1]]
            row = [cell.value for cell in sheet[2]]
            values = dict(zip(header, row))
            self.assertEqual((values['PIC'], values['PIC Phone'], values['Visit Type']),
                             ('Andi', '0855', 'On-Call'))


if __name__ == '__main__':
    unittest.main()
