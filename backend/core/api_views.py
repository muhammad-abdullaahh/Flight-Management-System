from .database import db
from .sessions import create_session, delete_session
from .services import (
    SEAT_LAYOUT,
    authenticate_user,
    create_booking_atomic,
    ensure_demo_flights,
    flight_to_dict,
    get_all_flights,
    get_flight_by_id,
    get_occupied_seats,
    is_unique_violation,
    parse_flight_form,
    register_user,
    save_contact_message,
    search_flights_query,
    user_to_dict,
)


def _json_err(status, message):
    return {'status': status, 'json': {'error': message}}


def _require_api_user(request):
    if not getattr(request, 'user', None):
        return _json_err(401, 'Authentication required.')
    return None


def _require_api_staff(request):
    err = _require_api_user(request)
    if err:
        return err
    if not getattr(request.user, 'is_staff', False):
        return _json_err(403, 'Administrator access required.')
    return None


def api_health(request):
    db.cursor.execute("SELECT 1 AS ok")
    row = db.cursor.fetchone()
    return {'status': 200, 'json': {'status': 'ok', 'database': db.backend, 'db_ok': bool(row)}}


def api_register(request):
    if request.method != 'POST':
        return _json_err(405, 'Method not allowed.')
    data = getattr(request, 'JSON', None) or request.POST
    try:
        user = register_user(
            data.get('full_name', ''),
            data.get('username', ''),
            data.get('email', ''),
            data.get('password', ''),
        )
    except ValueError as ve:
        return _json_err(400, str(ve))

    token = create_session(user.id, getattr(request, 'session_id', None))
    return {'status': 201, 'json': {'token': token, 'user': user_to_dict(user)}, 'set_cookie': token}


def api_login(request):
    if request.method != 'POST':
        return _json_err(405, 'Method not allowed.')
    data = getattr(request, 'JSON', None) or request.POST
    try:
        user = authenticate_user(data.get('username', ''), data.get('password', ''))
    except ValueError as ve:
        return _json_err(401, str(ve))

    token = create_session(user.id, getattr(request, 'session_id', None))
    return {'status': 200, 'json': {'token': token, 'user': user_to_dict(user)}, 'set_cookie': token}


def api_logout(request):
    if request.method != 'POST':
        return _json_err(405, 'Method not allowed.')
    sid = getattr(request, 'session_id', None)
    if sid:
        delete_session(sid)
    return {'status': 200, 'json': {'ok': True}, 'clear_cookie': True}


def api_me(request):
    err = _require_api_user(request)
    if err:
        return err
    return {'status': 200, 'json': {'user': user_to_dict(request.user)}}


def api_flights_list(request):
    if request.method == 'POST':
        return api_admin_add_flight(request)
    ensure_demo_flights()
    origin = request.GET.get('origin', '')
    destination = request.GET.get('destination', '')
    flights = search_flights_query(origin, destination)
    limit = request.GET.get('limit')
    if limit and str(limit).isdigit():
        flights = flights[:int(limit)]
    return {'status': 200, 'json': {'flights': [flight_to_dict(f) for f in flights]}}


def api_flight_detail(request, id):
    if request.method in ('PUT', 'PATCH'):
        return api_admin_edit_flight(request, id)
    flight = get_flight_by_id(id)
    if not flight:
        return _json_err(404, 'Flight not found.')
    occupied = sorted(get_occupied_seats(id))
    return {
        'status': 200,
        'json': {
            'flight': flight_to_dict(flight),
            'occupied_seats': occupied,
            'seat_layout': SEAT_LAYOUT,
        },
    }


