"""stryker-uc07-pipeline-agent-lineage-sync: snapshot Unity Catalog system lineage for the estate schema.

Runs as the job owner (who can read system.access.*) and writes the latest event per edge into
uc_table_lineage / uc_column_lineage (<= 100 rows each), so the app service principal, which cannot read the
system schema, still sees real Unity Catalog lineage. Exits only on error (sys.exit(0) would mark the run failed).
"""
import argparse

from pyspark.sql import SparkSession

ap = argparse.ArgumentParser()
ap.add_argument("--catalog", required=True)
ap.add_argument("--schema", required=True)
args = ap.parse_args()
cat, sch = args.catalog, args.schema
fq = f"{cat}.{sch}"
spark = SparkSession.builder.getOrCreate()


def short(col: str) -> str:
    return (f"CASE WHEN {col} LIKE '{cat}.{sch}.%' THEN substring({col}, {len(cat) + len(sch) + 3}) ELSE {col} END")


spark.sql(f"""
INSERT OVERWRITE {fq}.uc_table_lineage
SELECT {short('source_table_full_name')}, CAST(NULL AS STRING), {short('target_table_full_name')}, CAST(NULL AS STRING),
       max_by(entity_type, event_time), max(event_time)
FROM system.access.table_lineage
WHERE event_date >= date_sub(current_date(), 90)
  AND source_table_full_name IS NOT NULL AND target_table_full_name IS NOT NULL
  AND ((target_table_catalog = '{cat}' AND target_table_schema = '{sch}') OR (source_table_catalog = '{cat}' AND source_table_schema = '{sch}'))
GROUP BY 1, 3
ORDER BY 6 DESC
LIMIT 100
""")
spark.sql(f"""
INSERT OVERWRITE {fq}.uc_column_lineage
SELECT {short('source_table_full_name')}, lower(source_column_name), {short('target_table_full_name')}, lower(target_column_name),
       max_by(entity_type, event_time), max(event_time)
FROM system.access.column_lineage
WHERE event_date >= date_sub(current_date(), 90)
  AND source_table_full_name IS NOT NULL AND target_table_catalog = '{cat}' AND target_table_schema = '{sch}'
GROUP BY 1, 2, 3, 4
ORDER BY 6 DESC
LIMIT 100
""")
t = spark.table(f"{fq}.uc_table_lineage").count()
c = spark.table(f"{fq}.uc_column_lineage").count()
print(f"lineage snapshot: {t} table edges, {c} column edges")
if t == 0:
    raise RuntimeError("no Unity Catalog lineage events found for the schema yet (re-run after the estate build)")
