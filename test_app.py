import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app import create_server


class RentalTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "test.sqlite3"
        self.addCleanup(self.directory.cleanup)
        self.server = create_server("127.0.0.1", 0, self.path)
        self.addCleanup(self.server.server_close)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join)
        self.addCleanup(self.server.shutdown)
        today = date.today()
        self.start, self.end, self.next = (
            (today + timedelta(days=offset)).isoformat() for offset in (1, 3, 5)
        )

    def request(self, path, method="GET", body=None):
        request = Request(f"http://127.0.0.1:{self.server.server_port}{path}", method=method)
        if body is not None:
            request.data = json.dumps(body).encode()
            request.add_header("Content-Type", "application/json")
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            payload = response.read()
            self.assertEqual(response.headers["Access-Control-Allow-Origin"], "*")
            return response.status, json.loads(payload) if payload else None

    def book(self, start=None, end=None, car_id=1):
        return self.request("/bookings", "POST", {
            "car_id": car_id, "start": start or self.start, "end": end or self.end,
        })

    def test_booking_lifecycle(self):
        status, booking = self.book()
        self.assertEqual(status, 201)
        self.assertEqual(booking["total"], 4600)
        code = "/bookings/" + booking["code"]
        self.assertEqual(self.request(code), (200, booking))
        query = f"/cars?start={self.start}&end={self.end}"
        self.assertNotIn(1, [car["id"] for car in self.request(query)[1]])
        self.assertEqual(self.book()[0], 409)
        self.assertEqual(self.book(self.end, self.next)[0], 201)
        self.assertEqual(self.request(code, "DELETE")[1]["status"], "cancelled")
        self.assertIn(1, [car["id"] for car in self.request(query)[1]])
        self.assertEqual(self.book()[0], 201)

    def test_invalid_requests(self):
        self.assertEqual(self.request("/health"), (200, {"status": "ok"}))
        self.assertEqual(self.request("/bookings", "OPTIONS"), (204, None))
        self.assertEqual(self.request("/cars?start=bad")[0], 400)
        self.assertEqual(self.book(self.end, self.start)[0], 400)
        self.assertEqual(self.book(car_id=True)[0], 400)
        self.assertEqual(self.book(car_id=99)[0], 404)
        self.assertEqual(self.request("/bookings/missing", "DELETE")[0], 404)

    def test_concurrent_bookings(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(lambda _: self.book()[0], range(2))), [201, 409])

    def test_booking_persists(self):
        _, booking = self.book()
        with create_server("127.0.0.1", 0, self.path) as restarted:
            request = Request(f"http://127.0.0.1:{restarted.server_port}/bookings/{booking['code']}")
            thread = threading.Thread(target=restarted.serve_forever)
            thread.start()
            try:
                with urlopen(request, timeout=5) as response:
                    self.assertEqual(json.load(response), booking)
            finally:
                restarted.shutdown()
                thread.join()