def api_bookings(request):
    err = _require_api_user(request)
    if err:
        return err

    if request.method == 'POST':
        data = getattr(request, 'JSON', None) or request.POST
        try:
            flight_id = int(data.get('flight_id', 0))
        except (ValueError, TypeError):
            return _json_err(400, 'Valid flight_id is required.')
        try:
            booking_id = create_booking_atomic(
                request.user,
                flight_id,
                data.get('passenger_name', ''),
                data.get('passenger_email', ''),
                data.get('passport', ''),
                data.get('seat_number', ''),
                data.get('payment_method', 'card'),
            )
            return {'status': 201, 'json': {'booking_id': booking_id, 'status': 'Confirmed'}}
        except LookupError as le:
            return _json_err(404, str(le))
        except ValueError as ve:
            return _json_err(400, str(ve))

    db.cursor.execute("""
        SELECT b.id, b.booking_date, b.status, b.seat_number,
               f.id AS flight_id, f.flight_number, f.origin, f.destination, f.departure_time, f.price
        FROM bookings b
        JOIN flights f ON b.flight_id = f.id
        WHERE b.user_id = ?
        ORDER BY b.id DESC
    """, (request.user.id,))
    bookings = [
        {
            'id': r['id'],
            'booking_date': str(r['booking_date']),
            'status': r['status'],
            'seat_number': r['seat_number'] or 'Assigned',
            'flight': {
                'id': r['flight_id'],
                'flight_number': r['flight_number'],
                'origin': r['origin'],
                'destination': r['destination'],
                'departure_time': str(r['departure_time']),
                'price': float(r['price']),
            },
        }
        for r in db.cursor.fetchall()
    ]

    db.cursor.execute(
        "SELECT id, message, is_read, created_at FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT 10",
        (request.user.id,)
    )
    notifications = [
        {
            'id': n['id'],
            'message': n['message'],
            'is_read': bool(n['is_read']),
            'created_at': str(n['created_at']),
        }
        for n in db.cursor.fetchall()
    ]
    return {'status': 200, 'json': {'bookings': bookings, 'notifications': notifications}}


def api_reservation_detail(request, id):
    err = _require_api_user(request)
    if err:
        return err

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
        return _json_err(404, 'Reservation not found.')

    return {
        'status': 200,
        'json': {
            'booking': {
                'id': r['id'],
                'booking_date': str(r['booking_date']),
                'status': r['status'],
                'seat_number': r['seat_number'] or 'Assigned',
                'flight': {
                    'flight_number': r['flight_number'],
                    'origin': r['origin'],
                    'destination': r['destination'],
                    'departure_time': str(r['departure_time']),
                    'arrival_time': str(r['arrival_time']),
                    'price': float(r['price']),
                },
                'passenger': {
                    'username': r['passenger_name'] or r['username'],
                    'email': r['passenger_email'] or r['email'],
                },
            }
        },
    }


def api_contact(request):
    if request.method != 'POST':
        return _json_err(405, 'Method not allowed.')
    data = getattr(request, 'JSON', None) or request.POST
    try:
        save_contact_message(
            data.get('name', ''),
            data.get('email', ''),
            data.get('subject', 'General Inquiry'),
            data.get('message', ''),
        )
    except ValueError as ve:
        return _json_err(400, str(ve))
    return {'status': 201, 'json': {'ok': True, 'message': 'Message sent successfully.'}}


def api_admin_dashboard(request):
    err = _require_api_staff(request)
    if err:
        return err

    flights = get_all_flights()
    db.cursor.execute("SELECT COUNT(*) AS cnt FROM bookings")
    booking_count = int(db.cursor.fetchone()['cnt'])
    db.cursor.execute("SELECT COUNT(*) AS cnt FROM users")
    user_count = int(db.cursor.fetchone()['cnt'])
    db.cursor.execute("""
        SELECT COALESCE(SUM(p.amount), 0.0) AS total_rev
        FROM payments p
        JOIN bookings b ON p.booking_id = b.id
        WHERE p.status = 'Success' AND b.status != 'Cancelled'
    """)
    total_revenue = round(float(db.cursor.fetchone()['total_rev'] or 0.0), 2)

    return {
        'status': 200,
        'json': {
            'flights': [flight_to_dict(f) for f in flights],
            'flight_count': len(flights),
            'booking_count': booking_count,
            'user_count': user_count,
            'total_revenue': total_revenue,
        },
    }


def api_admin_add_flight(request):
    err = _require_api_staff(request)
    if err:
        return err
    if request.method != 'POST':
        return _json_err(405, 'Method not allowed.')
    raw = getattr(request, 'JSON', None) or request.POST
    try:
        data = parse_flight_form(raw)
    except ValueError as ve:
        return _json_err(400, str(ve))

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
            fid = cur.lastrowid
        return {'status': 201, 'json': {'id': fid, **data}}
    except Exception as exc:
        if is_unique_violation(exc):
            return _json_err(409, 'A flight with that tail number already exists.')
        raise


