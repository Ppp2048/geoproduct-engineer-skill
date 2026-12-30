"""Compare duplicate ID detection from in-memory strings, including SQL transfer."""

from collections import Counter
from importlib import import_module
from statistics import median
from time import perf_counter


def benchmark(size: int) -> None:
    ids = [f"site_{i % (size * 9 // 10)}" for i in range(size)]
    python_times = []
    sql_times = []
    for _ in range(3):
        start = perf_counter()
        expected = {k: v for k, v in Counter(ids).items() if v > 1}
        python_times.append(perf_counter() - start)
        start = perf_counter()
        db = import_module("duckdb").connect(config={"threads": 1, "enable_external_access": False})
        try:
            result = dict(
                db.execute(
                    "SELECT id,count(*) FROM unnest(?) t(id) GROUP BY id HAVING count(*)>1", [ids]
                ).fetchall()
            )
        finally:
            db.close()
        sql_times.append(perf_counter() - start)
        if result != expected:
            raise ValueError("Duplicate counts differ")
    print(
        f"{size:,} IDs, {len(expected):,} duplicates: Python {median(python_times):.4f}s, "
        f"DuckDB {median(sql_times):.4f}s (median)"
    )


if __name__ == "__main__":
    for size in (100_000, 1_000_000):
        benchmark(size)
