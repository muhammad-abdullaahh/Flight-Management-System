import argparse
import getpass
import os
import sqlite3
import sys
from datetime import datetime, timedelta

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from core.custom_views import hash_password  # noqa: E402
from core.database import db  # noqa: E402
from core.factories import DomainFactory  # noqa: E402


def seed_flights():
    now = datetime.now()
    flights_data = [
        {
            'flight_number': 'SK-101',
            'origin': 'Karachi',
            'destination': 'Dubai',
            'departure_time': (now + timedelta(days=1, hours=8)).strftime('%Y-%m-%d %H:%M:%S'),
            'arrival_time': (now + timedelta(days=1, hours=11)).strftime('%Y-%m-%d %H:%M:%S'),
            'price': 299.00,
            'seats': 100,
            'category': 'International',
        },
        {
            'flight_number': 'SK-202',
            'origin': 'Lahore',
            'destination': 'London',
            'departure_time': (now + timedelta(days=2, hours=14)).strftime('%Y-%m-%d %H:%M:%S'),
            'arrival_time': (now + timedelta(days=2, hours=21)).strftime('%Y-%m-%d %H:%M:%S'),
            'price': 599.00,
            'seats': 80,
            'category': 'International',
        },
        {
            'flight_number': 'SK-303',
            'origin': 'Islamabad',
            'destination': 'Skardu',
            'departure_time': (now + timedelta(days=3, hours=9)).strftime('%Y-%m-%d %H:%M:%S'),
            'arrival_time': (now + timedelta(days=3, hours=10, minutes=30)).strftime('%Y-%m-%d %H:%M:%S'),
            'price': 149.00,
            'seats': 60,
            'category': 'Domestic',
        },
    ]

    created = 0
    for data in flights_data:
        db.cursor.execute("SELECT id FROM flights WHERE flight_number = ?", (data['flight_number'],))
        if not db.cursor.fetchone():
            DomainFactory.create_flight(
                data['flight_number'],
                data['origin'],
                data['destination'],
                data['departure_time'],
                data['arrival_time'],
                data['price'],
                data['seats'],
                data['category'],
            )
            created += 1
    print(f"Sample flights seeded ({created} created).")


def seed_admin(username, email, password):
    if len(password) < 8:
        raise ValueError("Admin password must be at least 8 characters.")
    try:
        DomainFactory.create_user(username, email, hash_password(password), is_staff=1, full_name='System Administrator')
        print(f"Admin user '{username}' created.")
    except sqlite3.IntegrityError:
        print(f"Admin user '{username}' already exists.")


def main():
    parser = argparse.ArgumentParser(description="Seed SkyBound SQLite database.")
    parser.add_argument('--create-admin', action='store_true', help='Create an administrator user interactively or via env.')
    parser.add_argument('--admin-username', default=os.environ.get('SKYBOUND_ADMIN_USERNAME', 'admin'))
    parser.add_argument('--admin-email', default=os.environ.get('SKYBOUND_ADMIN_EMAIL', 'admin@skybound.aero'))
    args = parser.parse_args()

    seed_flights()

    env_password = os.environ.get('SKYBOUND_ADMIN_PASSWORD', '').strip()
    if args.create_admin or env_password:
        password = env_password or getpass.getpass(f"Password for admin '{args.admin_username}': ")
        seed_admin(args.admin_username, args.admin_email, password)


if __name__ == '__main__':
    main()
