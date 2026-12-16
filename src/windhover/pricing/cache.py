"""A small in-memory cache whose entries expire and whose size is capped (CLAUDE.md:
"Caches are size-limited and expire"). Used for trade results and poe.ninja prices.

No timers: expired entries are dropped when they are looked at or when room is needed.
"""
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable
from typing import Generic, TypeVar

V = TypeVar("V")


class TTLCache(Generic[V]):
    def __init__(self, ttl: float, max_entries: int, clock: Callable[[], float] = time.monotonic):
        if ttl <= 0 or max_entries <= 0:
            raise ValueError("ttl and max_entries must be positive")
        self.ttl = ttl
        self.max_entries = max_entries
        self._clock = clock
        self._items: OrderedDict[Hashable, tuple[float, V]] = OrderedDict()

    def get(self, key: Hashable) -> V | None:
        """The value if present and not expired (it then counts as recently used), else None."""
        item = self._items.get(key)
        if item is None:
            return None
        expires, value = item
        if self._clock() >= expires:
            del self._items[key]
            return None
        self._items.move_to_end(key)
        return value

    def age(self, key: Hashable) -> float | None:
        """Seconds since the entry was stored, or None if absent/expired."""
        if self.get(key) is None:
            return None
        return self._clock() - (self._items[key][0] - self.ttl)

    def put(self, key: Hashable, value: V) -> None:
        now = self._clock()
        self._items[key] = (now + self.ttl, value)
        self._items.move_to_end(key)
        if len(self._items) > self.max_entries:
            for k in [k for k, (expires, _) in self._items.items() if now >= expires]:
                del self._items[k]
            while len(self._items) > self.max_entries:
                self._items.popitem(last=False)   # least recently used

    def clear(self) -> None:
        self._items.clear()

    def __len__(self) -> int:
        return len(self._items)
