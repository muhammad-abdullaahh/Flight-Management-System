from .models import Flight, Booking, User
from .database import db
import datetime


class DomainFactory:
    @staticmethod
    def create_user(username, email, password, is_staff=0, full_name=''):
        with db.transaction() as cur:
            cur.execute(
                "INSERT INTO users (username, email, password, is_staff, full_name, is_active) VALUES (?, ?, ?, ?, ?, ?)",
                (username, email, password, bool(is_staff), full_name, True)
            )
            user_id = cur.lastrowid
        return User(user_id, username, email, password, bool(is_staff), full_name=full_name, is_active=True)

    @staticmethod
    def create_flight(flight_number, origin, destination, departure_time, arrival_time, price, seats, category='Domestic'):
        with db.transaction() as cur:
            cur.execute(
                "INSERT INTO flights (flight_number, origin, destination, departure_time, arrival_time, price, seats_available, category) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (flight_number, origin, destination, departure_time, arrival_time, price, seats, category)
            )
            flight_id = cur.lastrowid
        return Flight(flight_id, flight_number, origin, destination, departure_time, arrival_time, price, seats, category)

    @staticmethod
    def create_booking(user, flight, seat_number='', passenger_name='', passenger_email='', passport=''):
        date_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with db.transaction() as cur:
            cur.execute(
                """INSERT INTO bookings
                   (user_id, flight_id, booking_date, status, seat_number, passenger_name, passenger_email, passport)
                   VALUES (?, ?, ?, 'Confirmed', ?, ?, ?, ?)""",
                (user.id, flight.id, date_str, seat_number, passenger_name, passenger_email, passport)
            )
            booking_id = cur.lastrowid
        return Booking(booking_id, user, flight, date_str, 'Confirmed', seat_number, passenger_name, passenger_email, passport)
