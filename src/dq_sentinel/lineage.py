"""The lineage graph from dashboard metrics back to source columns."""

from __future__ import annotations

from collections import deque
from pathlib import Path

import yaml

from dq_sentinel.config import LINEAGE_FILE

SOURCES = ("pos_sales", "deliveries", "stock_counts", "waste_log")
DENOMINATOR = " (denominator)"


class Lineage:
    """`sources` are the tables whose columns count as leaves; `mart` is the table
    a bare metric name belongs to. The defaults are the café pipeline's."""

    def __init__(
        self,
        graph: dict[str, list[str]],
        sources: tuple[str, ...] = SOURCES,
        mart: str = "daily_store_kpis",
    ) -> None:
        self.sources = tuple(sources)
        self.mart = mart
        # node -> [(parent, step cost)]; a denominator input costs two steps.
        self.graph = {
            node: [
                (p.removesuffix(DENOMINATOR), 2 if p.endswith(DENOMINATOR) else 1) for p in parents
            ]
            for node, parents in graph.items()
        }

    @classmethod
    def load(cls, path: Path = LINEAGE_FILE, **kw) -> Lineage:
        return cls(yaml.safe_load(path.read_text()), **kw)

    def upstream(self, metric: str) -> dict[str, int]:
        """Every node above `metric`, with its distance in steps."""
        start = metric if "." in metric else f"{self.mart}.{metric}"
        seen: dict[str, int] = {}
        queue = deque([(start, 0)])
        while queue:
            node, dist = queue.popleft()
            for parent, cost in self.graph.get(node, []):
                if parent not in seen or seen[parent] > dist + cost:
                    seen[parent] = dist + cost
                    queue.append((parent, dist + cost))
        return seen

    def source_columns(self, metric: str) -> dict[str, int]:
        return {n: d for n, d in self.upstream(metric).items() if n.split(".")[0] in self.sources}

    def source_tables(self, metric: str) -> dict[str, int]:
        tables: dict[str, int] = {}
        for node, dist in self.source_columns(metric).items():
            table = node.split(".")[0]
            tables[table] = min(dist, tables.get(table, dist))
        return tables
