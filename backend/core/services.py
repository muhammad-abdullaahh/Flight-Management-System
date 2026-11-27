import datetime
import hashlib
import hmac
import math
import os
import re
import sqlite3
import uuid

from .database import db
from .models import Flight, User
from .strategies import CreditCardStrategy, EasyPaisaStrategy, PayPalStrategy, PaymentContext

PBKDF2_ITERATIONS = 260_000
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
USERNAME_RE = re.compile(r'^[A-Za-z0-9_.-]{3,30}$')
VALID_CATEGORIES = {'Domestic', 'International', 'Private'}

SEAT_LAYOUT = {
    'suite': ['A1', 'A2', 'A3', 'A4'],
    'premium': ['4A', '4B', '4C', '4D', '5A', '5B', '5C', '5D'],
    'main': ['12A', '12B', '12C', '12D', '13A', '13B', '13C', '13D'],
}
ALL_VALID_SEATS = {s for seats in SEAT_LAYOUT.values() for s in seats}

STRATEGY_MAP = {
    'card': CreditCardStrategy,
    'digital': EasyPaisaStrategy,
    'easypaisa': EasyPaisaStrategy,
    'swift': PayPalStrategy,
    'paypal': PayPalStrategy,
}


def is_unique_violation(exc):
    if isinstance(exc, sqlite3.IntegrityError):
        return True
    cls_name = type(exc).__name__
    return 'UniqueViolation' in cls_name or 'IntegrityError' in cls_name or 'unique' in str(exc).lower()


def hash_password(password):
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password, stored_hash):
    if not stored_hash or not stored_hash.startswith('pbkdf2_sha256$'):
        return False
    parts = stored_hash.split('$')
    if len(parts) != 4:
        return False
    try:
        iterations = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected = bytes.fromhex(parts[3])
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, iterations)
    return hmac.compare_digest(dk, expected)


def normalize_dt(value):
    val = str(value).strip().replace('T', ' ')
    if len(val) == 16:
        val += ':00'
    return val


def parse_flight_form(data):
    flight_number = str(data.get('flight_number', '')).strip()
    origin = str(data.get('origin', '')).strip()
    destination = str(data.get('destination', '')).strip()
    departure_time = normalize_dt(data.get('departure_time', ''))
    arrival_time = normalize_dt(data.get('arrival_time', ''))
    category = str(data.get('category', 'International')).strip()

    if not all([flight_number, origin, destination, departure_time, arrival_time]):
        raise ValueError("All flight fields are required.")
    if category not in VALID_CATEGORIES:
        raise ValueError("Invalid flight category.")

    try:
        price = float(data.get('price', ''))
    except (ValueError, TypeError):
        raise ValueError("Price must be a valid number.")
    if not math.isfinite(price) or price <= 0:
        raise ValueError("Price must be greater than 0.")

    raw_seats = data.get('seats', data.get('seats_available', ''))
    try:
        seats = int(raw_seats)
    except (ValueError, TypeError):
        raise ValueError("Seats must be a valid whole number.")
    if seats < 0 or seats > 1000:
        raise ValueError("Seats must be between 0 and 1000.")

    return {
        'flight_number': flight_number,
        'origin': origin,
        'destination': destination,
        'departure_time': departure_time,
        'arrival_time': arrival_time,
        'price': round(price, 2),
        'seats_available': seats,
        'category': category,
    }


def row_to_flight(r):
    return Flight(
        r['id'], r['flight_number'], r['origin'], r['destination'],
        str(r['departure_time']), str(r['arrival_time']),
        float(r['price']), int(r['seats_available']), r['category']
    )


def flight_to_dict(f):
    return {
        'id': f.id,
        'flight_number': f.flight_number,
        'origin': f.origin,
        'destination': f.destination,
        'departure_time': str(f.departure_time),
        'arrival_time': str(f.arrival_time),
        'price': float(f.price),
        'seats_available': int(f.seats_available),
        'category': f.category,
    }


def user_to_dict(u):
    return {
        'id': u.id,
        'username': u.username,
        'email': u.email,
        'is_staff': bool(u.is_staff),
        'full_name': u.full_name,
        'is_active': bool(u.is_active),
    }


