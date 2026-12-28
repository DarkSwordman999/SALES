from time import perf_counter
from pathlib import Path
from statistics import median, quantiles
import os
import uuid
from .db import pg, ch
from .router import query, execute, Query
from .sync import run


def measure(fn):
    start = perf_counter()
    result = fn()
    return perf_counter() - start, result


def benchmark():
    if os.getenv("BENCH_DEMO") != "1":
        raise RuntimeError("Run only in isolated demo with BENCH_DEMO=1")
    token = str(uuid.uuid4())

    def seed(n):
        with pg() as p:
            p.execute(
                """INSERT INTO sales_operations.sale(store_id,product_id,terminal_id,receipt_no,quantity,unit_price)
             SELECT 1,1,%s,gen_random_uuid()::text,1+(i%%5),12.34 FROM generate_series(1,%s) i""",
                (token, n),
            )
            p.execute("ANALYZE sales_operations.sale")

    seed(int(os.getenv("BENCH_ROWS", "200000")))
    full, x = measure(lambda: run("sync-full"))
    seed(1000)
    inc, y = measure(run)
    assert y["sale"]["rows"] == 1000
    lines = [
        "# Замеры SALES",
        "",
        "|Запрос|Путь|p50, мс|p95, мс|",
        "|---|---|---:|---:|",
    ]
    with pg() as p, ch() as c:
        size = p.execute(
            "SELECT pg_total_relation_size('sales_operations.sale')"
        ).fetchone()[0]
        compressed = c.query(
            "SELECT sum(bytes_on_disk) FROM system.parts WHERE active AND database=currentDatabase() AND table='sales_flat'"
        ).first_row[0]
        for op in ("sum", "avg", "count"):
            q = Query(
                table="sale",
                aggregate=op,
                field="amount",
                group_by=["store_id"],
                order_by=["store_id"],
            )
            ref = execute(q, "postgres", p)
            query(q)
            times = {}
            for engine in ("postgres", "clickhouse", "cache"):

                def once():
                    if engine == "cache":
                        response = query(q)
                        assert response["engine"] == "cache"
                        return response["rows"]
                    if engine == "clickhouse":
                        return execute(q, engine, None)
                    with pg() as conn:
                        return execute(q, engine, conn)

                assert once() == ref
                samples = [measure(once)[0] * 1000 for _ in range(30)]
                times[engine] = median(samples)
                lines.append(
                    f"|{op}|{engine}|{median(samples):.3f}|{quantiles(samples, n=100, method='inclusive')[94]:.3f}|"
                )
            lines.append(
                f"|{op}|p50 PG / CH|{times['postgres'] / times['clickhouse']:.2f}×|—|"
            )
    n = sum(v["rows"] for v in x.values())
    lines.extend(
        [
            "",
            f"Полная загрузка {n} строк за {full:.4f} с ({full / n:.8f} с/строку).",
            f"Инкремент 1000 строк за {inc:.4f} с ({inc / 1000:.8f} с/строку).",
            f"PostgreSQL с индексами {size} байт, активные части ClickHouse {compressed} байт. Отношение {size / compressed:.2f}×.",
            "Значения выше 1× означают выигрыш ClickHouse по соответствующей метрике. Сравнение включает открытие соединений. Размеры относятся только к продажам.",
        ]
    )
    Path("docs/benchmarks.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    print(*lines, sep="\n")
