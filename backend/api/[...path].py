import os
import sys
import urllib.parse

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from api.index import app as _index_app  # noqa: E402


def app(environ, start_response):
    """Vercel catch-all API handler for /api/* requests."""
    qs = environ.get('QUERY_STRING', '')
    parsed = urllib.parse.parse_qs(qs, keep_blank_values=True)
    if 'path' in parsed:
        parts = parsed.pop('path')
        real_route = '/api/' + '/'.join(p.strip('/') for p in parts)
        environ['PATH_INFO'] = real_route
        environ['QUERY_STRING'] = urllib.parse.urlencode([(k, v) for k, vs in parsed.items() for v in vs])

    return _index_app(environ, start_response)


application = app
