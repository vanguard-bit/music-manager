# Administrative database tool

Normal `music-manager` commands (`remove`, `delete`, `bootstrap`) are for day-to-day library work. **Schema cleanup and conflict resolution** use a separate script so destructive DB operations stay off the main CLI path.

Also linked from: [workflow §16](workflow.md#16-administrative-database-cleanup) · [cli-reference](cli-reference.md#administrative-db-cleanup)

```bash
# From repo root (uses MUSIC_DIR / DB_PATH like the main CLI)
python scripts/db_admin.py inspect
python scripts/db_admin.py collections remove chill --artist --apply
```

**Default is dry-run.** Every mutating command prints a step plan first; add `--apply` to execute (at the **end** of the command, or right after `db_admin.py`):

```bash
python scripts/db_admin.py prune-empty --apply
python scripts/db_admin.py --apply prune-empty
```

---

## Guardrails

| Rule | Behaviour |
|------|-----------|
| No schema changes | `DROP`, `ALTER`, `TRUNCATE`, `CREATE` are blocked |
| Known schema only | Refuses to run if tables other than `artists` and `tracks` exist |
| FK required | Validates `tracks.artist_id → artists.id` before any mutation |
| Dependency order | Always **delete track rows first**, then collection (`artists`) rows |
| Non-empty collection | `collection remove` fails unless `--cascade-tracks` (or you delete tracks first) |
| Files on disk | Never touched — DB rows only (same as `music-manager remove`) |

SQLite `ON DELETE CASCADE` would delete tracks when an artist row is removed; this tool still deletes tracks explicitly so the plan shows what will happen.

---

## Commands

### `inspect`

Overview: all collections, duplicate names, empty collections (0 tracks).

```bash
python scripts/db_admin.py inspect
```

### `collections list`

Tab-separated list: `id`, type, name, track count.

### `collections remove <name> --artist|--playlist`

Remove one collection row. If it still has tracks, either:

- `python scripts/db_admin.py tracks remove --name … --playlist --status pending` first, or  
- add `--cascade-tracks` to delete all its tracks, then the collection.

```bash
# Preview
python scripts/db_admin.py collections remove chill --artist

# Execute (e.g. empty stub artist conflicting with playlist name)
python scripts/db_admin.py collections remove chill --artist --apply
```

### `tracks remove`

Delete track rows only.

```bash
# By id
python scripts/db_admin.py tracks remove --ids 12,15,99 --apply

# All failed tracks in a playlist
python scripts/db_admin.py tracks remove --name "Chill Hits" --playlist --status failed --apply
```

### `duplicates list` / `duplicates resolve`

Finds multiple `artists` rows with the same `name` (possible after a bad migration or manual SQL).

```bash
python scripts/db_admin.py duplicates list

# Keep playlist id, remove artist duplicate (and its tracks if --cascade-tracks)
python scripts/db_admin.py duplicates resolve chill --keep-playlist --cascade-tracks --apply

# Or keep a specific row by id
python scripts/db_admin.py duplicates resolve chill --keep-id 9 --cascade-tracks --apply
```

### `prune-empty`

Removes every collection with zero tracks (preview without `--apply` first).

```bash
python scripts/db_admin.py prune-empty --apply
```

---

## vs main CLI

| Task | Tool |
|------|------|
| Remove tracks from DB, keep files | `music-manager remove …` |
| Remove tracks + delete files | `music-manager delete …` |
| Sync tracklist, download | `music-manager sync …` |
| Drop empty artist stub / fix duplicate names | `scripts/db_admin.py` |
| Drop entire database schema | **Not supported** (backup file manually) |

---

## Environment

Uses the same `DB_PATH` and `MUSIC_DIR` as the main app:

```bash
export DB_PATH=/mnt/hdd/music/music_manager.db
export MUSIC_DIR=/mnt/hdd/music
python scripts/db_admin.py inspect
```
