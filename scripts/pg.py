"""Run SQL against the app's Lakebase schema as the CLI user (databricks_superuser) - for verification and row counts.

    .venv/bin/python scripts/pg.py "SELECT count(*) FROM stryker_uc07_pipeline_agent.tickets"
"""
import json
import shutil
import socket
import subprocess
import sys

import psycopg

PROFILE = "fevm-serverless-stable-bico5u"
EP = "projects/stryker-demo/branches/production/endpoints/primary"


def cli(*args):
    return json.loads(subprocess.run(["databricks", *args, "--profile", PROFILE, "-o", "json"], check=True, capture_output=True, text=True).stdout)


def main():
    host = cli("postgres", "get-endpoint", EP)["status"]["hosts"]["host"]
    token = cli("postgres", "generate-database-credential", EP)["token"]
    user = cli("current-user", "me")["userName"]
    kw = {"host": host, "dbname": "databricks_postgres", "user": user, "password": token, "sslmode": "require"}
    try:
        socket.getaddrinfo(host, 5432)
    except OSError:
        ip = subprocess.run([shutil.which("dig") or "dig", "+short", host], capture_output=True, text=True).stdout.split()
        kw["hostaddr"] = next(x for x in ip if x.count(".") == 3)
    with psycopg.connect(**kw, autocommit=True) as conn:
        for stmt in sys.argv[1:]:
            cur = conn.execute(stmt)
            if cur.description:
                cols = [d.name for d in cur.description]
                print(" | ".join(cols))
                for r in cur.fetchall():
                    print(" | ".join(str(v) for v in r))
            else:
                print(f"OK ({cur.rowcount} rows)")


if __name__ == "__main__":
    main()
