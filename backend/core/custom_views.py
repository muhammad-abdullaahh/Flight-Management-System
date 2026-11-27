from .database import db
from .framework import Router, TemplateEngine
from . import api_views
from .services import (
    SEAT_LAYOUT,
    authenticate_user,
    create_booking_atomic,
    ensure_admin_from_env,
    ensure_demo_flights,
    get_all_flights,
    get_flight_by_id,
    get_occupied_seats,
    get_user_by_id,
    hash_password,
    is_unique_violation,
    parse_flight_form,
    register_user,
    save_contact_message,
    search_flights_query,
    verify_password,
)


def _render(template_path, request, extra=None):
    ctx = {
        'user': getattr(request, 'user', None),
        'request': request,
        'csrf_token': getattr(request, 'csrf_token', ''),
    }
    if extra:
        ctx.update(extra)
    return TemplateEngine.render(template_path, ctx)


def _require_login(request):
    if not getattr(request, 'user', None):
        return {'redirect': '/login/'}
    return None


def _require_staff(request):
    user = getattr(request, 'user', None)
    if not user:
        return {'redirect': '/login/'}
    if not getattr(user, 'is_staff', False):
        return {'status': 403, 'body': '403 Forbidden: Administrator access required.'}
    return None


# ──────────────────────────────────────────
#  Public & User SSR Views
# ──────────────────────────────────────────

def home(request):
    flights = ensure_demo_flights()[:3]
    return _render('core/home.html', request, {'flights': flights})


def about_view(request):
    return _render('core/about.html', request)


def search_flights(request):
    auth_redir = _require_login(request)
    if auth_redir:
        return auth_redir

    origin = request.GET.get('origin', '')
    if isinstance(origin, list):
        origin = origin[0] if origin else ''
    origin = origin.strip()

    destination = request.GET.get('destination', '')
    if isinstance(destination, list):
        destination = destination[0] if destination else ''
    destination = destination.strip()

    national_flights = []
    international_flights = []
    for f in search_flights_query(origin, destination):
        if f.category and f.category.lower() in ('domestic', 'national'):
            national_flights.append(f)
        else:
            international_flights.append(f)

    return _render('core/search.html', request, {
        'national_flights': national_flights,
        'international_flights': international_flights,
        'origin': origin,
        'destination': destination,
    })


def login_view(request):
    error = ''
    if request.method == 'POST':
        try:
            user = authenticate_user(request.POST.get('username', ''), request.POST.get('password', ''))
            target = '/admin-dashboard/' if user.is_staff else '/'
            return {'redirect': target, 'set_cookie': user.id}
        except ValueError as ve:
            error = str(ve)

    return _render('core/login.html', request, {'error': error})


def register_view(request):
    error = ''
    if request.method == 'POST':
        try:
            user = register_user(
                request.POST.get('full_name', ''),
                request.POST.get('username', ''),
                request.POST.get('email', ''),
                request.POST.get('password', ''),
            )
            return {'redirect': '/', 'set_cookie': user.id}
        except ValueError as ve:
            error = str(ve)

    return _render('core/register.html', request, {'error': error})


def logout_view(request):
    if request.method != 'POST':
        return {'status': 405, 'body': '405 Method Not Allowed'}
    return {'redirect': '/', 'clear_cookie': True}


def _build_seat_context(flight_id):
    occupied = get_occupied_seats(flight_id)

    def build_group(seats):
        return [{'code': s, 'occupied': s in occupied} for s in seats]

    suite = build_group(SEAT_LAYOUT['suite'])
    premium = build_group(SEAT_LAYOUT['premium'])
    main = build_group(SEAT_LAYOUT['main'])
    first_open = next((s['code'] for s in suite + premium + main if not s['occupied']), '')
    return suite, premium, main, first_open


def book_flight(request, id=None):
    auth_redir = _require_login(request)
    if auth_redir:
        return auth_redir

    if not id:
        return {'redirect': '/search/'}

    flight = get_flight_by_id(id)
    if not flight:
        return {'status': 404, 'body': '404 Flight Not Found'}

    error = ''
    if request.method == 'POST':
        try:
            create_booking_atomic(
                request.user,
                id,
                request.POST.get('passenger_name', ''),
                request.POST.get('passenger_email', ''),
                request.POST.get('passport', ''),
                request.POST.get('seat_number', ''),
                request.POST.get('payment_method', 'card'),
            )
            return {'redirect': '/my-bookings/'}
        except LookupError:
            return {'status': 404, 'body': '404 Flight Not Found'}
        except ValueError as ve:
            error = str(ve)

    flight = get_flight_by_id(id)
    suite_seats, premium_seats, main_seats, first_open = _build_seat_context(id)
    payment_methods = [
        {'id': 'card', 'name': 'Card', 'icon': 'credit_card'},
        {'id': 'digital', 'name': 'Digital', 'icon': 'account_balance'},
        {'id': 'swift', 'name': 'Swift', 'icon': 'rocket'},
    ]

    return _render('core/book.html', request, {
        'flight': flight,
        'payment_methods': payment_methods,
        'suite_seats': suite_seats,
        'premium_seats': premium_seats,
        'main_seats': main_seats,
        'default_seat': first_open,
        'error': error,
        'sold_out': flight.seats_available <= 0,
    })


