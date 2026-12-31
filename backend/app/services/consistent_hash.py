import bisect
import hashlib
from typing import Iterable


class ConsistentHashRing:
    """Deterministic consistent hash ring with virtual nodes.

    Adding or removing a shard only remaps ~1/N of keys instead of reshuffling
    the entire keyspace (unlike naive modulo hashing).
    """

    def __init__(self, nodes: Iterable[str] = (), vnodes: int = 100) -> None:
        self.vnodes = vnodes
        self._ring: list[int] = []
        self._map: dict[int, str] = {}
        for node in nodes:
            self.add_node(node)

    @staticmethod
    def _hash(key: str) -> int:
        digest = hashlib.sha256(key.encode("utf-8")).digest()
        return int.from_bytes(digest[:8], "big")

    def add_node(self, node_id: str) -> None:
        for i in range(self.vnodes):
            h = self._hash(f"{node_id}#vn{i}")
            if h not in self._map:
                self._map[h] = node_id
                bisect.insort(self._ring, h)

    def get_node(self, key: str) -> str | None:
        if not self._ring:
            return None
        h = self._hash(key)
        idx = bisect.bisect_right(self._ring, h)
        if idx == len(self._ring):
            idx = 0
        return self._map[self._ring[idx]]

    def get_distribution_plan(self, keys: Iterable[str]) -> dict[str, str]:
        result: dict[str, str] = {}
        for k in keys:
            node = self.get_node(k)
            if node is not None:
                result[k] = node
        return result
