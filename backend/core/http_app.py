import hmac
import json
import logging
import os
import secrets
import threading
import urllib.parse

from core.framework import Router
from core.sessions import SESSION_TTL_SECONDS, create_session, delete_session, get_session_user_id
import core.custom_views  # noqa: F401 - registers SSR & API routes

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger('skybound')

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_ROOT = os.path.realpath(os.path.join(BASE_DIR, 'core', 'static'))
MAX_BODY_BYTES = 1_048_576  # 1 MB

CONTENT_TYPES = {
    '.css': 'text/css; charset=utf-8',
    '.js': 'application/javascript; charset=utf-8',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.svg': 'image/svg+xml',
    '.ico': 'image/x-icon',
    '.webp': 'image/webp',
}

STATUS_TEXT = {
    200: '200 OK',
    201: '201 Created',
    204: '204 No Content',
    302: '302 Found',
    400: '400 Bad Request',
    401: '401 Unauthorized',
    403: '403 Forbidden',
    404: '404 Not Found',
    405: '405 Method Not Allowed',
    409: '409 Conflict',
    413: '413 Payload Too Large',
    500: '500 Internal Server Error',
}

_BOOT_LOCK = threading.Lock()
_BOOTSTRAPPED = False


def ensure_bootstrapped():
    global _BOOTSTRAPPED
    if _BOOTSTRAPPED:
        return
    with _BOOT_LOCK:
        if _BOOTSTRAPPED:
            return
        from core.services import ensure_admin_from_env, ensure_demo_flights
        ensure_demo_flights()
        ensure_admin_from_env()
        _BOOTSTRAPPED = True


def _parse_cookies(cookie_header):
    cookies = {}
    for part in (cookie_header or '').split(';'):
        part = part.strip()
        if '=' in part:
            k, v = part.split('=', 1)
            cookies[k.strip()] = v.strip()
    return cookies


def _format_cookie(name, value, max_age=None):
    cookie_secure = os.environ.get('SKYBOUND_COOKIE_SECURE', '0') == '1' or os.environ.get('VERCEL', '') == '1'
    parts = [f"{name}={value}", "Path=/", "SameSite=Lax", "HttpOnly"]
    if cookie_secure:
        parts.append("Secure")
    if max_age is not None:
        parts.append(f"Max-Age={max_age}")
    return "; ".join(parts)


def _security_headers():
    return [
        ('X-Content-Type-Options', 'nosniff'),
        ('X-Frame-Options', 'DENY'),
        ('Referrer-Policy', 'strict-origin-when-cross-origin'),
    ]


def _cors_headers(environ):
    req_origin = environ.get('HTTP_ORIGIN', '').strip()
    allowed_raw = os.environ.get('FRONTEND_URL', '*').strip() or '*'
    if allowed_raw == '*':
        allow_origin = '*'
    else:
        allowed = [o.strip().rstrip('/') for o in allowed_raw.split(',') if o.strip()]
        allow_origin = req_origin if req_origin.rstrip('/') in allowed else allowed[0]

    return [
        ('Access-Control-Allow-Origin', allow_origin),
        ('Access-Control-Allow-Methods', 'GET, POST, PUT, PATCH, DELETE, OPTIONS'),
        ('Access-Control-Allow-Headers', 'Content-Type, Authorization'),
        ('Vary', 'Origin'),
    ]


def _respond(start_response, status_code, headers, body_bytes):
    status_line = STATUS_TEXT.get(status_code, f"{status_code} OK")
    start_response(status_line, headers)
    return [body_bytes]