def my_bookings(request):
    auth_redir = _require_login(request)
    if auth_redir:
        return auth_redir

    db.cursor.execute("""
        SELECT b.id, b.booking_date, b.status, b.seat_number,
               f.flight_number, f.origin, f.destination, f.departure_time, f.price
        FROM bookings b
        JOIN flights f ON b.flight_id = f.id
        WHERE b.user_id = ?
        ORDER BY b.id DESC
    """, (request.user.id,))

    bookings = []
    for r in db.cursor.fetchall():
        flight_obj = type('FlightObj', (), {
            'flight_number': r['flight_number'],
            'origin': r['origin'],
            'destination': r['destination'],
            'departure_time': str(r['departure_time']),
            'price': r['price'],
        })()
        bookings.append(type('BookingObj', (), {
            'id': r['id'],
            'booking_date': str(r['booking_date']),
            'status': r['status'],
            'seat_number': r['seat_number'] or 'Assigned',
            'flight': flight_obj,
        })())

    db.cursor.execute("SELECT * FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT 10", (request.user.id,))
    notifications = [
        type('Note', (), {'message': n['message'], 'created_at': str(n['created_at'])})()
        for n in db.cursor.fetchall()
    ]

    return _render('core/my_bookings.html', request, {
        'bookings': bookings,
        'notifications': notifications,
        'latest_booking_id': bookings[0].id if bookings else None,
    })


def reservation_detail(request, id):
    auth_redir = _require_login(request)
    if auth_redir:
        return auth_redir

    is_admin = bool(getattr(request.user, 'is_staff', False))
    base_query = """
        SELECT b.id, b.booking_date, b.status, b.seat_number, b.passenger_name, b.passenger_email,
               f.flight_number, f.origin, f.destination, f.departure_time, f.arrival_time, f.price,
               u.username, u.email
        FROM bookings b
        JOIN flights f ON b.flight_id = f.id
        JOIN users u ON b.user_id = u.id
    """
    if is_admin:
        db.cursor.execute(base_query + " WHERE b.id = ?", (id,))
    else:
        db.cursor.execute(base_query + " WHERE b.id = ? AND b.user_id = ?", (id, request.user.id))
    r = db.cursor.fetchone()

    if not r:
        return {'status': 404, 'body': '404 Not Found'}

    flight_obj = type('FlightObj', (), {
        'flight_number': r['flight_number'],
        'origin': r['origin'],
        'destination': r['destination'],
        'departure_time': str(r['departure_time']),
        'arrival_time': str(r['arrival_time']),
        'price': r['price'],
    })()
    passenger_obj = type('PassengerObj', (), {
        'username': r['passenger_name'] or r['username'],
        'email': r['passenger_email'] or r['email'],
    })()
    booking_obj = type('BookingObj', (), {
        'id': r['id'],
        'booking_date': str(r['booking_date']),
        'status': r['status'],
        'seat_number': r['seat_number'] or 'Assigned',
        'flight': flight_obj,
        'passenger': passenger_obj,
    })()

    return _render('core/reservation_detail.html', request, {'booking': booking_obj})


def contact_view(request):
    success = False
    error = ''
    if request.method == 'POST':
        try:
            save_contact_message(
                request.POST.get('name', ''),
                request.POST.get('email', ''),
                request.POST.get('subject', 'General Inquiry'),
                request.POST.get('message', ''),
            )
            success = True
        except ValueError as ve:
            error = str(ve)

    return _render('core/contact.html', request, {'contact_success': success, 'error': error})


# ──────────────────────────────────────────
#  Admin SSR Views
# ──────────────────────────────────────────

def admin_dashboard(request):
    denied = _require_staff(request)
    if denied:
        return denied

    flights = get_all_flights()
    db.cursor.execute("SELECT COUNT(*) as cnt FROM bookings")
    booking_count = db.cursor.fetchone()['cnt']
    db.cursor.execute("SELECT COUNT(*) as cnt FROM users")
    user_count = db.cursor.fetchone()['cnt']
    db.cursor.execute("""
        SELECT COALESCE(SUM(p.amount), 0.0) as total_rev
        FROM payments p
        JOIN bookings b ON p.booking_id = b.id
        WHERE p.status = 'Success' AND b.status != 'Cancelled'
    """)
    total_revenue = round(float(db.cursor.fetchone()['total_rev'] or 0.0), 2)

    return _render('core/admin_dashboard.html', request, {
        'flights': flights,
        'flight_count': len(flights),
        'booking_count': booking_count,
        'user_count': user_count,
        'total_revenue': total_revenue,
    })


