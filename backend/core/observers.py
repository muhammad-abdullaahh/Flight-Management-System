import datetime
from .database import db

# ── Observer Pattern (Pure Python, thread-safe) ────────────────────────────


class BookingObserver:
    """Concrete observer: writes a notification row to the database."""

    def update(self, user_id, message):
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            with db.transaction() as cur:
                cur.execute(
                    "INSERT INTO notifications (user_id, message, is_read, created_at) VALUES (?, ?, ?, ?)",
                    (user_id, message, False, now)
                )
        except Exception:
            pass  # Non-critical – never crash the booking flow


class BookingSubject:
    """Subject that manages observers and triggers notifications."""

    def __init__(self):
        self._observers = []

    def attach(self, observer):
        self._observers.append(observer)

    def notify(self, user_id, message):
        for observer in self._observers:
            observer.update(user_id, message)


# Singleton subject – ready to use across the app
booking_notifier = BookingSubject()
booking_notifier.attach(BookingObserver())
