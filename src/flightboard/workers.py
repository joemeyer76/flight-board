"""The UI owns display state and history. Only workers touch network clients."""

import logging
import time
from concurrent.futures import ThreadPoolExecutor

from .aircraft import describe
from .enrich import Cache, Enricher
from .model import Flight

log = logging.getLogger(__name__)


class Pending(Exception):
    pass


class Poll:
    """One outstanding request, with the previous result available between polls."""

    def __init__(self, fetch, interval):
        self.fetch, self.interval = fetch, interval
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="poll")
        self.pending = self.error = self.value = None
        self.due = 0
        self.ready = False
        self.last_ok = None

    def get(self):
        now = time.monotonic()
        if self.pending and self.pending.done():
            try:
                self.value = self.pending.result()
                self.last_ok = time.time()
                self.error = None
            except Exception as e:
                self.error = e
            self.ready = True
            self.pending = None
            self.due = now + self.interval
        if not self.pending and now >= self.due:
            self.pending = self.pool.submit(self.fetch)
        return self.value

    def read(self):
        value = self.get()
        if not self.ready:
            raise Pending
        if self.error:
            raise self.error
        return value


class Visits:
    def __init__(self, path):
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="routes")
        self.path = path
        self.client = None
        self.jobs = {}

    def resolve(self, candidate):
        if self.client is None:
            self.client = Enricher(Cache(self.path))
        return self.client.flight(candidate)

    def start(self, c, now):
        a = c.ac
        name, kind = describe(a.type_code, a.category)
        if len(self.jobs) < 32:
            self.jobs[a.hex] = now, self.pool.submit(self.resolve, c)
        return Flight(
            hex=a.hex,
            callsign=a.callsign,
            aircraft_name=name,
            kind=kind,
            registration=a.registration,
            aircraft_type=a.type_code,
            altitude_ft=a.altitude_ft,
        )

    def drain(self, board):
        for key, (stamp, job) in list(self.jobs.items()):
            if not job.done():
                continue
            del self.jobs[key]
            try:
                f = job.result()
                board.stats.complete(f, stamp)
                if key in board.flights:
                    board.flights[key] = f, board.flights[key][1]
            except Exception:
                log.exception("Could not complete aircraft details")
