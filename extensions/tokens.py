"""Independent token/usage projection. No access to documents or the evaluation DB."""

import json

from fastapi import Depends

from .base import DB, admin, call, periodic


def register(app):
    db = DB(
        "tokens",
        """CREATE TABLE IF NOT EXISTS metrics(seq INTEGER PRIMARY KEY,kind TEXT,at INTEGER,body TEXT);
    CREATE TABLE IF NOT EXISTS snapshots(id INTEGER PRIMARY KEY,body TEXT);""",
    )

    def refresh():
        with db.tx(False) as c:
            cursor = c.execute("SELECT coalesce(max(seq),0) FROM metrics").fetchone()[0]
        events = call("events", "events?after=" + str(cursor), timeout=3)
        with db.tx() as c:
            c.executemany(
                "INSERT OR IGNORE INTO metrics VALUES(?,?,?,?)",
                [(r["seq"], r["kind"], r["at"], r["metrics"]) for r in events],
            )

    def sync():
        costs = call("evolution", "costs", timeout=3)
        with db.tx() as c:
            c.execute(
                "INSERT OR REPLACE INTO snapshots VALUES(1,?)", (json.dumps(costs),)
            )

    periodic(app, refresh, 4)
    periodic(app, sync, 20)

    @app.get("/api/platform/tokens")
    def usage(user=Depends(admin)):
        with db.tx(False) as c:
            return [
                dict(r)
                for r in c.execute("""SELECT kind,count(*) records,sum(json_extract(body,'$.total')) tokens,
            sum(json_extract(body,'$.pages')) pages FROM metrics GROUP BY kind ORDER BY kind""")
            ]

    @app.get("/api/hub/evolution/costs")
    def summary(user=Depends(admin)):
        try:
            sync()
        except RuntimeError:
            pass
        with db.tx(False) as c:
            row = c.execute("SELECT body FROM snapshots").fetchone()
            return json.loads(row[0]) if row else dict(series=[], assets=[])
