import json
import os
import sys
import urllib.parse

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from core.http_app import app as _base_app  # noqa: E402


def app(environ, start_response):
    """Vercel WSGI entrypoint that restores PATH_INFO from Vercel rewrites."""
    qs = environ.get('QUERY_STRING', '')

    # Diagnostic endpoint: ?debug=1
    if 'debug=1' in qs:
        headers = [('Content-Type', 'application/json; charset=utf-8'), ('Access-Control-Allow-Origin', '*')]
        payload = {
            'PATH_INFO': environ.get('PATH_INFO'),
            'QUERY_STRING': environ.get('QUERY_STRING'),
            'HTTP_X_MATCHED_PATH': environ.get('HTTP_X_MATCHED_PATH'),
            'HTTP_X_FORWARDED_PATH': environ.get('HTTP_X_FORWARDED_PATH'),
            'REQUEST_URI': environ.get('REQUEST_URI'),
            'RAW_URI': environ.get('RAW_URI'),
        }
        start_response('200 OK', headers)
        return [json.dumps(payload, indent=2).encode('utf-8')]

    path_info = environ.get('PATH_INFO', '')

    # If Vercel rewrote the request to index.py, extract the real intended path
    if not path_info or path_info.startswith('/api/index') or path_info == '/api':
        # 1. Check query parameter injected by vercel.json rewrite
        if '__path__' in qs:
            parsed = urllib.parse.parse_qs(qs, keep_blank_values=True)
            candidate = parsed.pop('__path__', [''])[0]
            if candidate:
                environ['PATH_INFO'] = candidate if candidate.startswith('/') else '/' + candidate
                environ['QUERY_STRING'] = urllib.parse.urlencode([(k, v) for k, vs in parsed.items() for v in vs])
                return _base_app(environ, start_response)

        # 2. Check headers forwarded by Vercel
        real_path = (
            environ.get('HTTP_X_FORWARDED_PATH') or
            environ.get('HTTP_X_VERCEL_FORWARDED_PATH') or
            environ.get('HTTP_X_MATCHED_PATH') or
            environ.get('RAW_URI', '').split('?')[0] or
            environ.get('REQUEST_URI', '').split('?')[0]
        )
        if real_path and not real_path.startswith('/api/index'):
            environ['PATH_INFO'] = real_path if real_path.startswith('/') else '/' + real_path
        else:
            route_matches = environ.get('HTTP_X_NOW_ROUTE_MATCHES', '')
            for part in route_matches.split('&'):
                if part.startswith('1='):
                    val = urllib.parse.unquote(part[2:])
                    environ['PATH_INFO'] = '/' + val.lstrip('/')
                    break

    return _base_app(environ, start_response)


# Vercel Python Serverless Function entrypoint expects `app` / `application`
application = app
