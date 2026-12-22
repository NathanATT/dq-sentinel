"""The lineage graph from dashboard metrics back to source columns."""

from __future__ import annotations

from collections import deque
from pathlib import Path

import yaml

from dq_sentinel.config import LINEAGE_FILE

SOURCES = ("pos_sales", "deliveries", "stock_counts", "waste_log")


class Lineage:
    def __init__(self, graph: dict[str, list[str]]) -> None:
        self.graph = graph

    @classmethod
    def load(cls, path: Path = LINEAGE_FILE) -> Lineage:
        return cls(yaml.safe_load(path.read_text()))

    def upstream(self, metric: str) -> dict[str, int]:
        """Every node above `metric`, with its distance in steps."""
        start = metric if "." in metric else f"daily_store_kpis.{metric}"
        seen: dict[str, int] = {}
        queue = deque([(start, 0)])
        while queue:
            node, dist = queue.popleft()
            for parent in self.graph.get(node, []):
                if parent not in seen or seen[parent] > dist + 1:
                    seen[parent] = dist + 1
                    queue.append((parent, dist + 1))
        return seen

    def source_columns(self, metric: str) -> dict[str, int]:
        return {n: d for n, d in self.upstream(metric).items() if n.split(".")[0] in SOURCES}

    def source_tables(self, metric: str) -> dict[str, int]:
        tables: dict[str, int] = {}
        for node, dist in self.source_columns(metric).items():
            table = node.split(".")[0]
            tables[table] = min(dist, tables.get(table, dist))
        return tables
