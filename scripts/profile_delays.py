"""Schema-agnostic profile of the delay files, so Dec 17 EDA can start the moment they are attached.

Usage: python scripts/profile_delays.py "data/raw/old/*.parquet" [more globs...]
Prints schema, row count, null share per column, low-cardinality value counts and min/max of date-like columns.
Next step (once the real column names are known): fill configs/columns.json and add the winter-pair queries.
"""
import sys
import duckdb

con = duckdb.connect()
for pattern in sys.argv[1:]:
    kind = "read_parquet" if pattern.endswith(".parquet") else "read_csv_auto"
    con.execute(f"CREATE OR REPLACE VIEW t AS SELECT * FROM {kind}('{pattern}')")
    n = con.execute("SELECT count(*) FROM t").fetchone()[0]
    cols = con.execute("DESCRIBE t").fetchall()
    print(f"\n=== {pattern}: {n:,} rows, {len(cols)} columns")
    for name, typ, *_ in cols:
        q = f'"{name}"'
        nulls, distinct = con.execute(f"SELECT avg(({q} IS NULL)::INT), approx_count_distinct({q}) FROM t").fetchone()
        line = f"  {name:32} {typ:14} null={nulls:6.1%} distinct~{distinct:,}"
        if any(k in typ.upper() for k in ("DATE", "TIMESTAMP")):
            lo, hi = con.execute(f"SELECT min({q}), max({q}) FROM t").fetchone(); line += f"  range {lo} -> {hi}"
        print(line)
        if distinct <= 12:
            vals = con.execute(f"SELECT {q}, count(*) c FROM t GROUP BY 1 ORDER BY c DESC").fetchall()
            print("      values:", [(v, f"{c/n:.1%}") for v, c in vals])