def api_admin_edit_flight(request, id):
    err = _require_api_staff(request)
    if err:
        return err
    if not get_flight_by_id(id):
        return _json_err(404, 'Flight not found.')
    raw = getattr(request, 'JSON', None) or request.POST
    try:
        data = parse_flight_form(raw)
    except ValueError as ve:
        return _json_err(400, str(ve))

    try:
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
        return {'status': 200, 'json': {'id': id, **data}}
    except Exception as exc:
        if is_unique_violation(exc):
            return _json_err(409, 'A flight with that tail number already exists.')
        raise


def api_admin_bookings(request):
    err = _require_api_staff(request)
    if err:
        return err

    db.cursor.execute("""
        SELECT b.id, b.booking_date, b.status, b.seat_number,
               u.username, u.email, f.flight_number, f.origin, f.destination, f.price
        FROM bookings b
        JOIN users u ON b.user_id = u.id
        JOIN flights f ON b.flight_id = f.id
        ORDER BY b.id DESC
    """)
    bookings = [
        {
            'id': r['id'],
            'booking_date': str(r['booking_date']),
            'status': r['status'],
            'seat_number': r['seat_number'] or 'Assigned',
            'user': {'username': r['username'], 'email': r['email']},
            'flight': {
                'flight_number': r['flight_number'],
                'origin': r['origin'],
                'destination': r['destination'],
                'price': float(r['price']),
            },
        }
        for r in db.cursor.fetchall()
    ]
    return {'status': 200, 'json': {'bookings': bookings}}


def api_admin_complete_booking(request, id):
    err = _require_api_staff(request)
    if err:
        return err
    if request.method != 'POST':
        return _json_err(405, 'Method not allowed.')
    with db.transaction() as cur:
        cur.execute("UPDATE bookings SET status = 'Completed' WHERE id = ?", (id,))
    return {'status': 200, 'json': {'ok': True}}


def api_admin_booking_item(request, id):
    err = _require_api_staff(request)
    if err:
        return err
    if request.method != 'DELETE':
        return _json_err(405, 'Method not allowed.')
    with db.transaction() as cur:
        cur.execute("SELECT flight_id, status FROM bookings WHERE id = ?", (id,))
        row = cur.fetchone()
        if not row:
            return _json_err(404, 'Booking not found.')
        if row['status'] == 'Confirmed':
            cur.execute("UPDATE flights SET seats_available = seats_available + 1 WHERE id = ?", (row['flight_id'],))
        cur.execute("DELETE FROM payments WHERE booking_id = ?", (id,))
        cur.execute("DELETE FROM bookings WHERE id = ?", (id,))
    return {'status': 200, 'json': {'ok': True}}


def api_admin_users(request):
    err = _require_api_staff(request)
    if err:
        return err
    db.cursor.execute("SELECT id, username, email, is_staff, full_name, is_active FROM users ORDER BY id DESC")
    users = [
        {
            'id': r['id'],
            'username': r['username'],
            'email': r['email'],
            'is_staff': bool(r['is_staff']),
            'full_name': r['full_name'] or '',
            'is_active': bool(r['is_active']),
        }
        for r in db.cursor.fetchall()
    ]
    return {'status': 200, 'json': {'users': users}}


def api_admin_toggle_user(request, id):
    err = _require_api_staff(request)
    if err:
        return err
    if request.method != 'POST':
        return _json_err(405, 'Method not allowed.')
    if id == request.user.id:
        return _json_err(400, 'You cannot restrict your own account.')
    with db.transaction() as cur:
        cur.execute("UPDATE users SET is_active = NOT is_active WHERE id = ?", (id,))
    return {'status': 200, 'json': {'ok': True}}


def api_admin_messages(request):
    err = _require_api_staff(request)
    if err:
        return err
    db.cursor.execute("SELECT * FROM contact_messages ORDER BY id DESC")
    messages = [
        {
            'id': r['id'],
            'name': r['name'],
            'email': r['email'],
            'subject': r['subject'],
            'message': r['message'],
            'created_at': str(r['created_at']),
        }
        for r in db.cursor.fetchall()
    ]
    return {'status': 200, 'json': {'messages': messages}}


def api_admin_message_item(request, id):
    err = _require_api_staff(request)
    if err:
        return err
    if request.method != 'DELETE':
        return _json_err(405, 'Method not allowed.')
    with db.transaction() as cur:
        cur.execute("DELETE FROM contact_messages WHERE id = ?", (id,))
    return {'status': 200, 'json': {'ok': True}}
