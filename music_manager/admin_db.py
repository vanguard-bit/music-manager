"""
Administrative database operations (not part of the main music-manager CLI).

Mutations are dry-run by default; pass apply=True to write. Schema changes (DROP,
ALTER, TRUNCATE) are never performed. Deletes run in dependency order: tracks
first, then collections (artists rows).
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from music_manager.database import get_db_connection

# ── Errors ────────────────────────────────────────────────────────────────────


class AdminDbError(Exception):
    """Base class for admin DB errors."""


class SchemaGuardError(AdminDbError):
    """Database schema is not the expected music-manager layout."""


class DependencyError(AdminDbError):
    """A mutation was requested without satisfying dependencies."""


# ── Schema guard ──────────────────────────────────────────────────────────────

_EXPECTED_TABLES = frozenset({"artists", "tracks"})
_FORBIDDEN_SQL = re.compile(
    r"\b(DROP|ALTER|TRUNCATE|CREATE|ATTACH|DETACH|PRAGMA\s+writable_schema)\b",
    re.IGNORECASE,
)


def assert_sql_allowed(sql: str) -> None:
    if _FORBIDDEN_SQL.search(sql):
        raise SchemaGuardError(f"Forbidden SQL in admin operation: {sql.strip()[:80]!r}")


def validate_schema(conn: sqlite3.Connection) -> None:
    """Ensure only known tables exist and core FK from tracks → artists is present."""
    rows = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    names = {r["name"] for r in rows}
    extra = names - _EXPECTED_TABLES
    missing = _EXPECTED_TABLES - names
    if missing:
        raise SchemaGuardError(f"Missing required table(s): {sorted(missing)}")
    if extra:
        raise SchemaGuardError(
            f"Unexpected table(s) present: {sorted(extra)}. "
            "Admin tool refuses to mutate non-standard databases."
        )
    artists_sql = ""
    tracks_sql = ""
    for r in rows:
        if r["name"] == "artists":
            artists_sql = (r["sql"] or "").upper()
        elif r["name"] == "tracks":
            tracks_sql = (r["sql"] or "").upper()
    if "ARTIST_ID" not in tracks_sql or "REFERENCES" not in tracks_sql:
        raise SchemaGuardError("tracks.artist_id foreign key not found.")
    if "ARTISTS" not in tracks_sql:
        raise SchemaGuardError("tracks → artists reference not found.")


# ── Inspect ───────────────────────────────────────────────────────────────────


@dataclass
class CollectionRow:
    id: int
    name: str
    is_playlist: bool
    total: int
    completed: int
    pending: int
    failed: int


@dataclass
class InspectReport:
    db_path: str
    collections: list[CollectionRow]
    duplicate_names: dict[str, list[CollectionRow]]
    empty_collections: list[CollectionRow]

    def format_text(self) -> str:
        lines = [f"Database: {self.db_path}", ""]
        lines.append(f"Collections ({len(self.collections)}):")
        for c in self.collections:
            kind = "playlist" if c.is_playlist else "artist"
            lines.append(
                f"  [{c.id:>4}] {kind:8} {c.name!r}  "
                f"total={c.total} done={c.completed} pending={c.pending} failed={c.failed}"
            )
        if self.duplicate_names:
            lines.append("")
            lines.append("Duplicate names (must fix before normal bootstrap):")
            for name, group in sorted(self.duplicate_names.items()):
                for c in group:
                    kind = "playlist" if c.is_playlist else "artist"
                    lines.append(f"  {name!r} → id={c.id} ({kind}), tracks={c.total}")
        if self.empty_collections:
            lines.append("")
            lines.append("Empty collections (0 tracks, safe to prune):")
            for c in self.empty_collections:
                kind = "playlist" if c.is_playlist else "artist"
                lines.append(f"  id={c.id} {kind} {c.name!r}")
        return "\n".join(lines)


def inspect(conn: sqlite3.Connection | None = None, *, db_path: str | None = None) -> InspectReport:
    if conn is None:
        with get_db_connection() as c:
            validate_schema(c)
            return _inspect_conn(c, db_path)
    validate_schema(conn)
    return _inspect_conn(conn, db_path)


def _inspect_conn(conn: sqlite3.Connection, db_path: str | None) -> InspectReport:
    from music_manager.config import DB_PATH

    path = db_path or DB_PATH
    collections = _fetch_collections(conn)
    by_name: dict[str, list[CollectionRow]] = {}
    for c in collections:
        by_name.setdefault(c.name, []).append(c)
    duplicates = {n: g for n, g in by_name.items() if len(g) > 1}
    empty = [c for c in collections if c.total == 0]
    return InspectReport(
        db_path=path,
        collections=collections,
        duplicate_names=duplicates,
        empty_collections=empty,
    )


def _fetch_collections(conn: sqlite3.Connection) -> list[CollectionRow]:
    cursor = conn.execute(
        """
        SELECT a.id,
               a.name,
               a.is_playlist,
               COUNT(t.id) AS total,
               SUM(CASE WHEN t.status = 'completed' THEN 1 ELSE 0 END) AS completed,
               SUM(CASE WHEN t.status = 'pending'   THEN 1 ELSE 0 END) AS pending,
               SUM(CASE WHEN t.status = 'failed'    THEN 1 ELSE 0 END) AS failed
        FROM artists a
        LEFT JOIN tracks t ON t.artist_id = a.id
        GROUP BY a.id
        ORDER BY a.name COLLATE NOCASE, a.is_playlist
        """
    )
    return [
        CollectionRow(
            id=row["id"],
            name=row["name"],
            is_playlist=bool(row["is_playlist"]),
            total=int(row["total"] or 0),
            completed=int(row["completed"] or 0),
            pending=int(row["pending"] or 0),
            failed=int(row["failed"] or 0),
        )
        for row in cursor.fetchall()
    ]


def get_collection(
    conn: sqlite3.Connection, name: str, is_playlist: bool
) -> CollectionRow | None:
    for c in _fetch_collections(conn):
        if c.name == name and c.is_playlist == is_playlist:
            return c
    return None


def get_collection_by_id(conn: sqlite3.Connection, collection_id: int) -> CollectionRow | None:
    for c in _fetch_collections(conn):
        if c.id == collection_id:
            return c
    return None


# ── Plans & execution ───────────────────────────────────────────────────────────


@dataclass
class PlanStep:
    description: str
    sql: str
    params: tuple[Any, ...] = ()

    def __post_init__(self) -> None:
        assert_sql_allowed(self.sql)


@dataclass
class MutationPlan:
    steps: list[PlanStep] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def format_text(self) -> str:
        lines: list[str] = []
        if self.warnings:
            lines.append("Warnings:")
            for w in self.warnings:
                lines.append(f"  ! {w}")
            lines.append("")
        if not self.steps:
            lines.append("(no steps)")
        else:
            lines.append("Steps (dependency order):")
            for i, s in enumerate(self.steps, 1):
                lines.append(f"  {i}. {s.description}")
                lines.append(f"     SQL: {s.sql.strip()}  params={s.params!r}")
        return "\n".join(lines)


def plan_remove_collection(
    conn: sqlite3.Connection,
    collection_id: int,
    *,
    cascade_tracks: bool,
) -> MutationPlan:
    validate_schema(conn)
    coll = get_collection_by_id(conn, collection_id)
    if not coll:
        raise AdminDbError(f"Collection id={collection_id} not found.")
    plan = MutationPlan()
    kind = "playlist" if coll.is_playlist else "artist"
    if coll.total > 0 and not cascade_tracks:
        raise DependencyError(
            f"Collection {coll.name!r} ({kind}, id={coll.id}) has {coll.total} track(s). "
            "Remove tracks first (admin tracks remove) or pass cascade_tracks=True."
        )
    if coll.total > 0:
        plan.warnings.append(
            f"Will delete {coll.total} track row(s) then collection id={coll.id}."
        )
        sql_tracks = "DELETE FROM tracks WHERE artist_id = ?"
        assert_sql_allowed(sql_tracks)
        plan.steps.append(
            PlanStep(
                f"Delete {coll.total} track(s) for {kind} {coll.name!r} (id={coll.id})",
                sql_tracks,
                (coll.id,),
            )
        )
    sql_artist = "DELETE FROM artists WHERE id = ?"
    assert_sql_allowed(sql_artist)
    plan.steps.append(
        PlanStep(
            f"Delete {kind} collection {coll.name!r} (id={coll.id})",
            sql_artist,
            (coll.id,),
        )
    )
    return plan


def plan_remove_tracks(
    conn: sqlite3.Connection,
    track_ids: list[int],
) -> MutationPlan:
    validate_schema(conn)
    if not track_ids:
        raise AdminDbError("No track ids provided.")
    plan = MutationPlan()
    placeholders = ",".join("?" for _ in track_ids)
    sql_sel = f"SELECT id, query, file_path FROM tracks WHERE id IN ({placeholders})"
    assert_sql_allowed(sql_sel)
    rows = conn.execute(sql_sel, tuple(track_ids)).fetchall()
    found = {r["id"] for r in rows}
    missing = set(track_ids) - found
    if missing:
        raise AdminDbError(f"Track id(s) not found: {sorted(missing)}")
    paths = [r["file_path"] for r in rows if r["file_path"]]
    if paths:
        plan.warnings.append(
            "DB rows only — files on disk are not deleted. "
            f"{len(paths)} row(s) reference file_path."
        )
    sql_del = f"DELETE FROM tracks WHERE id IN ({placeholders})"
    assert_sql_allowed(sql_del)
    plan.steps.append(
        PlanStep(
            f"Delete {len(track_ids)} track row(s): ids={track_ids}",
            sql_del,
            tuple(track_ids),
        )
    )
    return plan


def plan_remove_tracks_by_filter(
    conn: sqlite3.Connection,
    collection_id: int,
    *,
    status: str | None = None,
) -> MutationPlan:
    validate_schema(conn)
    coll = get_collection_by_id(conn, collection_id)
    if not coll:
        raise AdminDbError(f"Collection id={collection_id} not found.")
    if status is not None and status not in ("pending", "completed", "failed"):
        raise AdminDbError(f"Invalid status: {status!r}")
    if status:
        sql_ids = "SELECT id FROM tracks WHERE artist_id = ? AND status = ?"
        params: tuple[Any, ...] = (collection_id, status)
    else:
        sql_ids = "SELECT id FROM tracks WHERE artist_id = ?"
        params = (collection_id,)
    assert_sql_allowed(sql_ids)
    ids = [r["id"] for r in conn.execute(sql_ids, params).fetchall()]
    if not ids:
        plan = MutationPlan()
        plan.warnings.append("No matching tracks — nothing to do.")
        return plan
    return plan_remove_tracks(conn, ids)


def plan_resolve_duplicate_name(
    conn: sqlite3.Connection,
    name: str,
    *,
    keep_id: int,
    cascade_tracks: bool,
) -> MutationPlan:
    validate_schema(conn)
    group = [c for c in _fetch_collections(conn) if c.name == name]
    if len(group) < 2:
        raise AdminDbError(f"No duplicate collections named {name!r}.")
    keep = next((c for c in group if c.id == keep_id), None)
    if not keep:
        raise AdminDbError(f"keep_id={keep_id} is not among duplicates for {name!r}.")
    plan = MutationPlan()
    for c in group:
        if c.id == keep_id:
            continue
        sub = plan_remove_collection(conn, c.id, cascade_tracks=cascade_tracks)
        plan.steps.extend(sub.steps)
        plan.warnings.extend(sub.warnings)
    plan.warnings.insert(0, f"Keeping id={keep_id} ({'playlist' if keep.is_playlist else 'artist'}).")
    return plan


def plan_prune_empty_collections(conn: sqlite3.Connection) -> MutationPlan:
    report = _inspect_conn(conn, None)
    plan = MutationPlan()
    for c in report.empty_collections:
        sub = plan_remove_collection(conn, c.id, cascade_tracks=False)
        plan.steps.extend(sub.steps)
    if not plan.steps:
        plan.warnings.append("No empty collections to prune.")
    return plan


def execute_plan(
    conn: sqlite3.Connection,
    plan: MutationPlan,
    *,
    apply: bool,
) -> dict[str, Any]:
    validate_schema(conn)
    if not plan.steps:
        return {"applied": False, "steps_run": 0, "message": "Nothing to do."}
    if not apply:
        return {"applied": False, "steps_run": 0, "message": "Dry run — pass apply=True to mutate."}
    with conn:
        for step in plan.steps:
            conn.execute(step.sql, step.params)
    return {"applied": True, "steps_run": len(plan.steps), "message": f"Applied {len(plan.steps)} step(s)."}


def remove_collection(
    name: str,
    is_playlist: bool,
    *,
    cascade_tracks: bool = False,
    apply: bool = False,
) -> tuple[MutationPlan, dict[str, Any]]:
    with get_db_connection() as conn:
        coll = get_collection(conn, name, is_playlist)
        if not coll:
            raise AdminDbError(f"Collection not found: {name!r} ({'playlist' if is_playlist else 'artist'}).")
        plan = plan_remove_collection(conn, coll.id, cascade_tracks=cascade_tracks)
        result = execute_plan(conn, plan, apply=apply)
        if apply:
            conn.commit()
        return plan, result


def remove_tracks(
    track_ids: list[int],
    *,
    apply: bool = False,
) -> tuple[MutationPlan, dict[str, Any]]:
    with get_db_connection() as conn:
        plan = plan_remove_tracks(conn, track_ids)
        result = execute_plan(conn, plan, apply=apply)
        if apply:
            conn.commit()
        return plan, result


def remove_tracks_filtered(
    name: str,
    is_playlist: bool,
    *,
    status: str | None = None,
    apply: bool = False,
) -> tuple[MutationPlan, dict[str, Any]]:
    with get_db_connection() as conn:
        coll = get_collection(conn, name, is_playlist)
        if not coll:
            raise AdminDbError(f"Collection not found: {name!r}.")
        plan = plan_remove_tracks_by_filter(conn, coll.id, status=status)
        result = execute_plan(conn, plan, apply=apply)
        if apply:
            conn.commit()
        return plan, result


def resolve_duplicate_name(
    name: str,
    *,
    keep_id: int | None = None,
    keep_playlist: bool | None = None,
    cascade_tracks: bool = False,
    apply: bool = False,
) -> tuple[MutationPlan, dict[str, Any]]:
    with get_db_connection() as conn:
        group = [c for c in _fetch_collections(conn) if c.name == name]
        if len(group) < 2:
            raise AdminDbError(f"No duplicate collections named {name!r}.")
        if keep_id is not None:
            kid = keep_id
        elif keep_playlist is not None:
            matches = [c for c in group if c.is_playlist == keep_playlist]
            if len(matches) != 1:
                raise AdminDbError(
                    f"Ambiguous keep target for {name!r}; use --keep-id instead."
                )
            kid = matches[0].id
        else:
            raise AdminDbError("Specify keep_id or keep_playlist.")
        plan = plan_resolve_duplicate_name(
            conn, name, keep_id=kid, cascade_tracks=cascade_tracks
        )
        result = execute_plan(conn, plan, apply=apply)
        if apply:
            conn.commit()
        return plan, result


def prune_empty(*, apply: bool = False) -> tuple[MutationPlan, dict[str, Any]]:
    with get_db_connection() as conn:
        plan = plan_prune_empty_collections(conn)
        result = execute_plan(conn, plan, apply=apply)
        if apply:
            conn.commit()
        return plan, result
