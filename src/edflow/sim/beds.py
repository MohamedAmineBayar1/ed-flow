"""Capacity pool with a dynamic priority queue (beds, rooms and staff)."""

from collections.abc import Callable
from dataclasses import dataclass

import simpy


@dataclass
class _Request:
    patient_id: int
    priority_fn: Callable[[int], float]
    seq: int
    event: simpy.Event


class BedPool:
    """A pool of `capacity` identical places.

    Waiting requests are served by the highest `priority_fn(patient_id)`, evaluated
    when a place frees (not when the request was made), so priorities may change
    while patients wait. Ties go to the earliest request. Unlike
    `simpy.PriorityResource`, the order is not frozen at request time.
    """

    def __init__(self, env: simpy.Environment, name: str, capacity: int):
        self.env = env
        self.name = name
        self._capacity = max(0, int(capacity))
        self.holders: list[int] = []
        self._queue: list[_Request] = []
        self._seq = 0

    @property
    def capacity(self) -> int:
        return self._capacity

    @capacity.setter
    def capacity(self, value: int) -> None:
        """Change capacity. An increase serves waiting requests at once; a decrease
        never evicts holders, it only stops new grants until usage drops."""
        self._capacity = max(0, int(value))
        self._serve()

    @property
    def used(self) -> int:
        return len(self.holders)

    @property
    def waiting(self) -> list[int]:
        return [r.patient_id for r in self._queue]

    def request(self, patient_id: int, priority_fn: Callable[[int], float]) -> simpy.Event:
        event = self.env.event()
        self._queue.append(_Request(patient_id, priority_fn, self._seq, event))
        self._seq += 1
        self._serve()
        return event

    def release(self, patient_id: int) -> None:
        self.holders.remove(patient_id)
        self._serve()

    def cancel(self, patient_id: int) -> bool:
        """Withdraw a waiting (not yet granted) request."""
        before = len(self._queue)
        self._queue = [r for r in self._queue if r.patient_id != patient_id]
        return len(self._queue) < before

    def _serve(self) -> None:
        while self._queue and self.used < self._capacity:
            best = max(self._queue, key=lambda r: (r.priority_fn(r.patient_id), -r.seq))
            self._queue.remove(best)
            self.holders.append(best.patient_id)
            best.event.succeed()