def admin_fleet(request):
    denied = _require_staff(request)
    if denied:
        return denied
    return _render('core/admin_fleet.html', request, {'flights': get_all_flights()})


def admin_add_flight(request):
    denied = _require_staff(request)
    if denied:
        return denied
    if request.method != 'POST':
        return {'status': 405, 'body': '405 Method Not Allowed'}

    try:
        data = parse_flight_form(request.POST)
    except ValueError as ve:
        return _render('core/admin_fleet.html', request, {'flights': get_all_flights(), 'error': str(ve)})

    try:
        with db.transaction() as cur:
            cur.execute(
                """INSERT INTO flights
                   (flight_number, origin, destination, departure_time, arrival_time, price, seats_available, category)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    data['flight_number'], data['origin'], data['destination'],
                    data['departure_time'], data['arrival_time'],
                    data['price'], data['seats_available'], data['category']
                )
            )
        return {'redirect': '/admin-fleet/'}
    except Exception as exc:
        if is_unique_violation(exc):
            return _render('core/admin_fleet.html', request, {
                'flights': get_all_flights(),
                'error': 'A flight with that tail number already exists.',
            })
        raise


def admin_edit_flight(request, id):
    denied = _require_staff(request)
    if denied:
        return denied

    flight = get_flight_by_id(id)
    if not flight:
        return {'status': 404, 'body': '404 Flight Not Found'}

    error = ''
    if request.method == 'POST':
        try:
            data = parse_flight_form(request.POST)
            with db.transaction() as cur:
                cur.execute(
                    """UPDATE flights
                       SET flight_number=?, origin=?, destination=?, departure_time=?, arrival_time=?, price=?, seats_available=?, category=?
                       WHERE id=?""",
                    (
                        data['flight_number'], data['origin'], data['destination'],
                        data['departure_time'], data['arrival_time'],
                        data['price'], data['seats_available'], data['category'], id
                    )
                )
            return {'redirect': '/admin-dashboard/'}
        except ValueError as ve:
            error = str(ve)
        except Exception as exc:
            if is_unique_violation(exc):
                error = 'A flight with that tail number already exists.'
            else:
                raise

    return _render('core/admin_edit_flight.html', request, {'flight': flight, 'error': error})


def admin_bookings(request):
    denied = _require_staff(request)
    if denied:
        return denied

    db.cursor.execute("""
        SELECT b.id, b.booking_date, b.status, b.seat_number,
               u.username, u.email, f.flight_number, f.origin, f.destination, f.price
        FROM bookings b
        JOIN users u ON b.user_id = u.id
        JOIN flights f ON b.flight_id = f.id
        ORDER BY b.id DESC
    """)

    bookings = []
    for r in db.cursor.fetchall():
        u = type('UserObj', (), {'username': r['username'], 'email': r['email']})()
        f = type('FlightObj', (), {
            'flight_number': r['flight_number'],
            'origin': r['origin'],
            'destination': r['destination'],
            'price': r['price'],
        })()
        bookings.append(type('BookingObj', (), {
            'id': r['id'],
            'booking_date': str(r['booking_date']),
            'status': r['status'],
            'seat_number': r['seat_number'] or 'Assigned',
            'user': u,
            'flight': f,
        })())

    return _render('core/admin_bookings.html', request, {'bookings': bookings})


def admin_complete_booking(request, id):
    denied = _require_staff(request)
    if denied:
        return denied
    if request.method != 'POST':
        return {'status': 405, 'body': '405 Method Not Allowed'}

    with db.transaction() as cur:
        cur.execute("UPDATE bookings SET status = 'Completed' WHERE id = ?", (id,))
    return {'redirect': '/admin-bookings/'}


def admin_delete_booking(request, id):
    denied = _require_staff(request)
    if denied:
        return denied
    if request.method != 'POST':
        return {'status': 405, 'body': '405 Method Not Allowed'}

    with db.transaction() as cur:
        cur.execute("SELECT flight_id, status FROM bookings WHERE id = ?", (id,))
        row = cur.fetchone()
        if row:
            if row['status'] == 'Confirmed':
                cur.execute("UPDATE flights SET seats_available = seats_available + 1 WHERE id = ?", (row['flight_id'],))
            cur.execute("DELETE FROM payments WHERE booking_id = ?", (id,))
            cur.execute("DELETE FROM bookings WHERE id = ?", (id,))
    return {'redirect': '/admin-bookings/'}


def admin_users(request):
    denied = _require_staff(request)
    if denied:
        return denied

    db.cursor.execute("SELECT id, username, email, is_staff, full_name, is_active FROM users ORDER BY id DESC")
    users = [dict(r) for r in db.cursor.fetchall()]
    return _render('core/admin_users.html', request, {'users': users})


def admin_toggle_user(request, id):
    denied = _require_staff(request)
    if denied:
        return denied
    if request.method != 'POST':
        return {'status': 405, 'body': '405 Method Not Allowed'}
    if id == request.user.id:
        return {'redirect': '/admin-users/'}

    with db.transaction() as cur:
        cur.execute("UPDATE users SET is_active = NOT is_active WHERE id = ?", (id,))
    return {'redirect': '/admin-users/'}


def admin_messages(request):
    denied = _require_staff(request)
    if denied:
        return denied

    db.cursor.execute("SELECT * FROM contact_messages ORDER BY id DESC")
    messages = [dict(r) for r in db.cursor.fetchall()]
    return _render('core/admin_messages.html', request, {'messages': messages})


def admin_delete_message(request, id):
    denied = _require_staff(request)
    if denied:
        return denied
    if request.method != 'POST':
        return {'status': 405, 'body': '405 Method Not Allowed'}

    with db.transaction() as cur:
        cur.execute("DELETE FROM contact_messages WHERE id = ?", (id,))
    return {'redirect': '/admin-messages/'}


# ──────────────────────────────────────────
#  Route Registration (SSR + JSON REST API)
# ──────────────────────────────────────────
Router.add('/', home, name='home')
Router.add('/about/', about_view, name='about')
Router.add('/contact/', contact_view, name='contact')
Router.add('/search/', search_flights, name='search')
Router.add('/login/', login_view, name='login')
Router.add('/register/', register_view, name='register')
Router.add('/logout/', logout_view, name='logout')
Router.add('/my-bookings/', my_bookings, name='my_bookings')
Router.add('/reservation/<int:id>/', reservation_detail, name='reservation_detail')
Router.add('/book/<int:id>/', book_flight, name='book_flight')
Router.add('/admin-dashboard/', admin_dashboard, name='admin_dashboard')
Router.add('/admin-fleet/', admin_fleet, name='admin_fleet')
Router.add('/admin-bookings/', admin_bookings, name='admin_bookings')
Router.add('/admin-users/', admin_users, name='admin_users')
Router.add('/admin-toggle-user/<int:id>/', admin_toggle_user, name='admin_toggle_user')
Router.add('/admin-messages/', admin_messages, name='admin_messages')
Router.add('/admin-delete-message/<int:id>/', admin_delete_message, name='admin_delete_message')
Router.add('/admin-add-flight/', admin_add_flight, name='admin_add_flight')
Router.add('/admin-edit-flight/<int:id>/', admin_edit_flight, name='admin_edit_flight')
Router.add('/admin-complete-booking/<int:id>/', admin_complete_booking, name='admin_complete_booking')
Router.add('/admin-delete-booking/<int:id>/', admin_delete_booking, name='admin_delete_booking')

# JSON REST API Routes for separate Vercel frontend
Router.add('/api/health', api_views.api_health)
Router.add('/api/auth/register', api_views.api_register)
Router.add('/api/auth/login', api_views.api_login)
Router.add('/api/auth/logout', api_views.api_logout)
Router.add('/api/auth/me', api_views.api_me)
Router.add('/api/flights', api_views.api_flights_list)
Router.add('/api/flights/<int:id>', api_views.api_flight_detail)
Router.add('/api/bookings', api_views.api_bookings)
Router.add('/api/reservations/<int:id>', api_views.api_reservation_detail)
Router.add('/api/contact', api_views.api_contact)
Router.add('/api/admin/dashboard', api_views.api_admin_dashboard)
Router.add('/api/admin/flights', api_views.api_admin_add_flight)
Router.add('/api/admin/flights/<int:id>', api_views.api_admin_edit_flight)
Router.add('/api/admin/bookings', api_views.api_admin_bookings)
Router.add('/api/admin/bookings/<int:id>/complete', api_views.api_admin_complete_booking)
Router.add('/api/admin/bookings/<int:id>', api_views.api_admin_booking_item)
Router.add('/api/admin/users', api_views.api_admin_users)
Router.add('/api/admin/users/<int:id>/toggle', api_views.api_admin_toggle_user)
Router.add('/api/admin/messages', api_views.api_admin_messages)
Router.add('/api/admin/messages/<int:id>', api_views.api_admin_message_item)
