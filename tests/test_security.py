"""Security fixes: the print template sandbox, the settings allow-list, upload names, headers, staging."""

import os
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path

from run import create_app
from apps.core.paths import get_runtime_paths, prune_staging
from apps.core.registry import resolve_document_upload_path
from apps.models import db, User, Role, ClientSite, DocumentSVC, SystemSetting, ALL_MENUS
from apps.services.print_template_service import (
    PrintTemplateError, _render_source, custom_template_path, render_source_with_sample,
)


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.original_env = {key: os.environ.get(key) for key in ('DATABASE_URL', 'APP_ENV', 'DOCTASK_DATA_ROOT')}
        self.data_root = tempfile.TemporaryDirectory()
        os.environ['DATABASE_URL'] = 'sqlite:///:memory:'
        os.environ['APP_ENV'] = 'testing'
        os.environ['DOCTASK_DATA_ROOT'] = self.data_root.name
        self.app = create_app()
        self.app.config['TESTING'] = True
        self.app.config['WTF_CSRF_ENABLED'] = False
        self.app.config['UPLOAD_FOLDER'] = self.data_root.name
        self.template_dir = Path(self.data_root.name) / 'print-templates'
        self.template_dir.mkdir()
        self.app.config['PRINT_TEMPLATE_FOLDER'] = str(self.template_dir)
        self.client = self.app.test_client()
        with self.app.app_context():
            db.create_all()
            role = Role.query.filter_by(code='Staff').one()
            admin = User(name='Admin', email='admin@example.test', password='hash-rahasia', role_id=role.id,
                         menus=ALL_MENUS)
            client = ClientSite(company_name='PT Aman', address='Jl. Aman')
            db.session.add_all([admin, client])
            db.session.commit()
            svc = DocumentSVC(doc_no=1, doc_period='2026', date=date(2026, 12, 1), client_id=client.id,
                              status='Online', customer_complaint='AC', task_description='Cek')
            db.session.add(svc)
            db.session.commit()
            self.admin_id, self.svc_id = admin.id, svc.id
        with self.client.session_transaction() as session:
            session['user_id'] = self.admin_id

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
        for handler in [h for h in self.app.logger.handlers if hasattr(h, 'baseFilename')]:
            self.app.logger.removeHandler(handler)
            handler.close()
        for key, value in self.original_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.data_root.cleanup()

    def _activate(self, source, doc_type='svc'):
        name = f'{doc_type}_test.html'
        (self.template_dir / name).write_text(source, encoding='utf-8')
        with self.app.app_context():
            SystemSetting.set_val(f'print_template_{doc_type}', name, category='print_template')
            db.session.commit()

    # ---------- H1: uploaded templates run in a sandbox ----------
    def test_a_normal_template_still_prints(self):
        with self.app.app_context():
            page = render_source_with_sample(
                'svc', "{{ doc.display_no }} {{ doc.date.strftime('%Y') }} {{ doc.client.company_name }} "
                       "{% for line in doc.customer_complaint.split('\\n') %}[{{ line|trim }}]{% endfor %}")
        self.assertIn('Example Client Ltd', page)
        self.assertIn('[Example complaint one]', page)

    def test_templates_cannot_reach_python_the_database_or_secrets(self):
        attacks = [
            ('svc', "{{ ''.__class__.__mro__ }}"),
            ('svc', "{{ cycler.__init__.__globals__ }}"),
            ('svc', "{{ doc.query.all() }}"),
            ('svc', "{{ doc.client.query.count() }}"),
            ('prj', "{{ doc.items.append(1) }}"),        # lists of a record cannot be changed
            ('svc', "{{ doc.client.documents.clear() }}"),
            ('svc', "{{ doc._doc }}"),
        ]
        with self.app.app_context():
            for doc_type, source in attacks:
                with self.assertRaises(PrintTemplateError, msg=source) as caught:
                    render_source_with_sample(doc_type, source)
                self.assertIn('not allowed', str(caught.exception), source)
            with self.assertRaises(PrintTemplateError):
                _render_source('{{ user.password }}', {'user': db.session.get(User, self.admin_id)})
            # config, session and request are simply not there.
            page = render_source_with_sample('svc', '[{{ config }}][{{ session }}][{{ request }}]')
        self.assertNotIn(self.app.config['SECRET_KEY'], page)
        self.assertEqual(page, '[][][]')

    def test_a_refused_active_template_shows_a_message_not_a_crash(self):
        self._activate("{{ doc.query.all() }}")
        response = self.client.get(f'/documents/print/svc/{self.svc_id}')
        self.assertEqual(response.status_code, 500)
        self.assertIn('The active print template cannot be shown', response.get_data(as_text=True))
        with self.app.app_context():
            self.assertEqual(DocumentSVC.query.count(), 1)

    def test_a_staged_attack_is_rejected_before_it_becomes_active(self):
        from io import BytesIO
        response = self.client.post(
            '/system/settings/print-template/svc/stage',
            data={'template': (BytesIO(b"{{ ''.__class__ }}"), 'evil.html')},
            content_type='multipart/form-data',
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn('not allowed', response.get_json()['error'])
        with self.app.app_context():
            self.assertEqual(SystemSetting.get_val('print_template_svc'), '')

    # ---------- M1: settings ----------
    def test_the_settings_form_only_saves_its_own_settings(self):
        response = self.client.post('/system/settings/update', data={
            'svc_format': '{NO}/SVC/X', 'print_template_svc': '../../config/doctask.env',
            'document_client_values_filled': '0',
        })
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            self.assertEqual(SystemSetting.get_val('svc_format'), '{NO}/SVC/X')
            self.assertEqual(SystemSetting.get_val('print_template_svc'), '')
            self.assertEqual(SystemSetting.get_val('document_client_values_filled'), '1')

    def test_the_active_template_must_be_a_file_in_the_template_folder(self):
        outside = Path(self.data_root.name) / 'outside.html'
        outside.write_text('OUTSIDE', encoding='utf-8')
        (self.template_dir / 'ok.html').write_text('OK', encoding='utf-8')
        with self.app.app_context():
            for name in ('../outside.html', str(outside), '..', 'sub/ok.html'):
                SystemSetting.set_val('print_template_svc', name, category='print_template')
                self.assertIsNone(custom_template_path('svc'), name)
            SystemSetting.set_val('print_template_svc', 'ok.html', category='print_template')
            self.assertEqual(custom_template_path('svc').name, 'ok.html')

    # ---------- L1: stored upload names ----------
    def test_an_upload_keeps_one_plain_name_and_its_own_extension(self):
        with self.app.app_context():
            svc = db.session.get(DocumentSVC, self.svc_id)
            for file_format in ('{UUID}.html', '../../{UUID}', '{UUID}.pdf', '{TIMESTAMP}_{ORIGINAL_NAME}'):
                SystemSetting.set_val('doc_upload_filename_format', file_format)
                _folder, name = resolve_document_upload_path('svc', svc, 1, 'Foto Kerja.jpg')
                self.assertTrue(name.endswith('.jpg'), (file_format, name))
                self.assertNotIn('/', name)
                self.assertNotIn('\\', name)
                self.assertFalse(name.startswith('.'), name)

    # ---------- L2: headers ----------
    def test_responses_carry_the_security_headers(self):
        response = self.client.get('/documents/list')
        self.assertEqual(response.headers.get('X-Content-Type-Options'), 'nosniff')
        self.assertEqual(response.headers.get('X-Frame-Options'), 'SAMEORIGIN')
        self.assertEqual(response.headers.get('Referrer-Policy'), 'same-origin')
        script = self.client.get('/static/assets/js/document-panel.js')
        self.assertIn('javascript', script.headers.get('Content-Type', ''))
        script.close()

    # ---------- L8: staging ----------
    def test_stale_staged_files_are_removed(self):
        with self.app.app_context():
            paths = get_runtime_paths(self.app.config['APP_ENV'])
        paths.staging_dir.mkdir(parents=True, exist_ok=True)
        old_import = paths.staging_dir / 'import_old.json'
        old_template = paths.staging_dir / 'print_template_old.html'
        fresh = paths.staging_dir / 'prj_import_fresh.json'
        other = paths.staging_dir / 'keep_me.txt'
        for path in (old_import, old_template, fresh, other):
            path.write_text('{}', encoding='utf-8')
        two_days_ago = time.time() - 2 * 24 * 3600
        for path in (old_import, old_template, other):
            os.utime(path, (two_days_ago, two_days_ago))
        self.assertEqual(prune_staging(paths), 2)
        self.assertFalse(old_import.exists())
        self.assertFalse(old_template.exists())
        self.assertTrue(fresh.exists())
        self.assertTrue(other.exists())


if __name__ == '__main__':
    unittest.main()