def _serve_static(path, start_response):
    rel_path = urllib.parse.unquote(path[len('/static/'):]).lstrip('/\\')
    candidate = os.path.realpath(os.path.join(STATIC_ROOT, rel_path))
    try:
        common = os.path.commonpath([STATIC_ROOT, candidate])
    except ValueError:
        common = ''

    if common != STATIC_ROOT or not os.path.isfile(candidate):
        headers = [('Content-Type', 'text/plain; charset=utf-8')] + _security_headers()
        return _respond(start_response, 404, headers, b"404 Static File Not Found")

    ext = os.path.splitext(candidate)[1].lower()
    content_type = CONTENT_TYPES.get(ext, 'application/octet-stream')
    with open(candidate, 'rb') as f:
        data = f.read()
    headers = [('Content-Type', content_type), ('Content-Length', str(len(data)))] + _security_headers()
    return _respond(start_response, 200, headers, data)


def _build_request(path, query, method, post_data=None, json_data=None, user=None, csrf_token='', session_id=None):
    url_name = Router.resolve_name(path)
    resolver_match = type('ResolverMatch', (), {'url_name': url_name})()
    return type('Request', (), {
        'path': path,
        'GET': query,
        'POST': post_data or {},
        'JSON': json_data,
        'method': method,
        'user': user,
        'csrf_token': csrf_token,
        'session_id': session_id,
        'resolver_match': resolver_match,
    })()


