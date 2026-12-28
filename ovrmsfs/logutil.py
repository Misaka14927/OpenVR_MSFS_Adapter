"""Thread-safe in-memory log buffer for the GUI."""

from __future__ import annotations

import collections
import logging
import threading
from typing import Deque


class RingBufferLogHandler(logging.Handler):
    """Store formatted log records in a bounded, thread-safe ring buffer.

    The GUI polls :meth:`get_since` with the last sequence number it displayed.
    """

    def __init__(self, maxlen: int = 1500) -> None:
        super().__init__()
        self._records: Deque[tuple[int, str]] = collections.deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._sequence = 0

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = self.format(record)
        except Exception:
            self.handleError(record)
            return
        with self._lock:
            self._sequence += 1
            self._records.append((self._sequence, message))

    def get_since(self, sequence: int) -> tuple[list[tuple[int, str]], int]:
        with self._lock:
            items = [item for item in self._records if item[0] > sequence]
            newest = self._sequence
        return items, newest

    def clear(self) -> None:
        with self._lock:
            self._records.clear()