def get_user_by_id(user_id):
    db.cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,))
    row = db.cursor.fetchone()
    if row:
        keys = row.keys()
        return User(
            row['id'],
            row['username'],
            row['email'],
            row['password'],
            row['is_staff'],
            full_name=row['full_name'] if 'full_name' in keys else '',
            is_active=row['is_active'] if 'is_active' in keys else True,
        )
    return None


def get_all_flights():
    db.cursor.execute("SELECT * FROM flights ORDER BY id ASC")
    return [row_to_flight(r) for r in db.cursor.fetchall()]


def search_flights_query(origin='', destination=''):
    origin = (origin or '').strip()
    destination = (destination or '').strip()
    if origin or destination:
        db.cursor.execute(
            "SELECT * FROM flights WHERE origin LIKE ? AND destination LIKE ? ORDER BY id ASC",
            (f"%{origin}%", f"%{destination}%")
        )
    else:
        db.cursor.execute("SELECT * FROM flights ORDER BY id ASC")
    return [row_to_flight(r) for r in db.cursor.fetchall()]


def get_flight_by_id(flight_id):
    db.cursor.execute("SELECT * FROM flights WHERE id = ?", (flight_id,))
    row = db.cursor.fetchone()
    return row_to_flight(row) if row else None


def get_occupied_seats(flight_id):
    db.cursor.execute(
        "SELECT seat_number FROM bookings WHERE flight_id = ? AND status != 'Cancelled' AND seat_number != ''",
        (flight_id,)
    )
    return {r['seat_number'] for r in db.cursor.fetchall()}


def ensure_demo_flights():
    flights = get_all_flights()
    if not flights:
        from .factories import DomainFactory
        try:
            DomainFactory.create_flight('SK-101', 'Karachi', 'Dubai', '2026-06-01 08:00:00', '2026-06-01 11:00:00', 299.0, 100, 'International')
            DomainFactory.create_flight('SK-202', 'Lahore', 'London', '2026-06-05 14:00:00', '2026-06-05 21:00:00', 599.0, 80, 'International')
            DomainFactory.create_flight('SK-303', 'Islamabad', 'Skardu', '2026-06-10 09:00:00', '2026-06-10 10:30:00', 149.0, 60, 'Domestic')
        except Exception as exc:
            if not is_unique_violation(exc):
                raise
        flights = get_all_flights()
    return flights


def ensure_admin_from_env():
    """Create initial admin user only if credentials are explicitly supplied via environment variables."""
    admin_password = os.environ.get('SKYBOUND_ADMIN_PASSWORD', '').strip()
    if not admin_password:
        return
    admin_username = os.environ.get('SKYBOUND_ADMIN_USERNAME', 'admin').strip() or 'admin'
    admin_email = os.environ.get('SKYBOUND_ADMIN_EMAIL', 'admin@skybound.aero').strip() or 'admin@skybound.aero'
    db.cursor.execute("SELECT id FROM users WHERE is_staff = 1 LIMIT 1")
    if db.cursor.fetchone():
        return
    try:
        from .factories import DomainFactory
        DomainFactory.create_user(admin_username, admin_email, hash_password(admin_password), is_staff=True, full_name='System Administrator')
    except Exception as exc:
        if not is_unique_violation(exc):
            raise


def authenticate_user(username, password):
    username = (username or '').strip()
    password = password or ''
    if not username or not password:
        raise ValueError("Please enter both username and password.")

    db.cursor.execute("SELECT * FROM users WHERE username = ?", (username,))
    row = db.cursor.fetchone()
    if not row or not verify_password(password, row['password']):
        raise ValueError("Invalid username or password. Please try again.")

    keys = row.keys()
    is_active = bool(row['is_active']) if 'is_active' in keys else True
    if not is_active:
        raise ValueError("This account has been restricted. Please contact support.")

    return get_user_by_id(row['id'])


