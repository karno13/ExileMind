"""SQLite WAL persistence layer for Stage E03 (local/research.sqlite3).

Implements docs/ARCHITECTURE.md durability contract:
  - Tables: runs, jobs, results, evidence
  - Single-coordinator explicit transactions (isolation_level=None, BEGIN IMMEDIATE)
  - Short transaction to claim lease, computation outside DB transaction, single transaction to store result
  - Expired lease recovery on restart/resume
  - Max 2 retries for transient errors (timeout/error -> up to 3 total attempts); 0 retries for validation/unsupported
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


def _utc_iso(epoch_seconds: float) -> str:
    return datetime.fromtimestamp(epoch_seconds, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def canonical_job_key(
    pob_commit: str,
    data_version: str,
    base_xml_hash: str,
    scenario: str,
    changes: list[dict[str, Any]],
) -> str:
    """Compute unique canonical SHA-256 key preventing duplicate evaluations across runs/resumes."""
    normalized = {
        "pob_commit": pob_commit,
        "data_version": data_version,
        "base_xml_hash": base_xml_hash,
        "scenario": scenario,
        "changes": changes,
    }
    encoded = json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class LeasedJob:
    job_id: int
    run_id: str
    canonical_key: str
    candidate_label: str
    is_baseline: bool
    payload: dict[str, Any]
    attempts: int
    max_transient_retries: int


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    profile_json TEXT NOT NULL,
    pob_version TEXT NOT NULL,
    pob_commit TEXT NOT NULL,
    data_version TEXT NOT NULL,
    gems_sha256 TEXT NOT NULL,
    base_xml_path TEXT NOT NULL,
    base_xml_hash TEXT NOT NULL,
    scenario TEXT NOT NULL,
    seed INTEGER NOT NULL,
    budget_seconds REAL NOT NULL,
    elapsed_seconds REAL NOT NULL DEFAULT 0.0,
    generator_state_json TEXT NOT NULL,
    pid INTEGER,
    worker_mode TEXT NOT NULL,
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL,
    finished_utc TEXT
);

CREATE TABLE IF NOT EXISTS jobs (
    job_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    canonical_key TEXT NOT NULL UNIQUE,
    candidate_label TEXT NOT NULL,
    is_baseline INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    max_transient_retries INTEGER NOT NULL DEFAULT 2,
    lease_owner TEXT,
    lease_expires_epoch REAL,
    lease_expires_utc TEXT,
    last_error TEXT,
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_status_order ON jobs(status, job_id);
CREATE INDEX IF NOT EXISTS idx_jobs_run_id ON jobs(run_id);

CREATE TABLE IF NOT EXISTS results (
    result_id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL UNIQUE REFERENCES jobs(job_id),
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    eval_status TEXT NOT NULL,
    rejection_reason TEXT,
    combined_dps REAL,
    total_dps REAL,
    average_hit REAL,
    speed REAL,
    mana_cost REAL,
    mana_per_sec REAL,
    mana_regen REAL,
    total_ehp REAL,
    phys_max_hit REAL,
    metrics_json TEXT NOT NULL,
    warnings_json TEXT NOT NULL,
    export_xml_hash TEXT,
    exported_xml TEXT,
    wall_ms REAL NOT NULL,
    error_log TEXT,
    created_utc TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_results_run_dps ON results(run_id, eval_status, combined_dps DESC);

CREATE TABLE IF NOT EXISTS evidence (
    evidence_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT REFERENCES runs(run_id),
    kind TEXT NOT NULL,
    source TEXT NOT NULL,
    verification_status TEXT NOT NULL,
    details_json TEXT NOT NULL,
    created_utc TEXT NOT NULL
);
"""


