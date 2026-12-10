"""HTTP API for a demonstration car rental service."""
import json
import os
import secrets
import sqlite3
from contextlib import closing
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

CARS = [
    (1, "Kia Rio", "Эконом", 2300),
    (2, "Hyundai Solaris", "Эконом", 2500),
    (3, "Toyota Camry", "Комфорт", 4300),
    (4, "Renault Duster", "Кроссовер", 3600),
]
OVERLAP = "car_id = cars.id AND cancelled = 0 AND start_date < ? AND end_date > ?"


class ApiError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


def dates(start, end):
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        if first.isoformat() != start or last.isoformat() != end:
            raise ValueError
        days = (last - first).days
        if not 1 <= days <= 30 or first < date.today():
            raise ValueError
    except (ValueError, TypeError):
        raise ApiError(400, "Укажите даты в формате ГГГГ-ММ-ДД и срок от 1 до 30 дней, начиная с сегодняшнего дня.")
    return days


def initialize(db_path):
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS cars (
                id INTEGER PRIMARY KEY, model TEXT NOT NULL, category TEXT NOT NULL,
                daily_rate INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bookings (
                code TEXT PRIMARY KEY, car_id INTEGER NOT NULL REFERENCES cars(id),
                start_date TEXT NOT NULL, end_date TEXT NOT NULL, total INTEGER NOT NULL,
                cancelled INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS booking_dates
                ON bookings(car_id, cancelled, start_date, end_date);
        """)
        db.executemany("INSERT OR IGNORE INTO cars VALUES (?, ?, ?, ?)", CARS)


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, data=None):
        self.send_response(status)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-store")
        if data is not None:
            payload = json.dumps(data, ensure_ascii=False).encode()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if data is not None:
            self.wfile.write(payload)

    def options(self):
        self.respond(204)

    do_OPTIONS = options

    def body(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                raise ValueError
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError
            return body
        except (ValueError, RecursionError):
            raise ApiError(400, "Ожидается JSON-объект размером до 4096 байт.")

    def handle_api(self):
        url = urlsplit(self.path)
        try:
            with closing(sqlite3.connect(self.server.db_path)) as db, db:
                db.row_factory = sqlite3.Row
                result = self.route(db, url)
        except ApiError as error:
            result = error.status, {"error": error.message}
        self.respond(*result)

    do_GET = handle_api
    do_POST = handle_api
    do_DELETE = handle_api

    def route(self, db, url):
        if self.command == "GET" and url.path == "/health":
            db.execute("SELECT id FROM cars LIMIT 1").fetchone()
            return 200, {"status": "ok"}
        if self.command == "GET" and url.path == "/cars":
            query = parse_qs(url.query, keep_blank_values=True)
            sql = "SELECT * FROM cars"
            params = ()
            if "start" in query or "end" in query:
                start, end = (query.get(key, [None])[0] for key in ("start", "end"))
                dates(start, end)
                sql += f" WHERE NOT EXISTS (SELECT 1 FROM bookings WHERE {OVERLAP})"
                params = (end, start)
            return 200, [dict(car) for car in db.execute(sql + " ORDER BY id", params)]
        if self.command == "POST" and url.path == "/bookings":
            return self.create_booking(db)
        if url.path.startswith("/bookings/"):
            code = url.path.removeprefix("/bookings/")
            if self.command == "DELETE":
                booking = db.execute(
                    "UPDATE bookings SET cancelled = 1 WHERE code = ? RETURNING *", (code,)
                ).fetchone()
            elif self.command == "GET":
                booking = db.execute("SELECT * FROM bookings WHERE code = ?", (code,)).fetchone()
            else:
                raise ApiError(404, "Маршрут не найден.")
            if booking is None:
                raise ApiError(404, "Бронь не найдена.")
            return 200, booking_data(booking)
        raise ApiError(404, "Маршрут не найден.")

    def create_booking(self, db):
        body = self.body()
        car_id = body.get("car_id")
        if type(car_id) is not int or not 1 <= car_id <= 2**63 - 1:
            raise ApiError(400, "Укажите допустимый номер автомобиля.")
        start, end = body.get("start"), body.get("end")
        days = dates(start, end)
        db.execute("BEGIN IMMEDIATE")
        car = db.execute(
            f"""SELECT daily_rate, EXISTS (SELECT 1 FROM bookings WHERE {OVERLAP}) AS busy
                FROM cars WHERE id = ?""",
            (end, start, car_id),
        ).fetchone()
        if car is None:
            raise ApiError(404, "Автомобиль не найден.")
        if car["busy"]:
            raise ApiError(409, "Автомобиль уже забронирован на эти даты.")
        booking = db.execute(
            """INSERT INTO bookings(code, car_id, start_date, end_date, total)
               VALUES (?, ?, ?, ?, ?) RETURNING *""",
            (secrets.token_urlsafe(24), car_id, start, end, days * car["daily_rate"]),
        ).fetchone()
        return 201, booking_data(booking)

    def log_request(self, code="-", size="-"):
        # Booking codes must stay out of request logs.
        path = urlsplit(self.path).path
        if path.startswith("/bookings/"):
            path = "/bookings/{code}"
        self.log_message("%s %s %s", self.command, path, code)


def booking_data(row):
    return {
        "code": row["code"], "car_id": row["car_id"],
        "start": row["start_date"], "end": row["end_date"],
        "total": row["total"], "status": "cancelled" if row["cancelled"] else "active",
    }


def create_server(host, port, db_path):
    initialize(db_path)
    server = ThreadingHTTPServer((host, port), Handler)
    server.db_path = db_path
    return server


if __name__ == "__main__":
    with create_server("0.0.0.0", int(os.getenv("PORT", "8000")),
                       os.getenv("DB_PATH", "data/rental.sqlite3")) as server:
        server.serve_forever()
