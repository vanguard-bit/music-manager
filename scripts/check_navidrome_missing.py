#!/usr/bin/env python3
"""Classify navidrome_missing_files.csv entries against disk and DB."""
import os
import sqlite3
from pathlib import Path

MUSIC_DIR = os.getenv("MUSIC_DIR", "/mnt/hdd/music")
DB_PATH = os.getenv("DB_PATH", os.path.join(MUSIC_DIR, "music_manager.db"))
CSV_PATH = Path(__file__).resolve().parent.parent / "navidrome_missing_files.csv"
OUT_DIR = Path(__file__).resolve().parent.parent / "outputs"

JUNK_MARKERS = (
    "karaoke",
    "originally performed",
    "spotdl",
    "continuous mix",
    "instrumental version",
    "acoustic cover",
    "salsa mix",
)

PARTIAL_STEMS = {
    "gesaffelstein remix",
    "orchestral version",
    "penguin prison remix",
    "remastered 2011",
    "clams casino remix",
    "anyma remix",
    "bloodpop® remix",
    "snakehips remix",
    "active child remix",
    "gravagerz remix",
    "cedric gervais remix",
    "monsieur adi remix",
    "white lies c-mix",
    "channel tres remix",
    "anna remix",
    "lindstrom remix",
    "from the kacey musgraves christmas show",
    "club clique nothing is real remix",
    "pdp _ 13 remix",
}


def stem(path):
    return Path(path).stem.lower()


def load_csv():
    paths = []
    with open(CSV_PATH) as f:
        for line in f:
            line = line.strip().strip('"')
            if line:
                paths.append(line.replace("\\", "/"))
    return paths


def fuzzy_find(rel_path):
    full = Path(MUSIC_DIR) / rel_path
    parent = full.parent
    target_stem = full.stem.lower()
    if not parent.exists():
        return None, "parent_missing"
    for p in parent.iterdir():
        if p.suffix.lower() not in (".m4a", ".mp3", ".flac"):
            continue
        s = p.stem.lower()
        if s == target_stem:
            return str(p.relative_to(MUSIC_DIR)), "exact_stem"
        if len(target_stem) > 10 and (target_stem in s or s in target_stem):
            return str(p.relative_to(MUSIC_DIR)), "fuzzy_stem"
    return None, None


def is_junk(rel):
    low = rel.lower()
    if any(m in low for m in JUNK_MARKERS):
        return "junk_or_karaoke"
    if "/6jgengb7dyut2c57k6z38pnhl.m4a" in low:
        return "spotify_uri_filename"
    if rel.startswith("artist/Lana Del Ray/"):
        return "typo_folder"
    base = Path(rel).stem.lower()
    if rel.startswith("artist/Lana Del Rey/") and base in PARTIAL_STEMS:
        return "partial_embed_artifact"
    if rel.startswith("artist/Lana Del Rey/") and base.endswith(" remix"):
        if " - " not in base and "(" not in base:
            return "partial_embed_artifact"
    return None


def search_collection(rel):
    target = stem(rel)
    if not target:
        return []
    roots = [
        Path(MUSIC_DIR) / "artist" / "Lana Del Rey",
        Path(MUSIC_DIR) / "artist" / "Lana Del Ray",
        Path(MUSIC_DIR) / "playlist" / "current",
    ]
    found = []
    for root in roots:
        if not root.exists():
            continue
        for p in root.rglob("*.m4a"):
            s = stem(str(p))
            if s == target:
                found.append(str(p.relative_to(MUSIC_DIR)))
            elif len(target) > 14 and target in s:
                found.append(str(p.relative_to(MUSIC_DIR)))
    return found


def main():
    paths = load_csv()
    db_tracks = {}
    if os.path.exists(DB_PATH):
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        for row in conn.execute(
            "SELECT t.query, t.title, t.status, t.file_path, a.name "
            "FROM tracks t JOIN artists a ON t.artist_id = a.id"
        ):
            if row["file_path"]:
                db_tracks[row["file_path"]] = dict(row)
        conn.close()

    buckets = {
        "exists": [],
        "discard": [],
        "renamed": [],
        "missing": [],
    }

    for rel in paths:
        entry = {"path": rel}
        junk = is_junk(rel)
        if junk:
            entry["reason"] = junk
            buckets["discard"].append(entry)
            continue

        full = Path(MUSIC_DIR) / rel
        if full.exists() and full.stat().st_size > 0:
            entry["reason"] = "file_exists_navidrome_stale"
            buckets["exists"].append(entry)
            continue

        alt, how = fuzzy_find(rel)
        if alt:
            entry["found_at"] = alt
            entry["match"] = how
            buckets["renamed"].append(entry)
            continue

        global_hits = search_collection(rel)
        if global_hits:
            entry["found_at"] = global_hits[0]
            if len(global_hits) > 1:
                entry["also"] = global_hits[1:4]
            buckets["renamed"].append(entry)
            continue

        fp = str(full)
        if fp in db_tracks:
            entry["db_status"] = db_tracks[fp]["status"]
            entry["db_path"] = db_tracks[fp]["file_path"]
        entry["reason"] = "not_on_disk"
        buckets["missing"].append(entry)

    OUT_DIR.mkdir(exist_ok=True)

    def dump(name, items):
        path = OUT_DIR / name
        with open(path, "w") as f:
            for it in items:
                parts = [it["path"]]
                for k in ("reason", "found_at", "match", "db_status"):
                    if k in it:
                        parts.append(f"{k}={it[k]}")
                f.write(" | ".join(parts) + "\n")
        return path

    print(f"MUSIC_DIR={MUSIC_DIR}")
    print(f"Total: {len(paths)}\n")
    for k, v in buckets.items():
        print(f"  {k}: {len(v)}")
        dump(f"navidrome_{k}.txt", v)

    print(f"\nWrote reports to {OUT_DIR}/")


if __name__ == "__main__":
    main()
