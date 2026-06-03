import sqlite3
from datetime import datetime
import threading
from contextlib import contextmanager

class ParkingDB:
    def __init__(self, db_name="parking.db"):
        self.db_name = db_name
        self._local = threading.local()
        self.create_tables()

    @contextmanager
    def get_connection(self):
        if not hasattr(self._local, 'conn') or self._local.conn is None:
            self._local.conn = sqlite3.connect(self.db_name)
        try:
            yield self._local.conn
        except Exception as e:
            self._local.conn.rollback()
            raise e

    def create_tables(self):
        with self.get_connection() as conn:
            cursor = conn.cursor()

            cursor.execute('''
                CREATE TABLE IF NOT EXISTS logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    plate TEXT NOT NULL,
                    entry_time DATETIME NOT NULL,
                    exit_time DATETIME,
                    status TEXT NOT NULL CHECK(status IN ('parked', 'exited')),
                    amount REAL DEFAULT 0,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')

            cursor.execute('''
                CREATE TABLE IF NOT EXISTS settings (
                    id INTEGER PRIMARY KEY,
                    hourly_rate REAL DEFAULT 2.0
                )
            ''')

            cursor.execute("INSERT OR IGNORE INTO settings (id, hourly_rate) VALUES (1,2.0)")

            conn.commit()

    def get_rate(self):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT hourly_rate FROM settings WHERE id=1")
            return cursor.fetchone()[0]

    def update_rate(self, rate):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE settings SET hourly_rate=? WHERE id=1",(rate,))
            conn.commit()

    def process_car(self, plate):
        with self.get_connection() as conn:
            cursor = conn.cursor()

            cursor.execute(
                "SELECT id, entry_time FROM logs WHERE plate=? AND status='parked' ORDER BY id DESC LIMIT 1",
                (plate,)
            )

            record = cursor.fetchone()

            now = datetime.now()
            now_str = now.strftime("%Y-%m-%d %H:%M:%S")

            if record:
                log_id = record[0]
                entry_time = datetime.strptime(record[1], "%Y-%m-%d %H:%M:%S")
                duration = now - entry_time
                hours = max(duration.total_seconds() / 3600, 0.01)
                rate = self.get_rate()
                amount = round(hours * rate, 2)

                cursor.execute(
                    "UPDATE logs SET exit_time=?, status='exited', amount=? WHERE id=?",
                    (now_str, amount, log_id)
                )
                conn.commit()

                return {"success": True, "action": "EXIT", "plate": plate, "amount": amount}

            else:
                cursor.execute(
                    "INSERT INTO logs (plate,entry_time,status) VALUES (?,?, 'parked')",
                    (plate, now_str)
                )
                conn.commit()

                return {"success": True, "action": "ENTRY", "plate": plate}

    def delete_log(self, log_id):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM logs WHERE id=?",(log_id,))
            conn.commit()

    def add_manual_car(self, plate):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            cursor.execute(
                "INSERT INTO logs (plate,entry_time,status) VALUES (?,?, 'parked')",
                (plate, now)
            )
            conn.commit()

    def search_logs(self, plate=None, filter_type=None):
        with self.get_connection() as conn:
            cursor = conn.cursor()

            query = "SELECT * FROM logs WHERE 1=1"
            params = []

            if plate:
                query += " AND plate LIKE ?"
                params.append(f"%{plate}%")

            if filter_type == "parked":
                query += " AND status='parked'"
            elif filter_type == "exited":          # FIX: filter for exited cars
                query += " AND status='exited'"
            elif filter_type == "today":
                query += " AND date(entry_time)=date('now')"

            query += " ORDER BY id DESC LIMIT 100"
            cursor.execute(query, params)
            return cursor.fetchall()

    def get_all_logs(self, limit=100):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM logs ORDER BY id DESC LIMIT ?", (limit,))
            return cursor.fetchall()

    def get_parked_cars(self):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM logs WHERE status='parked' ORDER BY entry_time DESC")
            return cursor.fetchall()