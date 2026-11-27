import os
import sys

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from core.custom_views import search_flights  # noqa: E402
from core.models import User  # noqa: E402


class Req:
    pass


r = Req()
r.user = User(1, 'a', 'a', 'a', 1)
r.GET = {'origin': 'Karachi', 'destination': 'Skardu'}
res = search_flights(r)
print('Skardu count:', res.count('Skardu'))
print('No national:', 'No national routes currently active' in res)
