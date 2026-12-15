"""Logins: a password change ends the other devices' logins, logins have a maximum age, a
login starts a fresh session, and one device cannot try passwords on every account."""

import os
import tempfile
import time
import unittest

from werkzeug.security import generate_password_hash

from run import create_app
from apps.core.auth import SESSION_LOGIN_AT_KEY, SESSION_STAMP_KEY
from apps.models import db, User, Role, ALL_MENUS, ROLE_STAFF, ROLE_TECHNICIAN

PASSWORD = 'rahasia123'


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.original_env = {key: os.environ.get(key) for key in ('DATABASE_URL', 'APP_ENV')}
        os.environ['DATABASE_URL'] = 'sqlite:///:memory:'
        os.environ['APP_ENV'] = 'testing'
        self.app = create_app()
        self.app.config['TESTING'] = True
        self.app.config['WTF_CSRF_ENABLED'] = False
        self.upload_dir = tempfile.TemporaryDirectory()
        self.app.config['UPLOAD_FOLDER'] = self.upload_dir.name
        with self.app.app_context():
            db.create_all()
            self.staff_id = self._user(ROLE_STAFF, 'admin@example.test', ALL_MENUS)
            self.tech_id = self._user(ROLE_TECHNICIAN, 'andi@example.test', [])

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

    def _user(self, role_code, email, menus):
        role = Role.query.filter_by(code=role_code).one()
        user = User(name=email.split('@')[0], email=email, username=email.split('@')[0],
                    password=generate_password_hash(PASSWORD), role_id=role.id, menus=menus)
        db.session.add(user)
        db.session.commit()
        return user.id

    def _login(self, identifier, password=PASSWORD, address='127.0.0.1', client=None):
        client = client or self.app.test_client()
        response = client.post('/login', data={'username': identifier, 'password': password},
                               environ_base={'REMOTE_ADDR': address})
        return client, response

    @staticmethod
    def _logged_in(client, page='/documents/list'):
        return client.get(page).status_code == 200

    # ---------- M2 ----------
    def test_a_password_change_logs_out_the_other_devices_only(self):
        laptop, _ = self._login('admin')
        phone, _ = self._login('admin')
        self.assertTrue(self._logged_in(laptop) and self._logged_in(phone))
        changed = phone.post('/account/change-password', data={
            'old_password': PASSWORD, 'new_password': 'baru-rahasia-1', 'confirm_password': 'baru-rahasia-1'})
        self.assertEqual(changed.get_json()['status'], 'success')
        self.assertTrue(self._logged_in(phone))
        self.assertFalse(self._logged_in(laptop))

    def test_a_password_set_by_an_administrator_ends_every_login(self):
        laptop, _ = self._login('admin')
        with self.app.app_context():
            db.session.get(User, self.staff_id).password = generate_password_hash('diganti-admin')
            db.session.commit()
        self.assertFalse(self._logged_in(laptop))

    def test_logins_have_a_maximum_age(self):
        staff, _ = self._login('admin')
        with staff.session_transaction() as session:
            session[SESSION_LOGIN_AT_KEY] = int(time.time()) - 11 * 3600
        self.assertTrue(self._logged_in(staff))
        with staff.session_transaction() as session:
            session[SESSION_LOGIN_AT_KEY] = int(time.time()) - 13 * 3600
        self.assertFalse(self._logged_in(staff))

        phone, _ = self._login('andi')
        with phone.session_transaction() as session:
            session[SESSION_LOGIN_AT_KEY] = int(time.time()) - 29 * 24 * 3600
        self.assertTrue(self._logged_in(phone, '/technician/'))
        with phone.session_transaction() as session:
            session[SESSION_LOGIN_AT_KEY] = int(time.time()) - 31 * 24 * 3600
        self.assertFalse(self._logged_in(phone, '/technician/'))

    def test_only_technician_logins_survive_a_browser_restart(self):
        _office, response = self._login('admin')
        self.assertNotIn('Expires=', response.headers.get('Set-Cookie', ''))
        _phone, response = self._login('andi')
        self.assertIn('Expires=', response.headers.get('Set-Cookie', ''))

    def test_a_login_starts_a_fresh_session(self):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session['reset_user_id'] = self.staff_id
            session['leftover'] = 'x'
        self._login('admin', client=client)
        with client.session_transaction() as session:
            self.assertNotIn('leftover', session)
            self.assertNotIn('reset_user_id', session)
            self.assertIn(SESSION_STAMP_KEY, session)

    def test_a_login_from_before_this_version_is_adopted_once(self):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session['user_id'] = self.staff_id
        self.assertTrue(self._logged_in(client))
        with client.session_transaction() as session:
            self.assertIn(SESSION_STAMP_KEY, session)
            self.assertIn(SESSION_LOGIN_AT_KEY, session)

    def test_wrong_passwords_count_down_before_the_lock(self):
        client = self.app.test_client()
        limit = self.app.config['LOGIN_MAX_ATTEMPTS']
        for left in range(limit - 1, 0, -1):
            _client, response = self._login('admin', 'salah', client=client)
            self.assertEqual(response.status_code, 200)
            self.assertIn(f'Attempts left: {left}.', response.get_data(as_text=True))
        _client, locked = self._login('admin', 'salah', client=client)  # the last try shows the lock
        self.assertEqual(locked.status_code, 429)
        self.assertIn('Too many login attempts', locked.get_data(as_text=True))
        # An unknown name counts down the same way, so the page never tells which accounts exist.
        _client, unknown = self._login('tidak-ada', 'salah', address='10.0.0.9')
        self.assertIn(f'Attempts left: {limit - 1}.', unknown.get_data(as_text=True))

    # ---------- L3 ----------
    def test_one_device_cannot_try_passwords_on_every_account(self):
        self.app.config['LOGIN_DEVICE_MAX_ATTEMPTS'] = 3
        for name in ('budi', 'citra', 'dewi'):
            self._login(name, 'tebakan', address='10.0.0.5')
        _client, blocked = self._login('admin', address='10.0.0.5')
        self.assertEqual(blocked.status_code, 429)
        other, allowed = self._login('admin', address='10.0.0.6')
        self.assertEqual(allowed.status_code, 302)
        self.assertTrue(self._logged_in(other))


if __name__ == '__main__':
    unittest.main()
