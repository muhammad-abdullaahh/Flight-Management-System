import os
import sys

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from api.index import app as _index_app  # noqa: E402


def app(environ, start_response):
    """Vercel catch-all API handler for /api/* requests."""
    path_info = environ.get('PATH_INFO', '')
    if not path_info.startswith('/api'):
        environ['PATH_INFO'] = '/api/' + path_info.lstrip('/')
    return _index_app(environ, start_response)


application = app