def app(environ, start_response):
    """WSGI application entrypoint (shared by Vercel serverless and local server.py)."""
    ensure_bootstrapped()

    method = environ.get('REQUEST_METHOD', 'GET').upper()
    path = environ.get('PATH_INFO', '/') or '/'
    raw_qs = environ.get('QUERY_STRING', '')
    raw_query = urllib.parse.parse_qs(raw_qs)
    query = {k: v[0] if len(v) == 1 else v for k, v in raw_query.items()}
    is_api = path.startswith('/api/')

    if is_api and method == 'OPTIONS':
        headers = _cors_headers(environ) + _security_headers()
        return _respond(start_response, 204, headers, b'')

    if method == 'GET' and path.startswith('/static/'):
        return _serve_static(path, start_response)

    cookies = _parse_cookies(environ.get('HTTP_COOKIE', ''))
    csrf_cookie = cookies.get('skybound_csrf', '')
    new_csrf_cookie = None
    if not is_api and not csrf_cookie:
        csrf_token = secrets.token_hex(32)
        new_csrf_cookie = csrf_token
    else:
        csrf_token = csrf_cookie

    # Resolve session token (Bearer header takes priority for decoupled frontend, then cookie)
    auth_header = environ.get('HTTP_AUTHORIZATION', '').strip()
    session_id = None
    if auth_header.lower().startswith('bearer '):
        session_id = auth_header[7:].strip()
    elif 'skybound_session' in cookies:
        session_id = cookies['skybound_session']

    post_flat = {}
    json_data = None
    if method in ('POST', 'PUT', 'PATCH', 'DELETE'):
        raw_len = environ.get('CONTENT_LENGTH', '0') or '0'
        try:
            content_length = int(raw_len)
        except ValueError:
            headers = [('Content-Type', 'text/plain; charset=utf-8')] + _security_headers()
            return _respond(start_response, 400, headers, b"400 Bad Request")

        if content_length < 0 or content_length > MAX_BODY_BYTES:
            headers = [('Content-Type', 'text/plain; charset=utf-8')] + _security_headers()
            return _respond(start_response, 413, headers, b"413 Payload Too Large")

        raw_body = environ['wsgi.input'].read(content_length) if content_length > 0 else b''
        try:
            body_text = raw_body.decode('utf-8')
        except UnicodeDecodeError:
            headers = [('Content-Type', 'text/plain; charset=utf-8')] + _security_headers()
            return _respond(start_response, 400, headers, b"400 Invalid UTF-8 Payload")

        content_type = environ.get('CONTENT_TYPE', '').lower()
        if 'application/json' in content_type and body_text.strip():
            try:
                parsed = json.loads(body_text)
                if not isinstance(parsed, dict):
                    raise ValueError("JSON body must be an object.")
                json_data = parsed
            except (json.JSONDecodeError, ValueError):
                headers = [('Content-Type', 'application/json; charset=utf-8')] + (_cors_headers(environ) if is_api else []) + _security_headers()
                return _respond(start_response, 400, headers, json.dumps({'error': 'Invalid JSON payload.'}).encode('utf-8'))
        elif body_text:
            post_data = urllib.parse.parse_qs(body_text, keep_blank_values=True)
            post_flat = {k: v[0] if len(v) == 1 else v for k, v in post_data.items()}

        if not is_api and method == 'POST':
            submitted_csrf = str(post_flat.get('csrf_token', ''))
            if not csrf_cookie or not submitted_csrf or not hmac.compare_digest(csrf_cookie, submitted_csrf):
                headers = [('Content-Type', 'text/plain; charset=utf-8')] + _security_headers()
                return _respond(start_response, 403, headers, b"403 Forbidden: Invalid or missing CSRF token.")

    handler_result = Router.match(path)
    if not handler_result or not handler_result[0]:
        if is_api:
            headers = [('Content-Type', 'application/json; charset=utf-8')] + _cors_headers(environ) + _security_headers()
            return _respond(start_response, 404, headers, json.dumps({'error': 'Not found.'}).encode('utf-8'))
        headers = [('Content-Type', 'text/plain; charset=utf-8')] + _security_headers()
        return _respond(start_response, 404, headers, b"404 Not Found")

    user = None
    if session_id:
        uid = get_session_user_id(session_id)
        if uid:
            from core.services import get_user_by_id
            u = get_user_by_id(uid)
            if u and u.is_active:
                user = u
            else:
                delete_session(session_id)
                session_id = None
        else:
            session_id = None

    handler, kwargs = handler_result
    try:
        request = _build_request(
            path, query, method,
            post_data=post_flat, json_data=json_data,
            user=user, csrf_token=csrf_token, session_id=session_id,
        )
        result = handler(request, **kwargs)
    except Exception:
        logger.exception("Unhandled error while processing %s %s", method, path)
        if is_api:
            headers = [('Content-Type', 'application/json; charset=utf-8')] + _cors_headers(environ) + _security_headers()
            return _respond(start_response, 500, headers, json.dumps({'error': 'Internal server error.'}).encode('utf-8'))
        headers = [('Content-Type', 'text/plain; charset=utf-8')] + _security_headers()
        return _respond(start_response, 500, headers, b"500 Internal Server Error")

    headers = list(_security_headers())
    if is_api:
        headers.extend(_cors_headers(environ))

    if isinstance(result, dict) and 'json' in result:
        status_code = result.get('status', 200)
        headers.append(('Content-Type', 'application/json; charset=utf-8'))
        body_bytes = json.dumps(result['json']).encode('utf-8')
        return _respond(start_response, status_code, headers, body_bytes)

    if isinstance(result, dict) and result.get('redirect'):
        headers.append(('Location', result['redirect']))
        if result.get('set_cookie'):
            new_sid = create_session(result['set_cookie'], old_session_id=session_id)
            headers.append(('Set-Cookie', _format_cookie('skybound_session', new_sid, max_age=SESSION_TTL_SECONDS)))
        if result.get('clear_cookie'):
            if session_id:
                delete_session(session_id)
            headers.append(('Set-Cookie', _format_cookie('skybound_session', '', max_age=0)))
        if new_csrf_cookie:
            headers.append(('Set-Cookie', _format_cookie('skybound_csrf', new_csrf_cookie)))
        return _respond(start_response, 302, headers, b'')

    status_code = 200
    body = result
    if isinstance(result, dict):
        status_code = result.get('status', 200)
        body = result.get('body', '')

    headers.append(('Content-Type', 'text/html; charset=utf-8'))
    if new_csrf_cookie:
        headers.append(('Set-Cookie', _format_cookie('skybound_csrf', new_csrf_cookie)))
    return _respond(start_response, status_code, headers, str(body).encode('utf-8'))
