import json
import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterable, Iterator

from .cleaner import clean_job, listing_identity
from .models import CleanJob, RawJob


BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE_PATH = BACKEND_DIR / "data" / "jobswipe.db"
CLASSIFICATION_VERSION = "2026-12-12.1"
CLASSIFICATION_STATE_KEY = "classification_version"


def configured_database_path() -> Path:
    configured = os.getenv("DATABASE_PATH")
    if not configured:
        return DEFAULT_DATABASE_PATH
    path = Path(configured).expanduser()
    return path if path.is_absolute() else (BACKEND_DIR / path).resolve()


class JobRepository:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path is not None else configured_database_path()

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_hash TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    company TEXT NOT NULL,
                    city TEXT NOT NULL,
                    url TEXT NOT NULL,
                    description TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    source TEXT NOT NULL,
                    industries_json TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    salary_json TEXT,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS provider_state (
                    provider_name TEXT PRIMARY KEY,
                    state_json TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS refresh_leases (
                    provider_name TEXT PRIMARY KEY,
                    owner TEXT NOT NULL,
                    lease_until REAL NOT NULL
                )
                """
            )
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(jobs)")}
            for name in ("last_seen_at", "source_updated_at", "employment_type"):
                if name not in columns:
                    connection.execute(f"ALTER TABLE jobs ADD COLUMN {name} TEXT")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS listing_keys (
                    identity TEXT PRIMARY KEY, job_hash TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE INDEX IF NOT EXISTS listing_keys_hash ON listing_keys (job_hash)
            """)
            classification_refreshed = False
            if "last_seen_at" not in columns:
                self._migrate_listings(connection)
                classification_refreshed = True
            state = connection.execute(
                "SELECT state_json FROM provider_state WHERE provider_name = ?",
                (CLASSIFICATION_STATE_KEY,),
            ).fetchone()
            version = None
            if state:
                try:
                    version = json.loads(state["state_json"])
                except (TypeError, json.JSONDecodeError):
                    version = None
            if version != CLASSIFICATION_VERSION:
                if not classification_refreshed:
                    self._refresh_classification(connection)
                connection.execute(
                    """
                    INSERT INTO provider_state(provider_name, state_json) VALUES (?, ?)
                    ON CONFLICT(provider_name) DO UPDATE SET state_json = excluded.state_json
                    """,
                    (CLASSIFICATION_STATE_KEY, json.dumps(CLASSIFICATION_VERSION)),
                )

    @staticmethod
    def _listing_key(job: CleanJob) -> list[str]:
        keys = [f"hash:{job.hash}", f"url:{job.url.partition('#')[0]}"]
        if job.provider_id:
            keys.append(f"provider:{job.provider_id}")
        if job.company.casefold() not in {"nie podano", "nieznana firma"}:
            keys.append(f"title:{listing_identity(job.title, job.company, job.city)}")
        return keys

    @staticmethod
    def _resolve_listing(connection: sqlite3.Connection, job: CleanJob) -> str:
        keys = JobRepository._listing_key(job)
        rows = connection.execute(
            """
            SELECT DISTINCT k.job_hash FROM listing_keys k
            LEFT JOIN jobs j ON j.job_hash = k.job_hash
            WHERE k.identity IN (SELECT value FROM json_each(?))
            ORDER BY j.last_seen_at DESC, k.job_hash
            """,
            (json.dumps(keys),),
        ).fetchall()
        canonical = rows[0]["job_hash"] if rows else job.hash
        for row in rows[1:]:
            duplicate = row["job_hash"]
            connection.execute(
                "UPDATE listing_keys SET job_hash = ? WHERE job_hash = ?", (canonical, duplicate)
            )
            connection.execute("DELETE FROM jobs WHERE job_hash = ?", (duplicate,))
        connection.executemany(
            "INSERT OR IGNORE INTO listing_keys(identity, job_hash) VALUES (?, ?)",
            [(key, canonical) for key in keys],
        )
        return canonical

    @staticmethod
    def _migrate_listings(connection: sqlite3.Connection) -> None:
        connection.execute("UPDATE jobs SET last_seen_at = updated_at")
        rows = connection.execute("SELECT * FROM jobs ORDER BY updated_at DESC, job_hash").fetchall()
        for row in rows:
            job = JobRepository._to_job(row)
            canonical = JobRepository._resolve_listing(connection, job)
            if canonical != job.hash:
                connection.execute("DELETE FROM jobs WHERE job_hash = ?", (job.hash,))
        JobRepository._refresh_classification(connection)

    @staticmethod
    def _refresh_classification(connection: sqlite3.Connection) -> None:
        rows = connection.execute("SELECT * FROM jobs").fetchall()
        for row in rows:
            job = JobRepository._to_job(row)
            cleaned = clean_job(RawJob(
                title=job.title, company=job.company, city=job.city, url=job.url,
                description=job.description, source=job.source,
            ))
            salary = job.salary or cleaned.salary
            tags = [tag for tag in cleaned.tags if tag != "brak_widelek" or salary is None]
            connection.execute(
                """UPDATE jobs SET city = ?, description = ?, summary = ?, salary_json = ?,
                   tags_json = ?, industries_json = ? WHERE job_hash = ?""",
                (cleaned.city, cleaned.description, cleaned.summary,
                 salary.model_dump_json() if salary else None, json.dumps(tags),
                 json.dumps(cleaned.industries), job.hash),
            )

    def upsert_many(self, jobs: Iterable[CleanJob]) -> tuple[int, int]:
        records = list(jobs)
        if not records:
            return 0, 0

        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            return self._upsert_many(connection, records)

    @staticmethod
    def _upsert_many(
        connection: sqlite3.Connection, records: list[CleanJob], reported: set[str] | None = None
    ) -> tuple[int, int]:
        inserted: set[str] = set()
        updated: set[str] = set()
        for job in records:
            canonical = JobRepository._resolve_listing(connection, job)
            exists = connection.execute(
                "SELECT 1 FROM jobs WHERE job_hash = ?", (canonical,)
            ).fetchone()
            if reported is None or canonical not in reported:
                if not exists:
                    inserted.add(canonical)
                elif canonical not in inserted:
                    updated.add(canonical)
            connection.execute(
                """
            INSERT INTO jobs (
                job_hash, title, company, city, url, description, summary, source,
                industries_json, tags_json, salary_json, last_seen_at, source_updated_at, employment_type
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, ?, ?)
            ON CONFLICT(job_hash) DO UPDATE SET
                title = excluded.title,
                company = excluded.company,
                city = excluded.city,
                url = excluded.url,
                description = excluded.description,
                summary = excluded.summary,
                source = excluded.source,
                industries_json = excluded.industries_json,
                salary_json = coalesce(excluded.salary_json, jobs.salary_json),
                tags_json = CASE WHEN excluded.salary_json IS NULL AND jobs.salary_json IS NOT NULL
                    THEN (SELECT json_group_array(value) FROM json_each(excluded.tags_json)
                          WHERE value != 'brak_widelek')
                    ELSE excluded.tags_json END,
                last_seen_at = CURRENT_TIMESTAMP,
                source_updated_at = coalesce(max(jobs.source_updated_at, excluded.source_updated_at),
                    excluded.source_updated_at, jobs.source_updated_at),
                employment_type = coalesce(excluded.employment_type, jobs.employment_type),
                updated_at = CURRENT_TIMESTAMP
                """,
                (
                    canonical,
                    job.title,
                    job.company,
                    job.city,
                    job.url,
                    job.description,
                    job.summary,
                    job.source,
                    json.dumps(job.industries, ensure_ascii=False),
                    json.dumps(job.tags, ensure_ascii=False),
                    json.dumps(job.salary.model_dump(mode="json"), ensure_ascii=False)
                    if job.salary
                    else None,
                    job.source_updated_at.isoformat() if job.source_updated_at else None,
                    job.employment_type,
                ),
            )
        if reported is not None:
            reported.update(inserted | updated)
        return len(inserted), len(updated)

    def load_provider_state(self, provider_name: str) -> dict[str, object] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT state_json FROM provider_state WHERE provider_name = ?", (provider_name,)
            ).fetchone()
        return json.loads(row["state_json"]) if row else None

    def save_provider_state(self, provider_name: str, state: dict[str, object]) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO provider_state (provider_name, state_json) VALUES (?, ?)
                ON CONFLICT(provider_name) DO UPDATE SET state_json = excluded.state_json
                """,
                (provider_name, json.dumps(state, ensure_ascii=False)),
            )

    def commit_provider_page(
        self, provider_name: str, state: dict[str, object], jobs: Iterable[CleanJob],
        reported: set[str],
    ) -> tuple[int, int]:
        records = list(jobs)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            counts = self._upsert_many(connection, records, reported) if records else (0, 0)
            connection.execute(
                """
                INSERT INTO provider_state (provider_name, state_json) VALUES (?, ?)
                ON CONFLICT(provider_name) DO UPDATE SET state_json = excluded.state_json
                """,
                (provider_name, json.dumps(state, ensure_ascii=False)),
            )
        return counts

    def acquire_refresh_lease(
        self, provider_name: str, owner: str, lease_seconds: int = 120
    ) -> bool:
        now = time.time()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT owner, lease_until FROM refresh_leases WHERE provider_name = ?",
                (provider_name,),
            ).fetchone()
            if row and row["owner"] != owner and row["lease_until"] > now:
                return False
            connection.execute(
                """
                INSERT INTO refresh_leases (provider_name, owner, lease_until)
                VALUES (?, ?, ?)
                ON CONFLICT(provider_name) DO UPDATE SET owner = excluded.owner,
                    lease_until = excluded.lease_until
                """,
                (provider_name, owner, now + lease_seconds),
            )
        return True

    def renew_refresh_lease(
        self, provider_name: str, owner: str, lease_seconds: int = 120
    ) -> bool:
        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE refresh_leases SET lease_until = ? WHERE provider_name = ? AND owner = ?",
                (time.time() + lease_seconds, provider_name, owner),
            )
        return cursor.rowcount == 1

    def release_refresh_lease(self, provider_name: str, owner: str) -> None:
        with self._connection() as connection:
            connection.execute(
                "DELETE FROM refresh_leases WHERE provider_name = ? AND owner = ?",
                (provider_name, owner),
            )

    def list_jobs(
        self,
        *,
        city: str | None = None,
        blocked_tags: list[str] | None = None,
        blocked_industries: list[str] | None = None,
        exclude_hashes: list[str] | None = None,
        require_salary: bool = False,
        limit: int = 50,
    ) -> list[CleanJob]:
        conditions: list[str] = []
        values: list[str | int] = []
        for column, blocked in (
            ("tags_json", blocked_tags or []),
            ("industries_json", blocked_industries or []),
        ):
            if blocked:
                placeholders = ",".join("?" for _ in blocked)
                conditions.append(
                    f"NOT EXISTS (SELECT 1 FROM json_each(jobs.{column}) "
                    f"WHERE json_each.value IN ({placeholders}))"
                )
                values.extend(blocked)
        if exclude_hashes:
            conditions.append("""job_hash NOT IN (
                SELECT coalesce(k.job_hash, e.value) FROM json_each(?) e
                LEFT JOIN listing_keys k ON k.identity = 'hash:' || e.value
            )""")
            values.append(json.dumps(exclude_hashes))
        if require_salary:
            conditions.append("salary_json IS NOT NULL")

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"""SELECT * FROM jobs {where_clause}
                    ORDER BY coalesce(datetime(source_updated_at), last_seen_at) DESC,
                             last_seen_at DESC, job_hash"""
        if not city:
            query += " LIMIT ?"
            values.append(limit)
        with self._connection() as connection:
            rows = connection.execute(query, values).fetchall()

        jobs = [self._to_job(row) for row in rows]
        if city:
            from .cleaner import normalize_text

            needle = normalize_text(city)
            jobs = [job for job in jobs if needle in normalize_text(job.city)]
        return jobs[:limit]

    def delete_by_source(self, source: str) -> None:
        with self._connection() as connection:
            connection.execute("DELETE FROM jobs WHERE source = ?", (source,))

    def prune_inactive(self, unseen_days: int) -> None:
        with self._connection() as connection:
            connection.execute(
                """DELETE FROM jobs WHERE datetime(last_seen_at) < datetime('now', ?)
                   OR datetime(source_updated_at) < datetime('now', '-45 days')""",
                (f"-{unseen_days} days",),
            )

    def count(self) -> int:
        with self._connection() as connection:
            row = connection.execute("SELECT COUNT(*) AS total FROM jobs").fetchone()
        return int(row["total"])

    @staticmethod
    def _to_job(row: sqlite3.Row) -> CleanJob:
        return CleanJob(
            hash=row["job_hash"],
            title=row["title"],
            company=row["company"],
            city=row["city"],
            url=row["url"],
            description=row["description"],
            summary=row["summary"],
            source=row["source"],
            industries=json.loads(row["industries_json"]),
            tags=json.loads(row["tags_json"]),
            salary=json.loads(row["salary_json"]) if row["salary_json"] else None,
            source_updated_at=datetime.fromisoformat(row["source_updated_at"]) if row["source_updated_at"] else None,
            employment_type=row["employment_type"],
        )