def register_user(full_name, username, email, password):
    full_name = (full_name or '').strip()
    username = (username or '').strip()
    email = (email or '').strip()
    password = password or ''

    if not username or not email or not password:
        raise ValueError("Please fill in all required fields.")
    if not USERNAME_RE.match(username):
        raise ValueError("Username must be 3-30 characters (letters, numbers, _, ., -).")
    if not EMAIL_RE.match(email):
        raise ValueError("Please enter a valid email address.")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters.")

    hashed = hash_password(password)
    try:
        with db.transaction() as cur:
            cur.execute(
                "INSERT INTO users (username, email, password, is_staff, full_name, is_active) VALUES (?, ?, ?, ?, ?, ?)",
                (username, email, hashed, False, full_name, True)
            )
            new_id = cur.lastrowid
        return get_user_by_id(new_id)
    except Exception as exc:
        if is_unique_violation(exc):
            raise ValueError("Username already taken. Please choose another.")
        raise


def create_booking_atomic(user, flight_id, passenger_name, passenger_email, passport, seat_number, payment_method):
    passenger_name = (passenger_name or '').strip() or user.username
    passenger_email = (passenger_email or '').strip() or user.email
    passport = (passport or '').strip()
    seat_number = (seat_number or '').strip().upper()
    payment_method = (payment_method or 'card').strip().lower()

    if not passenger_name or not EMAIL_RE.match(passenger_email) or not passport:
        raise ValueError("Please provide valid passenger name, email, and passport/ID.")
    if seat_number not in ALL_VALID_SEATS:
        raise ValueError("Please select a valid seat.")
    if payment_method not in STRATEGY_MAP:
        raise ValueError("Please select a valid payment method.")

    booking_date = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    strategy = STRATEGY_MAP[payment_method]()

    try:
        with db.transaction() as cur:
            cur.execute(
                "SELECT id, price, seats_available, origin, destination FROM flights WHERE id = ?",
                (flight_id,)
            )
            f_row = cur.fetchone()
            if not f_row:
                raise LookupError("Flight not found.")
            if int(f_row['seats_available']) <= 0:
                raise ValueError("Sorry, this flight is sold out.")

            cur.execute(
                "SELECT id FROM bookings WHERE flight_id = ? AND seat_number = ? AND status != 'Cancelled'",
                (flight_id, seat_number)
            )
            if cur.fetchone():
                raise ValueError(f"Seat {seat_number} is already reserved. Please choose another seat.")

            payment_result = PaymentContext(strategy).execute_payment(f_row['price'])

            cur.execute(
                "UPDATE flights SET seats_available = seats_available - 1 WHERE id = ? AND seats_available > 0",
                (flight_id,)
            )
            if cur.rowcount != 1:
                raise ValueError("Unable to reserve seat. Please try again.")

            cur.execute(
                """INSERT INTO bookings
                   (user_id, flight_id, booking_date, status, seat_number, passenger_name, passenger_email, passport)
                   VALUES (?, ?, ?, 'Confirmed', ?, ?, ?, ?)""",
                (user.id, flight_id, booking_date, seat_number, passenger_name, passenger_email, passport)
            )
            booking_id = cur.lastrowid

            txn_id = f"TXN-{uuid.uuid4().hex[:12].upper()}"
            cur.execute(
                "INSERT INTO payments (booking_id, amount, method, transaction_id, status) VALUES (?, ?, ?, ?, 'Success')",
                (booking_id, f_row['price'], payment_method, txn_id)
            )
    except Exception as exc:
        if is_unique_violation(exc):
            raise ValueError(f"Seat {seat_number} is already reserved. Please choose another seat.")
        raise

    from .observers import booking_notifier
    booking_notifier.notify(
        user.id,
        f"Booking #{booking_id} confirmed ({f_row['origin']} → {f_row['destination']}, Seat {seat_number}). {payment_result}"
    )
    return booking_id


def save_contact_message(name, email, subject, message):
    name = (name or '').strip()
    email = (email or '').strip()
    subject = (subject or 'General Inquiry').strip() or 'General Inquiry'
    message = (message or '').strip()

    if not name or not message:
        raise ValueError("Name and message are required.")
    if not EMAIL_RE.match(email):
        raise ValueError("Please provide a valid email address.")
    if len(message) > 5000:
        raise ValueError("Message must be under 5000 characters.")

    created_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db.transaction() as cur:
        cur.execute(
            "INSERT INTO contact_messages (name, email, subject, message, created_at) VALUES (?, ?, ?, ?, ?)",
            (name[:120], email[:150], subject[:150], message, created_at)
        )
