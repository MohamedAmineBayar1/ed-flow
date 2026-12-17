from dataclasses import dataclass


@dataclass
class Event:
    t: float
    kind: str
    patient_id: int | None
    data: dict


class EventLog:
    def __init__(self) -> None:
        self._events: list[Event] = []

    def emit(self, e: Event) -> None:
        self._events.append(e)

    def since(self, index: int) -> list[Event]:
        return self._events[index:]

    @property
    def all(self) -> list[Event]:
        return self._events
