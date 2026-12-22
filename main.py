"""Offline smoke test. Synthetic scheduling data only."""
import argparse
import sqlite3
import time
from pathlib import Path

DB = Path(__file__).parent / "local" / "demo-v1.sqlite3"


def run(path, limit=100, status=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    try:
        db.execute("CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, score INTEGER)")
        if not status:
            with db:
                db.executemany("INSERT OR IGNORE INTO jobs(id) VALUES (?)",
                               [(i,) for i in range(1, 101)])
            for _ in range(limit):
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    row = db.execute("SELECT id FROM jobs WHERE score IS NULL ORDER BY id LIMIT 1").fetchone()
                    if not row:
                        break
                    i = row[0]
                    db.execute("UPDATE jobs SET score=? WHERE id=?", ((i*37) % 101, i))
                time.sleep(0.02)
        return db.execute("SELECT count(score), count(*), max(score) FROM jobs").fetchone()
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["demo", "status"])
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit musi być dodatni")
    try:
        done, total, best = run(DB, args.limit, args.action == "status")
        print(f"DEMO | zapisano {done}/{total} | maksimum syntetyczne {best} | bez PoB")
    except KeyboardInterrupt:
        print("Przerwano. Uruchom demo ponownie, by wznowić.")
