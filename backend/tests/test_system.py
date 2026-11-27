import concurrent.futures
import http.cookiejar
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import api.index  # noqa: E402
from core.custom_views import ensure_demo_flights, hash_password, verify_password  # noqa: E402
from core.database import _translate_sqlite_to_pg, db  # noqa: E402
from core.factories import DomainFactory  # noqa: E402
from core.framework import TemplateEngine  # noqa: E402
from core.sessions import clear_all_sessions  # noqa: E402
import server  # noqa: E402


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _extract_csrf(html_body):
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html_body)
    return match.group(1) if match else ''


class UnitTests(unittest.TestCase):
    def test_password_hashing_and_verification(self):
        hashed = hash_password("StrongPass123")
        self.assertTrue(hashed.startswith("pbkdf2_sha256$"))
        self.assertNotIn("StrongPass123", hashed)
        self.assertTrue(verify_password("StrongPass123", hashed))
        self.assertFalse(verify_password("WrongPass", hashed))
        self.assertFalse(verify_password("StrongPass123", "StrongPass123"))

    def test_postgres_sql_translation(self):
        self.assertEqual(
            _translate_sqlite_to_pg("SELECT * FROM users WHERE username = ? AND is_staff = 1 AND note != '?'"),
            "SELECT * FROM users WHERE username = %s AND is_staff = TRUE AND note != '?'",
        )
        self.assertEqual(
            _translate_sqlite_to_pg("SELECT * FROM flights WHERE origin LIKE ?"),
            "SELECT * FROM flights WHERE origin ILIKE %s",
        )

    def test_vercel_wsgi_entrypoint_exposed(self):
        self.assertTrue(callable(api.index.app))
        self.assertTrue(callable(api.index.application))

    def test_template_engine_escaping_and_control_flow(self):
        rendered = TemplateEngine.render('core/admin_messages.html', {
            'user': type('U', (), {'username': 'admin', 'is_staff': True, 'is_authenticated': True})(),
            'request': type('R', (), {'path': '/admin-messages/', 'GET': {}, 'resolver_match': type('M', (), {'url_name': 'admin_messages'})()})(),
            'csrf_token': 'tok123',
            'messages': [{
                'id': 1,
                'name': '<script>alert(1)</script>',
                'email': 'evil@test.com',
                'subject': 'XSS',
                'message': '<img src=x onerror=alert(2)>',
                'created_at': '2026-01-01 00:00:00',
            }],
        })
        self.assertNotIn('<script>alert(1)</script>', rendered)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', rendered)
        self.assertNotIn('<img src=x onerror=alert(2)>', rendered)
        self.assertIn('name="csrf_token" value="tok123"', rendered)


class EndToEndSystemTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp(prefix='skybound_tests_')
        cls.db_path = os.path.join(cls.tmpdir, 'test_db.sqlite3')
        db.reconfigure(db_path=cls.db_path)
        ensure_demo_flights()

        cls.admin_user = DomainFactory.create_user(
            'sysadmin', 'admin@skybound.aero', hash_password('AdminPass123!'), is_staff=1, full_name='System Admin'
        )

        cls.httpd = server.create_server('127.0.0.1', 0)
        cls.port = cls.httpd.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        clear_all_sessions()
        db.close_thread_connection()
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def _new_client(self):
        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj), _NoRedirect())
        return opener, cj

    def _req(self, opener, method, path, data=None, headers=None):
        encoded = urllib.parse.urlencode(data).encode('utf-8') if data is not None else None
        req = urllib.request.Request(self.base_url + path, data=encoded, method=method)
        if headers:
            for k, v in headers.items():
                req.add_header(k, v)
        try:
            resp = opener.open(req, timeout=5)
            return resp.status, resp.headers, resp.read().decode('utf-8', errors='replace')
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read().decode('utf-8', errors='replace')

    def _api(self, method, path, payload=None, token=None):
        op, _ = self._new_client()
        body = json.dumps(payload).encode('utf-8') if payload is not None else None
        req = urllib.request.Request(self.base_url + path, data=body, method=method)
        req.add_header('Content-Type', 'application/json')
        if token:
            req.add_header('Authorization', f'Bearer {token}')
        try:
            resp = op.open(req, timeout=5)
            raw = resp.read().decode('utf-8', errors='replace')
            return resp.status, resp.headers, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            raw = e.read().decode('utf-8', errors='replace')
            return e.code, e.headers, json.loads(raw) if raw else {}

    def _login(self, opener, username, password):
        _, _, body = self._req(opener, 'GET', '/login/')
        csrf = _extract_csrf(body)
        return self._req(opener, 'POST', '/login/', {
            'username': username,
            'password': password,
            'csrf_token': csrf,
        })

    def test_01_public_pages_and_templates(self):
        op, _ = self._new_client()
        for path in ['/', '/about/', '/contact/', '/login/', '/register/']:
            code, _, body = self._req(op, 'GET', path)
            self.assertEqual(code, 200, f"GET {path} returned {code}")
            self.assertNotRegex(body, r'({%|{{)', f"Unrendered template tags in {path}")
            if path == '/':
                self.assertIn('dubai.png', body)
                self.assertIn('tokyo.png', body)
                self.assertIn('cabin.png', body)
            if path == '/about/':
                for leader in ('Julian Vance', 'Elena Thorne', 'Marcus Chen', 'Sasha Ivanov'):
                    self.assertIn(leader, body)

    def test_02_static_and_path_traversal_blocked(self):
        op, _ = self._new_client()
        code, _, _ = self._req(op, 'GET', '/static/core/style.css')
        self.assertEqual(code, 200)

        for evil in ['/static/../../server.py', '/static/../../core/database.py', '/static/%2e%2e/%2e%2e/server.py']:
            code, _, body = self._req(op, 'GET', evil)
            self.assertEqual(code, 404, f"Path traversal allowed for {evil}")
            self.assertNotIn('ThreadedWSGIServer', body)

    def test_03_csrf_protection_blocks_forged_posts(self):
        op, _ = self._new_client()
        code, _, _ = self._req(op, 'POST', '/contact/', {'name': 'x', 'email': 'x@x.com', 'message': 'hi'})
        self.assertEqual(code, 403)

    def test_04_register_login_logout_and_privilege_isolation(self):
        op, cj = self._new_client()
        _, _, reg_page = self._req(op, 'GET', '/register/')
        csrf = _extract_csrf(reg_page)

        code, _, body = self._req(op, 'POST', '/register/', {
            'full_name': 'Alice',
            'username': 'alice_01',
            'email': 'alice@example.com',
            'password': 'short',
            'csrf_token': csrf,
        })
        self.assertEqual(code, 200)
        self.assertIn('at least 8 characters', body)
        self.assertNotIn('DEBUG:', body)

        code, hdrs, _ = self._req(op, 'POST', '/register/', {
            'full_name': 'Alice',
            'username': 'alice_01',
            'email': 'alice@example.com',
            'password': 'StrongPassword1',
            'csrf_token': csrf,
        })
        self.assertEqual(code, 302)
        self.assertEqual(hdrs.get('Location'), '/')

        session_cookie = next((c.value for c in cj if c.name == 'skybound_session'), None)
        self.assertIsNotNone(session_cookie)

        for admin_path in ['/admin-dashboard/', '/admin-fleet/', '/admin-bookings/', '/admin-users/', '/admin-messages/']:
            code, _, _ = self._req(op, 'GET', admin_path)
            self.assertEqual(code, 403, f"Non-staff user accessed {admin_path}")

        code, _, _ = self._req(op, 'GET', '/logout/')
        self.assertEqual(code, 405)

        _, _, home_body = self._req(op, 'GET', '/')
        logout_csrf = _extract_csrf(home_body)
        code, _, _ = self._req(op, 'POST', '/logout/', {'csrf_token': logout_csrf})
        self.assertEqual(code, 302)

        op_replay, _ = self._new_client()
        code, hdrs, _ = self._req(op_replay, 'GET', '/my-bookings/', headers={'Cookie': f'skybound_session={session_cookie}'})
        self.assertEqual(code, 302)
        self.assertEqual(hdrs.get('Location'), '/login/')

    def test_05_booking_seats_payments_notifications_and_idor(self):
        op_user, _ = self._new_client()
        code, hdrs, _ = self._login(op_user, 'alice_01', 'StrongPassword1')
        self.assertEqual(code, 302)
        self.assertEqual(hdrs.get('Location'), '/')

        code, _, body = self._req(op_user, 'GET', '/search/?origin=Karachi&destination=Dubai')
        self.assertEqual(code, 200)
        self.assertIn('SK-101', body)

        _, _, book_page = self._req(op_user, 'GET', '/book/1/')
        csrf = _extract_csrf(book_page)
        code, hdrs, _ = self._req(op_user, 'POST', '/book/1/', {
            'passenger_name': 'Alice',
            'passenger_email': 'alice@example.com',
            'passport': 'P998877',
            'seat_number': 'A1',
            'payment_method': 'card',
            'csrf_token': csrf,
        })
        self.assertEqual(code, 302)
        self.assertEqual(hdrs.get('Location'), '/my-bookings/')

        row = db.conn.execute("SELECT seats_available FROM flights WHERE id = 1").fetchone()
        self.assertEqual(row['seats_available'], 99)
        pay_cnt = db.conn.execute("SELECT COUNT(*) AS c FROM payments").fetchone()['c']
        self.assertEqual(pay_cnt, 1)

        code, _, mb_body = self._req(op_user, 'GET', '/my-bookings/')
        self.assertEqual(code, 200)
        self.assertIn('bg-emerald-500/10', mb_body)
        self.assertIn('data-progress="100"', mb_body)

        code, _, dup_body = self._req(op_user, 'POST', '/book/1/', {
            'passenger_name': 'Alice',
            'passenger_email': 'alice@example.com',
            'passport': 'P998877',
            'seat_number': 'A1',
            'payment_method': 'card',
            'csrf_token': csrf,
        })
        self.assertEqual(code, 200)
        self.assertIn('already reserved', dup_body)

        DomainFactory.create_user('bob_01', 'bob@example.com', hash_password('BobPass123!'), is_staff=0)
        op_bob, _ = self._new_client()
        self._login(op_bob, 'bob_01', 'BobPass123!')
        code, _, _ = self._req(op_bob, 'GET', '/reservation/1/')
        self.assertEqual(code, 404)

    def test_06_admin_flows_validation_and_xss_escaping(self):
        op_admin, _ = self._new_client()
        code, hdrs, _ = self._login(op_admin, 'sysadmin', 'AdminPass123!')
        self.assertEqual(code, 302)
        self.assertEqual(hdrs.get('Location'), '/admin-dashboard/')

        code, _, dash_body = self._req(op_admin, 'GET', '/admin-dashboard/')
        self.assertEqual(code, 200)
        self.assertIn('>3</h4>', dash_body)
        self.assertIn('$299.0', dash_body)

        _, _, fleet_body = self._req(op_admin, 'GET', '/admin-fleet/')
        csrf = _extract_csrf(fleet_body)
        code, _, bad_body = self._req(op_admin, 'POST', '/admin-add-flight/', {
            'flight_number': 'SK-BAD',
            'origin': 'Lahore',
            'destination': 'Paris',
            'departure_time': '2026-12-01T10:00',
            'arrival_time': '2026-12-01T18:00',
            'price': 'not-a-number',
            'seats': '50',
            'category': 'International',
            'csrf_token': csrf,
        })
        self.assertEqual(code, 200)
        self.assertIn('Price must be a valid number', bad_body)

        code, _, _ = self._req(op_admin, 'GET', '/admin-complete-booking/1/')
        self.assertEqual(code, 405)
        code, _, _ = self._req(op_admin, 'GET', '/admin-delete-booking/1/')
        self.assertEqual(code, 405)

        code, _, users_body = self._req(op_admin, 'GET', '/admin-users/')
        self.assertEqual(code, 200)
        self.assertNotIn('pbkdf2_sha256', users_body)

        op_pub, _ = self._new_client()
        _, _, cpage = self._req(op_pub, 'GET', '/contact/')
        c_csrf = _extract_csrf(cpage)
        self._req(op_pub, 'POST', '/contact/', {
            'name': '<script>alert(1)</script>',
            'email': 'xss@example.com',
            'subject': 'Test',
            'message': '<img src=x onerror=alert(2)>',
            'csrf_token': c_csrf,
        })
        code, _, msg_body = self._req(op_admin, 'GET', '/admin-messages/')
        self.assertEqual(code, 200)
        self.assertNotIn('<script>alert(1)</script>', msg_body)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', msg_body)

    def test_07_concurrency_and_atomic_seat_booking(self):
        def send_contact(i):
            op, _ = self._new_client()
            _, _, body = self._req(op, 'GET', '/contact/')
            csrf = _extract_csrf(body)
            code, _, _ = self._req(op, 'POST', '/contact/', {
                'name': f'User {i}',
                'email': f'u{i}@example.com',
                'subject': 'Load',
                'message': f'Message {i}',
                'csrf_token': csrf,
            })
            return code

        with concurrent.futures.ThreadPoolExecutor(max_workers=20) as ex:
            codes = list(ex.map(send_contact, range(20)))
        self.assertTrue(all(c == 200 for c in codes), f"Unexpected status codes: {codes}")

        def book_same_seat(i):
            op, _ = self._new_client()
            self._login(op, 'bob_01', 'BobPass123!')
            _, _, page = self._req(op, 'GET', '/book/1/')
            csrf = _extract_csrf(page)
            code, hdrs, _ = self._req(op, 'POST', '/book/1/', {
                'passenger_name': f'Bob {i}',
                'passenger_email': 'bob@example.com',
                'passport': 'B123',
                'seat_number': 'A4',
                'payment_method': 'card',
                'csrf_token': csrf,
            })
            return code, hdrs.get('Location', '')

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
            outcomes = list(ex.map(book_same_seat, range(10)))
        winners = [o for o in outcomes if o == (302, '/my-bookings/')]
        self.assertEqual(len(winners), 1, f"Expected exactly 1 winner for seat A4, got {outcomes}")

    def test_08_json_api_cors_bearer_auth_and_admin_crud(self):
        # CORS preflight
        code, hdrs, _ = self._api('OPTIONS', '/api/flights')
        self.assertEqual(code, 204)
        self.assertIn('Access-Control-Allow-Origin', hdrs)

        # Health endpoint
        code, _, health = self._api('GET', '/api/health')
        self.assertEqual(code, 200)
        self.assertEqual(health['status'], 'ok')

        # Register via JSON API -> receives Bearer token
        code, _, reg = self._api('POST', '/api/auth/register', {
            'full_name': 'API User',
            'username': 'api_user_01',
            'email': 'api@example.com',
            'password': 'ApiPassword123',
        })
        self.assertEqual(code, 201)
        user_token = reg['token']
        self.assertEqual(reg['user']['username'], 'api_user_01')

        # Book seat A2 via JSON API
        code, _, booked = self._api('POST', '/api/bookings', {
            'flight_id': 1,
            'passenger_name': 'API User',
            'passenger_email': 'api@example.com',
            'passport': 'API999',
            'seat_number': 'A2',
            'payment_method': 'card',
        }, token=user_token)
        self.assertEqual(code, 201)
        booking_id = booked['booking_id']

        # Non-staff blocked from admin API
        code, _, _ = self._api('GET', '/api/admin/dashboard', token=user_token)
        self.assertEqual(code, 403)

        # Logout invalidates Bearer token
        code, _, _ = self._api('POST', '/api/auth/logout', {}, token=user_token)
        self.assertEqual(code, 200)
        code, _, _ = self._api('GET', '/api/auth/me', token=user_token)
        self.assertEqual(code, 401)

        # Admin login & full admin API CRUD
        code, _, admin_auth = self._api('POST', '/api/auth/login', {
            'username': 'sysadmin',
            'password': 'AdminPass123!',
        })
        self.assertEqual(code, 200)
        admin_token = admin_auth['token']

        code, _, created_flight = self._api('POST', '/api/admin/flights', {
            'flight_number': 'SK-777',
            'category': 'International',
            'origin': 'Karachi',
            'destination': 'Doha',
            'departure_time': '2026-12-10T10:00',
            'arrival_time': '2026-12-10T13:00',
            'price': 350,
            'seats': 40,
        }, token=admin_token)
        self.assertEqual(code, 201)

        code, _, _ = self._api('PUT', f"/api/admin/flights/{created_flight['id']}", {
            'flight_number': 'SK-777',
            'category': 'International',
            'origin': 'Karachi',
            'destination': 'Doha',
            'departure_time': '2026-12-10 10:00:00',
            'arrival_time': '2026-12-10 13:00:00',
            'price': 375,
            'seats': 45,
        }, token=admin_token)
        self.assertEqual(code, 200)

        code, _, _ = self._api('POST', f'/api/admin/bookings/{booking_id}/complete', {}, token=admin_token)
        self.assertEqual(code, 200)
        code, _, _ = self._api('DELETE', f'/api/admin/bookings/{booking_id}', token=admin_token)
        self.assertEqual(code, 200)


if __name__ == '__main__':
    unittest.main()