class ResearchDatabase:
    """Explicit-transaction SQLite WAL store for overnight research runs."""

    def __init__(
        self,
        db_path: Path,
        utc_epoch_fn: Callable[[], float] | None = None,
    ) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._utc_epoch = utc_epoch_fn or (lambda: datetime.now(timezone.utc).timestamp())
        self.conn = sqlite3.connect(str(self.db_path), timeout=10.0, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA busy_timeout=10000")
        self.conn.executescript(SCHEMA_SQL)

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()

    def __enter__(self) -> "ResearchDatabase":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _begin_immediate(self) -> None:
        self.conn.execute("BEGIN IMMEDIATE")

    def create_run(
        self,
        run_id: str,
        profile: dict[str, Any],
        pob_version: str,
        pob_commit: str,
        data_version: str,
        gems_sha256: str,
        base_xml_path: str,
        base_xml_hash: str,
        scenario: str,
        seed: int,
        budget_seconds: float,
        generator_state: dict[str, Any],
        pid: int,
        worker_mode: str,
    ) -> None:
        now_ep = self._utc_epoch()
        now_iso = _utc_iso(now_ep)
        self._begin_immediate()
        try:
            self.conn.execute(
                """
                INSERT INTO runs(
                    run_id, status, profile_json, pob_version, pob_commit, data_version,
                    gems_sha256, base_xml_path, base_xml_hash, scenario, seed,
                    budget_seconds, elapsed_seconds, generator_state_json, pid, worker_mode,
                    created_utc, updated_utc, finished_utc
                ) VALUES (?, 'running', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0.0, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    run_id,
                    json.dumps(profile, sort_keys=True),
                    pob_version,
                    pob_commit,
                    data_version,
                    gems_sha256,
                    base_xml_path,
                    base_xml_hash,
                    scenario,
                    seed,
                    float(budget_seconds),
                    json.dumps(generator_state, sort_keys=True),
                    pid,
                    worker_mode,
                    now_iso,
                    now_iso,
                ),
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def update_run_progress(
        self,
        run_id: str,
        elapsed_seconds: float,
        status: str | None = None,
        generator_state: dict[str, Any] | None = None,
        pid: int | None = None,
        finished: bool = False,
    ) -> None:
        now_iso = _utc_iso(self._utc_epoch())
        self._begin_immediate()
        try:
            sets = ["elapsed_seconds = ?", "updated_utc = ?"]
            params: list[Any] = [round(float(elapsed_seconds), 6), now_iso]
            if status is not None:
                sets.append("status = ?")
                params.append(status)
            if generator_state is not None:
                sets.append("generator_state_json = ?")
                params.append(json.dumps(generator_state, sort_keys=True))
            if pid is not None:
                sets.append("pid = ?")
                params.append(pid)
            if finished:
                sets.append("finished_utc = ?")
                params.append(now_iso)
            params.append(run_id)
            self.conn.execute(f"UPDATE runs SET {', '.join(sets)} WHERE run_id = ?", params)
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def enqueue_jobs(
        self,
        run_id: str,
        job_specs: list[dict[str, Any]],
        max_transient_retries: int = 2,
    ) -> tuple[int, int]:
        """Insert non-duplicate jobs by canonical_key. Returns (inserted_count, skipped_duplicates)."""
        now_iso = _utc_iso(self._utc_epoch())
        inserted = 0
        skipped = 0
        self._begin_immediate()
        try:
            for spec in job_specs:
                cur = self.conn.execute(
                    """
                    INSERT OR IGNORE INTO jobs(
                        run_id, canonical_key, candidate_label, is_baseline, payload_json,
                        status, attempts, max_transient_retries, created_utc, updated_utc
                    ) VALUES (?, ?, ?, ?, ?, 'queued', 0, ?, ?, ?)
                    """,
                    (
                        run_id,
                        spec["canonical_key"],
                        spec["candidate_label"],
                        1 if spec.get("is_baseline") else 0,
                        json.dumps(spec["payload"], sort_keys=True),
                        max_transient_retries,
                        now_iso,
                        now_iso,
                    ),
                )
                if cur.rowcount == 1:
                    inserted += 1
                else:
                    skipped += 1
            self.conn.execute("COMMIT")
            return inserted, skipped
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def recover_expired_leases(self, force_all_for_run: str | None = None) -> dict[str, int]:
        """Recover expired 'leased' jobs after crash or timeout. Respects max_transient_retries."""
        now_ep = self._utc_epoch()
        now_iso = _utc_iso(now_ep)
        requeued = 0
        exhausted_failed = 0
        self._begin_immediate()
        try:
            if force_all_for_run is not None:
                rows = self.conn.execute(
                    "SELECT job_id, attempts, max_transient_retries FROM jobs WHERE status = 'leased' AND (run_id = ? OR lease_expires_epoch <= ?)",
                    (force_all_for_run, now_ep),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT job_id, attempts, max_transient_retries FROM jobs WHERE status = 'leased' AND lease_expires_epoch <= ?",
                    (now_ep,),
                ).fetchall()

            for row in rows:
                max_total_attempts = 1 + int(row["max_transient_retries"])
                if int(row["attempts"]) < max_total_attempts:
                    self.conn.execute(
                        """
                        UPDATE jobs
                        SET status = 'queued', lease_owner = NULL, lease_expires_epoch = NULL,
                            lease_expires_utc = NULL, last_error = 'Recovered expired lease', updated_utc = ?
                        WHERE job_id = ?
                        """,
                        (now_iso, row["job_id"]),
                    )
                    requeued += 1
                else:
                    self.conn.execute(
                        """
                        UPDATE jobs
                        SET status = 'failed', lease_owner = NULL, lease_expires_epoch = NULL,
                            lease_expires_utc = NULL, last_error = 'Lease expired and max transient retries exceeded',
                            updated_utc = ?
                        WHERE job_id = ?
                        """,
                        (now_iso, row["job_id"]),
                    )
                    exhausted_failed += 1
            self.conn.execute("COMMIT")
            return {"requeued": requeued, "failed": exhausted_failed}
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def claim_next_job(
        self,
        lease_owner: str,
        lease_seconds: float = 60.0,
        run_id: str | None = None,
    ) -> LeasedJob | None:
        """Claim one queued job in a short transaction (prioritizing baseline first, then job_id)."""
        now_ep = self._utc_epoch()
        now_iso = _utc_iso(now_ep)
        exp_ep = now_ep + float(lease_seconds)
        exp_iso = _utc_iso(exp_ep)

        self._begin_immediate()
        try:
            if run_id is not None:
                row = self.conn.execute(
                    """
                    SELECT * FROM jobs
                    WHERE status = 'queued' AND run_id = ?
                    ORDER BY is_baseline DESC, job_id ASC
                    LIMIT 1
                    """,
                    (run_id,),
                ).fetchone()
            else:
                row = self.conn.execute(
                    """
                    SELECT * FROM jobs
                    WHERE status = 'queued'
                    ORDER BY is_baseline DESC, job_id ASC
                    LIMIT 1
                    """
                ).fetchone()

            if row is None:
                self.conn.execute("COMMIT")
                return None

            new_attempts = int(row["attempts"]) + 1
            self.conn.execute(
                """
                UPDATE jobs
                SET status = 'leased', attempts = ?, lease_owner = ?,
                    lease_expires_epoch = ?, lease_expires_utc = ?, updated_utc = ?
                WHERE job_id = ?
                """,
                (new_attempts, lease_owner, exp_ep, exp_iso, now_iso, row["job_id"]),
            )
            self.conn.execute("COMMIT")
            return LeasedJob(
                job_id=int(row["job_id"]),
                run_id=str(row["run_id"]),
                canonical_key=str(row["canonical_key"]),
                candidate_label=str(row["candidate_label"]),
                is_baseline=bool(row["is_baseline"]),
                payload=json.loads(row["payload_json"]),
                attempts=new_attempts,
                max_transient_retries=int(row["max_transient_retries"]),
            )
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def complete_job(
        self,
        leased: LeasedJob,
        eval_status: str,
        rejection_reason: str | None,
        metrics: dict[str, dict[str, Any]],
        warnings: list[str],
        export_xml_hash: str | None,
        exported_xml: str | None,
        wall_ms: float,
        error_log: str,
        run_elapsed_seconds: float,
    ) -> str:
        """Persist job outcome and updated run elapsed time in a single atomic transaction.

        Returns final job status ('done', 'invalid', 'unsupported', 'queued' [on retry], or 'failed').
        """
        now_iso = _utc_iso(self._utc_epoch())

        def _m(key: str) -> float | None:
            entry = metrics.get(key)
            if not entry:
                return None
            v = entry.get("value")
            return float(v) if isinstance(v, (int, float)) else None

        is_transient = eval_status in ("timeout", "error")
        max_total_attempts = 1 + leased.max_transient_retries

        self._begin_immediate()
        try:
            if is_transient and leased.attempts < max_total_attempts:
                final_job_status = "queued"
                self.conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'queued', lease_owner = NULL, lease_expires_epoch = NULL,
                        lease_expires_utc = NULL, last_error = ?, updated_utc = ?
                    WHERE job_id = ?
                    """,
                    (f"{eval_status}: {error_log}", now_iso, leased.job_id),
                )
            else:
                if eval_status == "ok":
                    final_job_status = "done"
                elif eval_status in ("invalid", "unsupported"):
                    # Never retry validation or unsupported errors (docs/ARCHITECTURE.md)
                    final_job_status = eval_status
                else:
                    final_job_status = "failed"

                self.conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?, lease_owner = NULL, lease_expires_epoch = NULL,
                        lease_expires_utc = NULL, last_error = ?, updated_utc = ?
                    WHERE job_id = ?
                    """,
                    (final_job_status, error_log or None, now_iso, leased.job_id),
                )

                self.conn.execute(
                    """
                    INSERT OR REPLACE INTO results(
                        job_id, run_id, eval_status, rejection_reason,
                        combined_dps, total_dps, average_hit, speed,
                        mana_cost, mana_per_sec, mana_regen, total_ehp, phys_max_hit,
                        metrics_json, warnings_json, export_xml_hash, exported_xml,
                        wall_ms, error_log, created_utc
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        leased.job_id,
                        leased.run_id,
                        eval_status,
                        rejection_reason,
                        _m("CombinedDPS"),
                        _m("TotalDPS"),
                        _m("AverageHit"),
                        _m("Speed"),
                        _m("ManaCost"),
                        _m("ManaPerSecondCost"),
                        _m("ManaRegenRecovery"),
                        _m("TotalEHP"),
                        _m("PhysicalMaximumHitTaken"),
                        json.dumps(metrics, sort_keys=True),
                        json.dumps(warnings),
                        export_xml_hash,
                        exported_xml if eval_status == "ok" else None,
                        float(wall_ms),
                        error_log,
                        now_iso,
                    ),
                )

            self.conn.execute(
                "UPDATE runs SET elapsed_seconds = ?, updated_utc = ? WHERE run_id = ?",
                (round(float(run_elapsed_seconds), 6), now_iso, leased.run_id),
            )
            self.conn.execute("COMMIT")
            return final_job_status
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def record_evidence(
        self,
        run_id: str | None,
        kind: str,
        source: str,
        verification_status: str,
        details: dict[str, Any],
    ) -> None:
        now_iso = _utc_iso(self._utc_epoch())
        self._begin_immediate()
        try:
            self.conn.execute(
                """
                INSERT INTO evidence(run_id, kind, source, verification_status, details_json, created_utc)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (run_id, kind, source, verification_status, json.dumps(details, sort_keys=True), now_iso),
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def get_latest_run(self, run_id: str | None = None) -> dict[str, Any] | None:
        if run_id is not None:
            row = self.conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        else:
            row = self.conn.execute("SELECT * FROM runs ORDER BY created_utc DESC, rowid DESC LIMIT 1").fetchone()
        return dict(row) if row else None

    def get_job_counts(self, run_id: str | None = None) -> dict[str, int]:
        if run_id is not None:
            rows = self.conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM jobs WHERE run_id = ? GROUP BY status",
                (run_id,),
            ).fetchall()
        else:
            rows = self.conn.execute("SELECT status, COUNT(*) AS cnt FROM jobs GROUP BY status").fetchall()
        counts = {st: 0 for st in ("queued", "leased", "done", "invalid", "unsupported", "failed")}
        for r in rows:
            counts[str(r["status"])] = int(r["cnt"])
        counts["total"] = sum(counts.values())
        return counts

    def get_results_for_run(self, run_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT j.job_id, j.candidate_label, j.is_baseline, j.status AS job_status, j.attempts,
                   r.eval_status, r.rejection_reason, r.combined_dps, r.total_dps, r.average_hit,
                   r.speed, r.mana_cost, r.mana_per_sec, r.mana_regen, r.total_ehp, r.phys_max_hit,
                   r.export_xml_hash, r.exported_xml, r.wall_ms, r.error_log, r.warnings_json, r.created_utc
            FROM jobs j
            LEFT JOIN results r ON r.job_id = j.job_id
            WHERE j.run_id = ?
            ORDER BY j.is_baseline DESC, COALESCE(r.combined_dps, -1.0) DESC, j.job_id ASC
            """,
            (run_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_evidence_for_run(self, run_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM evidence WHERE run_id = ? ORDER BY evidence_id ASC",
            (run_id,),
        ).fetchall()
        return [dict(r) for r in rows]
