# PYTHON_ARGCOMPLETE_OK
"""
music_manager/cli.py
====================
Argument-parser CLI frontend for Music Manager.

Subcommands
-----------
  sync      <name>   True sync: update DB from tracklist, download pending.
  status    <name>   Show a summary of track statuses for an artist/playlist.
  list               List all artists and playlists stored in the database.
  bootstrap <name>   Seed the database without downloading.
  remove    <name>   Remove specific tracks from the database (files on disk are untouched).
  delete    <name>   Remove specific tracks from the DB and delete files.
  repair-paths <name> Rename completed tracks to canonical titles and fix DB paths.
  repair-lyrics <name> Detect and fix lyrics sync drift (offset / optional redownload / ASR)
  re-embed      <name>   Re-fetch iTunes metadata and embed tags into existing files
  romanize-lrc  <name>   Romanize sidecar .lrc files (rules or AI); does not touch M4A tags
  romanize-embed         Scan .lrc + plain M4A lyrics under MUSIC_DIR; AI romanize + lyrics-only embed
"""
import argparse
import sys
import threading
from rich.console import Console
from rich.table import Table
from rich import box

console = Console()


def print_tracklist_duplicates(duplicates, raw_count=None, unique_count=None):
    """Print a warning when the tracklist file contains duplicate rows."""
    from music_manager.database import format_tracklist_duplicate_warning

    lines = format_tracklist_duplicate_warning(duplicates, raw_count, unique_count)
    for line in lines:
        console.print(line)
    if lines:
        console.print()


def _auto_export_playlist_m3u(playlist_name, reason):
    """Best-effort playlist export after mutating --playlist operations."""
    from music_manager.database import export_playlist_m3u

    try:
        result = export_playlist_m3u(playlist_name, fail_on_missing=False)
    except Exception as exc:
        console.print(f"[yellow]⚠ Auto M3U export failed after {reason}: {exc}[/yellow]")
        return

    console.print(
        f"[dim]Auto-exported M3U after {reason}: "
        f"{result['exported']}/{result['total']} entries, "
        f"{result['missing']} unresolved.[/dim]"
    )


# ---------------------------------------------------------------------------
# Subcommand handlers
# ---------------------------------------------------------------------------

def cmd_sync(args):
    """Download all pending tracks for an artist or playlist."""
    from music_manager.downloader import run_yt_download

    artist = args.artist
    threads = args.threads
    audio_format = args.format
    browser = args.cookies_from_browser or None
    is_playlist = getattr(args, "playlist", False)
    sync_delete = not getattr(args, "no_sync_delete", False)

    coll_type = "playlist" if is_playlist else "artist"
    console.print(
        f"\n[bold cyan]Syncing[/bold cyan] {coll_type}: [bold]{artist}[/bold]  "
        f"(threads={threads}, format={audio_format})\n"
    )
    success = run_yt_download(
        artist,
        cookies_from_browser=browser,
        audio_format=audio_format,
        threads=threads,
        is_playlist=is_playlist,
        sync_delete=sync_delete,
    )
    if success:
        console.print(f"\n[bold green]✓ Sync complete for '{artist}'.[/bold green]")
    else:
        console.print(f"\n[bold red]✗ Sync encountered errors for '{artist}'.[/bold red]")
        sys.exit(1)


def cmd_bootstrap(args):
    """Seed the database from tracklist without downloading."""
    from music_manager.database import bootstrap_collection, CollectionNameConflictError

    artist = args.artist
    sync_delete = not getattr(args, "no_sync_delete", False)
    is_playlist = getattr(args, "playlist", False)
    coll_type = "playlist" if is_playlist else "artist"
    mode = "sync" if sync_delete else "upsert-only"
    console.print(f"\n[bold cyan]Bootstrapping[/bold cyan] {coll_type}: [bold]{artist}[/bold] [dim]({mode})[/dim]…")
    try:
        result = bootstrap_collection(artist, is_playlist=is_playlist, sync_delete=sync_delete)
        removed = result.get("removed", 0)
        upserted = result.get("upserted", 0)
        print_tracklist_duplicates(
            result.get("duplicates", []),
            raw_count=result.get("raw_count"),
            unique_count=upserted,
        )
        console.print(f"[bold green]✓ Bootstrap complete for '{artist}'.[/bold green]  "
                      f"[dim]{upserted} tracks upserted, {removed} removed.[/dim]")
        if is_playlist:
            _auto_export_playlist_m3u(artist, "bootstrap")
    except CollectionNameConflictError as exc:
        console.print(f"[bold red]✗ Bootstrap failed:[/bold red] {exc}")
        sys.exit(1)
    except Exception as exc:
        console.print(f"[bold red]✗ Bootstrap failed:[/bold red] {exc}")
        sys.exit(1)


def _delete_files(file_paths: list[str | None], restrict_to_dir=None) -> tuple[int, int, int]:
    """Delete .m4a files and their sidecar .lrc files from disk.

    Returns (audio_deleted, lrc_deleted, skipped_shared) counts.
    """
    import os
    from music_manager.database import count_tracks_by_file_path
    audio_deleted = 0
    lrc_deleted = 0
    skipped_shared = 0
    for fp in file_paths:
        if not fp:
            continue
        if restrict_to_dir:
            try:
                if os.path.commonpath(
                    [os.path.abspath(fp), os.path.abspath(restrict_to_dir)]
                ) != os.path.abspath(restrict_to_dir):
                    continue
            except Exception:
                continue
        # If another DB row still references this path, keep the physical file.
        if count_tracks_by_file_path(fp) > 0:
            skipped_shared += 1
            continue
        if os.path.exists(fp):
            os.remove(fp)
            audio_deleted += 1
        lrc = os.path.splitext(fp)[0] + ".lrc"
        if os.path.exists(lrc):
            os.remove(lrc)
            lrc_deleted += 1
    return audio_deleted, lrc_deleted, skipped_shared


def _perform_db_removal(artist, is_playlist, failed=False, all_tracks=False, track_query=None):
    """Removes tracks from the database and returns a tuple (count, file_paths)."""
    from music_manager.database import get_db_connection
    
    file_paths = []
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM artists WHERE name = ? AND is_playlist = ?", (artist, 1 if is_playlist else 0))
        row = cursor.fetchone()
        if not row:
            return None, []
        artist_id = row["id"]

        if failed:
            cur = conn.cursor()
            cur.execute(
                "SELECT id, file_path FROM tracks WHERE artist_id = ? AND status = 'failed'",
                (artist_id,),
            )
            rows = cur.fetchall()
            file_paths = [r["file_path"] for r in rows]
            with conn:
                conn.execute(
                    "DELETE FROM tracks WHERE artist_id = ? AND status = 'failed'",
                    (artist_id,),
                )
            return len(rows), file_paths

        elif all_tracks:
            cur = conn.cursor()
            cur.execute("SELECT id, file_path FROM tracks WHERE artist_id = ?", (artist_id,))
            rows = cur.fetchall()
            file_paths = [r["file_path"] for r in rows]
            with conn:
                conn.execute("DELETE FROM tracks WHERE artist_id = ?", (artist_id,))
            return len(rows), file_paths

        elif track_query:
            query_fragment = track_query.lower()
            cur = conn.cursor()
            cur.execute(
                "SELECT id, query, title, file_path FROM tracks WHERE artist_id = ?",
                (artist_id,),
            )
            matches = [
                r for r in cur.fetchall()
                if query_fragment in r["title"].lower() or query_fragment in r["query"].lower()
            ]
            if not matches:
                return 0, []
            file_paths = [r["file_path"] for r in matches]
            with conn:
                conn.executemany(
                    "DELETE FROM tracks WHERE id = ?",
                    [(r["id"],) for r in matches],
                )
            return len(matches), file_paths

    return 0, []


def cmd_remove(args):
    """Remove tracks from the database (files on disk are untouched)."""
    artist = args.artist
    is_playlist = getattr(args, "playlist", False)
    coll_type = "playlist" if is_playlist else "artist"

    count, file_paths = _perform_db_removal(
        artist,
        is_playlist,
        failed=args.failed,
        all_tracks=args.all,
        track_query=args.track,
    )
    if count is None:
        console.print(f"[yellow]{coll_type.capitalize()} '{artist}' not found in the database.[/yellow]")
        return
        
    if count == 0 and args.track:
        console.print(f"[yellow]No tracks matching '{args.track}' found for {coll_type} '{artist}'.[/yellow]")
        return

    console.print(
        f"[bold green]✓ Removed {count} track(s) for {coll_type} '{artist}' from the database.[/bold green]  "
        f"[dim]Files on disk are untouched.[/dim]"
    )
    if is_playlist:
        _auto_export_playlist_m3u(artist, "remove")


def cmd_delete(args):
    """Remove tracks from the database AND delete their files from disk."""
    artist = args.artist
    is_playlist = getattr(args, "playlist", False)
    coll_type = "playlist" if is_playlist else "artist"

    count, file_paths = _perform_db_removal(
        artist,
        is_playlist,
        failed=args.failed,
        all_tracks=args.all,
        track_query=args.track,
    )
    if count is None:
        console.print(f"[yellow]{coll_type.capitalize()} '{artist}' not found in the database.[/yellow]")
        return
        
    if count == 0 and args.track:
        console.print(f"[yellow]No tracks matching '{args.track}' found for {coll_type} '{artist}'.[/yellow]")
        return

    restrict_to_dir = None
    if is_playlist:
        from music_manager.database import get_collection_dir
        restrict_to_dir = get_collection_dir(artist, is_playlist=True)
    audio_del, lrc_del, skipped_shared = _delete_files(file_paths, restrict_to_dir=restrict_to_dir)
    console.print(
        f"[bold green]✓ Deleted {count} track(s) for {coll_type} '{artist}' from the database and disk.[/bold green]  "
        f"[dim]{audio_del} audio, {lrc_del} .lrc deleted.[/dim]"
    )
    if skipped_shared:
        console.print(
            f"[yellow]⚠ Skipped deleting {skipped_shared} file(s) still referenced by other DB rows.[/yellow]"
        )
    if is_playlist:
        _auto_export_playlist_m3u(artist, "delete")


def cmd_export_m3u(args):
    """Export a playlist to M3U and unresolved track report."""
    from music_manager.database import export_playlist_m3u

    name = args.artist
    console.print(f"\n[bold cyan]Exporting M3U[/bold cyan] for playlist: [bold]{name}[/bold]\n")
    try:
        result = export_playlist_m3u(name, fail_on_missing=args.fail_on_missing)
    except (LookupError, FileNotFoundError, RuntimeError) as exc:
        console.print(f"[yellow]{exc}[/yellow]")
        if isinstance(exc, RuntimeError):
            sys.exit(1)
        return

    console.print(
        f"[bold green]✓ Export complete.[/bold green] "
        f"[dim]{result['exported']}/{result['total']} entries in M3U, "
        f"{result['missing']} unresolved.[/dim]"
    )
    console.print(f"[dim]M3U:[/dim] {result['m3u_path']}")
    console.print(f"[dim]Missing report:[/dim] {result['missing_csv_path']}")


def cmd_cleanup_playlist_links(args):
    """Delete legacy playlist-local audio files after reference-only migration."""
    from music_manager.database import cleanup_playlist_links

    name = args.artist
    mode = "dry run" if args.dry_run else "apply"
    console.print(f"\n[bold cyan]Cleaning playlist links[/bold cyan] ({mode}) for [bold]{name}[/bold]\n")
    try:
        result = cleanup_playlist_links(name, dry_run=args.dry_run)
    except (LookupError, FileNotFoundError, RuntimeError) as exc:
        console.print(f"[yellow]{exc}[/yellow]")
        if isinstance(exc, RuntimeError):
            sys.exit(1)
        return

    suffix = " (no changes written)" if args.dry_run else ""
    console.print(
        f"[bold green]✓ Cleanup complete[/bold green]{suffix}. "
        f"[dim]{result['removed_audio']} audio and {result['removed_lrc']} .lrc removed.[/dim]"
    )
    if not args.dry_run:
        _auto_export_playlist_m3u(name, "cleanup-playlist-links")


def cmd_pull_playlist(args):
    """Pull Spotify playlist → playlist.csv (optional source; see docs/contracts)."""
    from music_manager.playlist_pull import pull_spotify_browser

    name = args.name
    console.print(
        f"\n[bold cyan]Pulling playlist[/bold cyan] [bold]{name}[/bold] "
        f"(Spotify browser: {args.browser})…\n"
    )
    try:
        result = pull_spotify_browser(
            name,
            args.url,
            args.browser,
            require_album=args.require_album,
        )
    except Exception as exc:
        console.print(f"[bold red]✗ Pull failed:[/bold red] {exc}")
        sys.exit(1)

    console.print(
        f"[bold green]✓ Wrote {len(result.entries)} tracks[/bold green] "
        f"via [dim]{result.source}[/dim] → [dim]{result.csv_path}[/dim]"
    )
    if result.missing_albums:
        console.print(
            f"[yellow]⚠ {result.missing_albums} track(s) have no album "
            f"(weaker iTunes grouping). Use --require-album to fail instead.[/yellow]"
        )

    if args.bootstrap or args.sync:
        boot_args = argparse.Namespace(
            artist=name, playlist=True, no_sync_delete=False
        )
        cmd_bootstrap(boot_args)
    if args.sync:
        sync_args = argparse.Namespace(
            artist=name,
            playlist=True,
            threads=args.threads,
            format=args.format,
            cookies_from_browser=args.cookies_from_browser,
            no_sync_delete=False,
        )
        cmd_sync(sync_args)


def cmd_status(args):
    """Show track statuses for an artist or playlist."""
    from music_manager.database import (
        get_db_connection,
        load_collection_tracklist,
        find_tracklist_duplicates,
        dedupe_tracklist_preserve_order,
    )

    artist = args.artist
    is_playlist = getattr(args, "playlist", False)
    coll_type = "playlist" if is_playlist else "artist"

    raw_tracks = load_collection_tracklist(artist, is_playlist=is_playlist)
    duplicates = find_tracklist_duplicates(raw_tracks)
    if duplicates:
        print_tracklist_duplicates(
            duplicates,
            raw_count=len(raw_tracks),
            unique_count=len(dedupe_tracklist_preserve_order(raw_tracks)),
        )

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM artists WHERE name = ? AND is_playlist = ?", (artist, 1 if is_playlist else 0))
        row = cursor.fetchone()
        if not row:
            console.print(f"[yellow]{coll_type.capitalize()} '{artist}' not found in the database.[/yellow]")
            console.print("Run [bold]bootstrap[/bold] or [bold]sync[/bold] first.")
            return
        artist_id = row["id"]

        cursor.execute(
            """
            SELECT status, COUNT(*) AS cnt
            FROM tracks
            WHERE artist_id = ?
            GROUP BY status
            ORDER BY status
            """,
            (artist_id,),
        )
        rows = cursor.fetchall()

        # Grand total
        cursor.execute("SELECT COUNT(*) AS total FROM tracks WHERE artist_id = ?", (artist_id,))
        total = cursor.fetchone()["total"]

    table = Table(
        title=f"Track Status — {coll_type.capitalize()}: {artist}",
        box=box.ROUNDED,
        show_lines=False,
        header_style="bold magenta",
    )
    table.add_column("Status", style="cyan", min_width=12)
    table.add_column("Count", justify="right", style="white")
    table.add_column("% of total", justify="right", style="dim")

    status_colors = {
        "completed": "green",
        "pending": "yellow",
        "failed": "red",
    }

    completed_cnt = 0
    pending_cnt = 0
    failed_cnt = 0

    for r in rows:
        status = r["status"]
        cnt = r["cnt"]
        if status == "completed":
            completed_cnt = cnt
        elif status == "pending":
            pending_cnt = cnt
        elif status == "failed":
            failed_cnt = cnt

        pct = f"{cnt / total * 100:.1f}%" if total else "—"
        color = status_colors.get(status, "white")
        table.add_row(f"[{color}]{status}[/{color}]", str(cnt), pct)

    table.add_section()
    comp_pct = (completed_cnt / total) * 100 if total else 0.0
    table.add_row("[bold]Total[/bold]", f"[bold]{total}[/bold]", f"[bold green]{comp_pct:.1f}% completed[/bold green]")

    console.print()
    console.print(table)
    
    if total:
        comp_pct = (completed_cnt / total) * 100
        bar_width = 30
        filled = int((completed_cnt / total) * bar_width)
        bar = "[green]█[/green]" * filled + "[dim]░[/dim]" * (bar_width - filled)
        
        console.print(f" [bold]Completion Status:[/bold] {bar} [bold green]{comp_pct:.1f}%[/bold green]")
        console.print(f" [dim]Downloaded: {completed_cnt} | Pending: {pending_cnt} | Failed: {failed_cnt} | Total: {total}[/dim]\n")
        if failed_cnt > 0:
            console.print(f" [bold red]⚠ {failed_cnt} track(s) failed to download.[/bold red] Run `music-manager status \"{artist}\" --show-failed` to view failure details.\n")

    if args.show_failed:
        with get_db_connection() as conn:
            c = conn.cursor()
            c.execute(
                "SELECT query, failure_reason FROM tracks WHERE artist_id = ? AND status = 'failed'",
                (artist_id,),
            )
            failed = c.fetchall()

        if not failed:
            console.print("[green]No failed tracks.[/green]")
            return

        fail_table = Table(
            title="Failed Tracks",
            box=box.SIMPLE_HEAD,
            header_style="bold red",
            show_lines=True,
        )
        fail_table.add_column("Query", style="red", ratio=2)
        fail_table.add_column("Reason", style="dim", ratio=3)
        for f in failed:
            fail_table.add_row(f["query"], f["failure_reason"] or "—")
        console.print(fail_table)


def cmd_repair_paths(args):
    """Rename completed tracks to canonical titles and refresh DB file paths."""
    from music_manager.database import repair_collection_paths

    artist = args.artist
    is_playlist = getattr(args, "playlist", False)
    coll_type = "playlist" if is_playlist else "artist"
    mode = "dry run" if args.dry_run else "repair"

    console.print(
        f"\n[bold cyan]Repairing paths[/bold cyan] ({mode}) for {coll_type}: [bold]{artist}[/bold]\n"
    )

    try:
        result = repair_collection_paths(artist, is_playlist=is_playlist, dry_run=args.dry_run)
    except LookupError as exc:
        console.print(f"[yellow]{exc}[/yellow]")
        console.print("Run [bold]bootstrap[/bold] or [bold]sync[/bold] first.")
        return
    except FileNotFoundError as exc:
        console.print(f"[yellow]{exc}[/yellow]")
        return

    if result["failed"]:
        fail_table = Table(title="Repair Failures", box=box.SIMPLE_HEAD, header_style="bold red")
        fail_table.add_column("Query", ratio=2)
        fail_table.add_column("Reason", ratio=2)
        for item in result["failed"]:
            fail_table.add_row(item["query"], item["reason"])
        console.print(fail_table)
        console.print()

    suffix = " (no changes written)" if args.dry_run else ""
    console.print(
        f"[bold green]✓ Repair complete for '{artist}'.[/bold green]{suffix}  "
        f"[dim]{result['renamed']} renamed, {result['db_updated']} DB paths updated, "
        f"{result['unchanged']} unchanged, {result['skipped']} skipped.[/dim]"
    )
    if is_playlist and not args.dry_run:
        _auto_export_playlist_m3u(artist, "repair-paths")


def cmd_romanize_lrc(args):
    """Romanize synced .lrc sidecars for a collection (offline rules or optional AI)."""
    from rich.progress import (
        BarColumn,
        MofNCompleteColumn,
        Progress,
        SpinnerColumn,
        TextColumn,
        TimeElapsedColumn,
    )

    from music_manager.database import romanize_collection_lrc

    artist = args.artist
    is_playlist = getattr(args, "playlist", False)
    coll_type = "playlist" if is_playlist else "artist"
    method = args.method
    mode = "dry run" if args.dry_run else f"romanize ({method})"
    scope = "all tracks" if args.all else f"{len(args.track)} track selection(s)"
    threads = 1 if method == "ai" else max(1, args.threads)

    if method == "ai" and args.threads > 1:
        console.print(
            "[yellow]AI mode uses one request per song; --threads forced to 1.[/yellow]"
        )

    console.print(
        f"\n[bold cyan]Romanizing .lrc files[/bold cyan] ({mode}, {scope}, "
        f"{threads} worker{'s' if threads != 1 else ''}) "
        f"for {coll_type}: [bold]{artist}[/bold]\n"
    )

    progress_lock = threading.Lock()

    def on_progress(current, total, query, event):
        with progress_lock:
            if event == "init":
                progress.update(task_id, total=total or 1)
                return
            label = query if len(query) <= 55 else query[:52] + "..."
            if event == "start":
                progress.update(task_id, completed=current - 1, description=label)
            elif event in ("success", "fail", "skip"):
                progress.update(task_id, completed=current, description=label)

    try:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            console=console,
            transient=False,
        ) as progress:
            task_id = progress.add_task("Preparing…", total=1)
            result = romanize_collection_lrc(
                artist,
                is_playlist=is_playlist,
                track_fragments=args.track,
                all_tracks=args.all,
                method=method,
                dry_run=args.dry_run,
                backup=args.backup,
                informal_hindi=not args.no_informal_hindi,
                progress_callback=on_progress,
                threads=threads,
            )
    except LookupError as exc:
        console.print(f"[yellow]{exc}[/yellow]")
        console.print("Run [bold]bootstrap[/bold] or [bold]sync[/bold] first.")
        return
    except FileNotFoundError as exc:
        console.print(f"[yellow]{exc}[/yellow]")
        return
    except ImportError as exc:
        console.print(f"[red]Missing dependency for romanize-lrc: {exc}[/red]")
        if method == "rules":
            console.print('Install with: [bold]pip install -e ".[romanize]"[/bold]')
        else:
            console.print(
                'Install with: [bold]pip install -e ".[romanize-ai]"[/bold] '
                "and set [bold]GEMINI_API_KEY[/bold]."
            )
        return
    except RuntimeError as exc:
        console.print(f"[red]{exc}[/red]")
        return

    if result["selected"] == 0:
        console.print(
            f"[yellow]No tracks matched the selection for {coll_type} '{artist}'.[/yellow]"
        )
        return

    if result["failed"]:
        fail_table = Table(
            title="Romanize failures", box=box.SIMPLE_HEAD, header_style="bold red"
        )
        fail_table.add_column("Query", ratio=2)
        fail_table.add_column("Reason", ratio=2)
        for item in result["failed"]:
            fail_table.add_row(item["query"], item["reason"])
        console.print(fail_table)
        console.print()

    suffix = " (no changes written)" if args.dry_run else ""
    console.print(
        f"[bold green]✓ Romanize-lrc complete for '{artist}'.[/bold green]{suffix}  "
        f"[dim]{result['romanized']} file(s) updated, "
        f"{result['skipped']} skipped (already Latin/unchanged), "
        f"{result['no_lrc']} without .lrc, "
        f"{len(result['failed'])} failed.[/dim]"
    )
    if args.backup and not args.dry_run and result["romanized"]:
        console.print("[dim]Backups: *.lrc.bak beside each updated file.[/dim]")
    if result["failed"] and not args.dry_run:
        sys.exit(1)


def cmd_romanize_embed(args):
    """Scan library .lrc files, AI-romanize non-Latin lyrics, embed lyrics tag only."""
    import asyncio

    from rich.progress import (
        BarColumn,
        MofNCompleteColumn,
        Progress,
        SpinnerColumn,
        TextColumn,
        TimeElapsedColumn,
    )

    from music_manager.config import MUSIC_DIR
    from music_manager.lyrics_romanize_ai import DEFAULT_MODEL
    from music_manager.lyrics_romanize_pipeline import (
        discover_lrc_jobs,
        run_romanize_embed_library,
    )

    music_dir = args.music_dir or MUSIC_DIR
    workers = max(1, args.workers)
    mode = "dry run" if args.dry_run else "romanize + embed"

    min_ratio = args.min_indic_percent / 100.0
    jobs_preview, discover_stats = discover_lrc_jobs(
        music_dir, limit=args.limit, min_indic_ratio=min_ratio
    )
    console.print(
        f"\n[bold cyan]Romanize-embed library[/bold cyan] ({mode}, {workers} workers)\n"
        f"  Music dir: [bold]{music_dir}[/bold]\n"
        f"  Indic letter threshold: [bold]>{args.min_indic_percent}%[/bold]\n"
        f"  Scanned: {discover_stats['scanned_lrc']} .lrc, "
        f"{discover_stats['scanned_m4a']} .m4a (no sidecar)  "
        f"→  to process: [bold]{len(jobs_preview)}[/bold]\n"
        f"  [dim]({discover_stats.get('from_m4a_tag', 0)} from embedded plain lyrics) "
        f"below threshold: {discover_stats['below_indic_threshold']}, "
        f"already AI-marked: {discover_stats['already_ai_marked']}, "
        f"no .m4a: {discover_stats['no_m4a']}, "
        f"no lyrics tag: {discover_stats.get('no_lyrics_tag', 0)}[/dim]\n"
    )

    if not jobs_preview:
        console.print(
            "[yellow]No qualifying .lrc or plain-in-M4A lyrics found to romanize.[/yellow]"
        )
        return

    if args.dry_run and len(jobs_preview) <= 20:
        for job in jobs_preview:
            console.print(f"  [dim]would update[/dim] {job.label}")

    progress_lock = threading.Lock()

    def on_progress(current, total, label, event):
        with progress_lock:
            if event == "init":
                progress.update(task_id, total=total or 1)
                return
            short = label if len(label) <= 55 else "…" + label[-52:]
            progress.update(task_id, completed=current, description=short)

    try:

        async def _run():
            return await run_romanize_embed_library(
                music_dir=music_dir,
                workers=workers,
                model=args.model or DEFAULT_MODEL,
                dry_run=args.dry_run,
                backup=args.backup,
                limit=args.limit,
                min_indic_ratio=min_ratio,
                progress_callback=on_progress,
            )

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            console=console,
            transient=False,
        ) as progress:
            task_id = progress.add_task("Starting…", total=len(jobs_preview))
            result = asyncio.run(_run())
    except ImportError as exc:
        console.print(f"[red]Missing dependency: {exc}[/red]")
        console.print(
            'Install: [bold]pip install -e ".[romanize-ai]"[/bold]  '
            "and set [bold]GEMINI_API_KEY[/bold]."
        )
        return
    except RuntimeError as exc:
        console.print(f"[red]{exc}[/red]")
        return

    if result["failed"]:
        fail_table = Table(
            title="Failures", box=box.SIMPLE_HEAD, header_style="bold red"
        )
        fail_table.add_column("File", ratio=2)
        fail_table.add_column("Reason", ratio=2)
        for item in result["failed"][:30]:
            fail_table.add_row(item["label"], item["reason"])
        console.print(fail_table)
        if len(result["failed"]) > 30:
            console.print(f"[dim]… and {len(result['failed']) - 30} more[/dim]")
        console.print()

    suffix = " (no changes written)" if args.dry_run else ""
    updated = result["would_update"] if args.dry_run else result["updated"]
    console.print(
        f"[bold green]✓ Romanize-embed complete.[/bold green]{suffix}  "
        f"[dim]{updated} updated "
        f"({result.get('updated_lrc', 0)} .lrc, {result.get('updated_m4a_tag', 0)} plain-in-M4A), "
        f"{result['skipped']} skipped, {len(result['failed'])} failed.[/dim]"
    )
    if args.backup and not args.dry_run and result["updated"]:
        console.print("[dim]Backups: *.lrc.bak beside each updated file.[/dim]")
    if result["failed"] and not args.dry_run:
        sys.exit(1)


def cmd_reembed(args):
    """Re-fetch iTunes metadata and embed tags into existing audio files."""
    from rich.progress import (
        BarColumn,
        MofNCompleteColumn,
        Progress,
        SpinnerColumn,
        TextColumn,
        TimeElapsedColumn,
    )

    from music_manager.database import reembed_collection

    artist = args.artist
    is_playlist = getattr(args, "playlist", False)
    coll_type = "playlist" if is_playlist else "artist"
    mode = "dry run" if args.dry_run else "re-embed"
    failed_only = getattr(args, "failed", False)
    if failed_only:
        scope = "failed tracks only"
    elif args.all:
        scope = "all tracks"
    else:
        scope = f"{len(args.track)} track selection(s)"
    threads = max(1, args.threads)

    console.print(
        f"\n[bold cyan]Re-embedding metadata[/bold cyan] ({mode}, {scope}, "
        f"{threads} thread{'s' if threads != 1 else ''}) "
        f"for {coll_type}: [bold]{artist}[/bold]\n"
    )

    progress_lock = threading.Lock()

    def on_progress(current, total, query, event):
        with progress_lock:
            if event == "init":
                progress.update(task_id, total=total or 1)
                return
            label = query if len(query) <= 55 else query[:52] + "..."
            if event == "start":
                progress.update(task_id, completed=current - 1, description=label)
            elif event in ("success", "fail"):
                progress.update(task_id, completed=current, description=label)

    try:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            console=console,
            transient=False,
        ) as progress:
            task_id = progress.add_task("Preparing…", total=1)
            result = reembed_collection(
                artist,
                is_playlist=is_playlist,
                track_fragments=args.track,
                all_tracks=args.all,
                failed_only=failed_only,
                dry_run=args.dry_run,
                progress_callback=on_progress,
                threads=threads,
            )
    except LookupError as exc:
        console.print(f"[yellow]{exc}[/yellow]")
        console.print("Run [bold]bootstrap[/bold] or [bold]sync[/bold] first.")
        return
    except FileNotFoundError as exc:
        console.print(f"[yellow]{exc}[/yellow]")
        return

    if result["selected"] == 0:
        console.print(
            f"[yellow]No tracks matched the selection for {coll_type} '{artist}'.[/yellow]"
        )
        return

    if result["failed"]:
        fail_table = Table(title="Re-embed Failures", box=box.SIMPLE_HEAD, header_style="bold red")
        fail_table.add_column("Query", ratio=2)
        fail_table.add_column("Reason", ratio=2)
        for item in result["failed"]:
            fail_table.add_row(item["query"], item["reason"])
        console.print(fail_table)
        console.print()

    suffix = " (no changes written)" if args.dry_run else ""
    console.print()
    console.print(
        f"[bold green]✓ Re-embed complete for '{artist}'.[/bold green]{suffix}  "
        f"[dim]{result['embedded']}/{result['selected']} embedded, "
        f"{len(result['failed'])} failed.[/dim]"
    )
    if is_playlist and not args.dry_run:
        _auto_export_playlist_m3u(artist, "re-embed")
    if result["failed"] and not args.dry_run:
        sys.exit(1)


def cmd_repair_lyrics(args):
    """Detect and repair lyrics sync drift for completed tracks."""
    from rich.progress import (
        BarColumn,
        MofNCompleteColumn,
        Progress,
        SpinnerColumn,
        TextColumn,
        TimeElapsedColumn,
    )

    from music_manager.lyrics_sync import repair_collection_lyrics

    if args.asr:
        from music_manager.lyrics_sync_asr import whisper_available

        if not whisper_available():
            console.print(
                "[red]faster-whisper not installed. "
                "Install with: pip install -e '.[lyrics-repair]'[/red]"
            )
            sys.exit(1)

    artist = args.artist
    is_playlist = getattr(args, "playlist", False)
    coll_type = "playlist" if is_playlist else "artist"
    mode = "dry run" if args.dry_run else "repair"
    scope = "all tracks" if args.all else f"{len(args.track)} track selection(s)"
    threads = max(1, args.threads)
    extras = []
    if args.redownload:
        extras.append("redownload")
    if args.asr:
        extras.append("ASR")
    if args.backup:
        extras.append("backup")
    extra_note = f", {', '.join(extras)}" if extras else ""

    console.print(
        f"\n[bold cyan]Repairing lyrics sync[/bold cyan] ({mode}, {scope}{extra_note}, "
        f"{threads} thread{'s' if threads != 1 else ''}) "
        f"for {coll_type}: [bold]{artist}[/bold]\n"
    )

    progress_lock = threading.Lock()

    def on_progress(current, total, query, event):
        with progress_lock:
            if event == "init":
                progress.update(task_id, total=total or 1)
                return
            label = query if len(query) <= 55 else query[:52] + "..."
            if event == "start":
                progress.update(task_id, completed=current - 1, description=label)
            elif event in (
                "ok",
                "offset",
                "redownloaded",
                "flagged",
                "redownload_failed",
                "romanize_failed",
                "skipped_no_lrc",
            ):
                progress.update(task_id, completed=current, description=label)

    try:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            console=console,
            transient=False,
        ) as progress:
            task_id = progress.add_task("Preparing…", total=1)
            result = repair_collection_lyrics(
                artist,
                is_playlist=is_playlist,
                track_fragments=args.track if not args.all else None,
                dry_run=args.dry_run,
                redownload=args.redownload,
                use_asr=args.asr,
                backup=args.backup,
                threads=threads,
                progress_callback=on_progress,
            )
    except LookupError as exc:
        console.print(f"[yellow]{exc}[/yellow]")
        console.print("Run [bold]bootstrap[/bold] or [bold]sync[/bold] first.")
        sys.exit(1)
    except FileNotFoundError as exc:
        console.print(f"[yellow]{exc}[/yellow]")
        sys.exit(1)

    if result["selected"] == 0:
        console.print(
            f"[yellow]No tracks matched the selection for {coll_type} '{artist}'.[/yellow]"
        )
        return

    if result["results"]:
        table = Table(
            title="Lyrics repair results",
            box=box.SIMPLE_HEAD,
            header_style="bold",
        )
        table.add_column("Track", ratio=2)
        table.add_column("Status", ratio=1)
        table.add_column("Delta", justify="right", ratio=1)
        table.add_column("Notes", ratio=2)
        for item in result["results"]:
            delta = item.get("delta")
            if delta is None:
                delta_str = "—"
            else:
                delta_str = f"{delta:+.1f}s"
            table.add_row(
                item["query"],
                item["status"],
                delta_str,
                item.get("notes") or "—",
            )
        console.print(table)
        console.print()

    suffix = " (no changes written)" if args.dry_run else ""
    console.print(
        f"[bold green]✓ Lyrics repair complete for '{artist}'.[/bold green]{suffix}  "
        f"[dim]{result['selected']} scanned, "
        f"{result['ok']} ok, {result['offset']} offset, "
        f"{result['redownloaded']} redownloaded, {result['flagged']} flagged, "
        f"{result['redownload_failed']} redownload failed, "
        f"{result['romanize_failed']} romanize failed, "
        f"{result['skipped_no_lrc']} skipped (no .lrc).[/dim]"
    )
    if args.backup and not args.dry_run and result["offset"]:
        console.print("[dim]Backups: *.lrc.bak beside each updated file.[/dim]")
    if is_playlist and not args.dry_run and (
        result["offset"] or result["redownloaded"]
    ):
        _auto_export_playlist_m3u(artist, "repair-lyrics")


def cmd_list(args):
    """List all artists and playlists in the database."""
    from music_manager.database import get_all_artist_stats

    collections = get_all_artist_stats()

    if not collections:
        console.print("[yellow]No artists or playlists found in the database.[/yellow]")
        console.print("Run [bold]sync <name>[/bold] or [bold]sync -p <playlist>[/bold] to get started.")
        return

    artists = [c for c in collections if not c.get("is_playlist")]
    playlists = [c for c in collections if c.get("is_playlist")]

    if artists:
        table_artists = Table(
            title="Music Manager — Artists",
            box=box.ROUNDED,
            header_style="bold magenta",
            show_lines=False,
        )
        table_artists.add_column("Artist", style="cyan", ratio=3)
        table_artists.add_column("Total",     justify="right")
        table_artists.add_column("✓ Done",    justify="right", style="green")
        table_artists.add_column("⏳ Pending", justify="right", style="yellow")
        table_artists.add_column("✗ Failed",  justify="right", style="red")

        for a in artists:
            table_artists.add_row(
                a["name"],
                str(a["total"] or 0),
                str(a["completed"] or 0),
                str(a["pending"] or 0),
                str(a["failed"] or 0),
            )
        console.print()
        console.print(table_artists)

    if playlists:
        table_playlists = Table(
            title="Music Manager — Playlists",
            box=box.ROUNDED,
            header_style="bold cyan",
            show_lines=False,
        )
        table_playlists.add_column("Playlist", style="cyan", ratio=3)
        table_playlists.add_column("Total",     justify="right")
        table_playlists.add_column("✓ Done",    justify="right", style="green")
        table_playlists.add_column("⏳ Pending", justify="right", style="yellow")
        table_playlists.add_column("✗ Failed",  justify="right", style="red")

        for p in playlists:
            table_playlists.add_row(
                p["name"],
                str(p["total"] or 0),
                str(p["completed"] or 0),
                str(p["pending"] or 0),
                str(p["failed"] or 0),
            )
        console.print()
        console.print(table_playlists)

    console.print()


# ---------------------------------------------------------------------------
# Autocompletion Completers
# ---------------------------------------------------------------------------

def artist_completer(prefix, **kwargs):
    """Custom completer that autocompletes artist and playlist names from disk and SQLite DB."""
    from music_manager.config import MUSIC_DIR
    from music_manager.database import get_db_connection
    import os
    artists = set()
    
    # 1. Scan artist folders on disk
    artist_base = os.path.join(MUSIC_DIR, "artist")
    if os.path.exists(artist_base):
        for item in os.listdir(artist_base):
            if os.path.isdir(os.path.join(artist_base, item)):
                artists.add(item)
                
    # 2. Scan playlist folders on disk
    playlist_base = os.path.join(MUSIC_DIR, "playlist")
    if os.path.exists(playlist_base):
        for item in os.listdir(playlist_base):
            if os.path.isdir(os.path.join(playlist_base, item)):
                artists.add(item)
                
    # 3. Scan from database rows
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM artists")
            for row in cursor.fetchall():
                artists.add(row["name"])
    except Exception:
        pass
        
    return [a for a in artists if a.lower().startswith(prefix.lower())]


# ---------------------------------------------------------------------------
# Parser construction
# ---------------------------------------------------------------------------

def build_parser():
    import argcomplete
    parser = argparse.ArgumentParser(
        prog="music-manager",
        description="Music Manager — download, sync, and manage your music library.",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")
    subparsers.required = True

    # sync
    p_sync = subparsers.add_parser("sync", help="Download/sync all pending tracks for an artist or playlist.")
    p_sync.add_argument("artist", help="Artist or playlist name.").completer = artist_completer
    p_sync.add_argument("-p", "--playlist", action="store_true",
                        help="Target a playlist instead of an artist.")
    p_sync.add_argument("--threads", type=int, default=3, metavar="N",
                        help="Number of concurrent download threads (default: 3).")
    p_sync.add_argument("--format", default="m4a", metavar="FMT",
                        help="Output audio format (default: m4a).").completer = argcomplete.completers.ChoicesCompleter(["m4a", "mp3", "opus", "ogg", "wav", "flac"])
    p_sync.add_argument("--cookies-from-browser", metavar="BROWSER",
                        help="Pass browser name to use its cookies (e.g. chrome, firefox).").completer = argcomplete.completers.ChoicesCompleter(["chrome", "firefox", "brave", "edge", "opera", "vivaldi", "chromium"])
    p_sync.add_argument(
        "--no-sync-delete",
        action="store_true",
        help="Only upsert — do not remove tracks absent from the tracklist.",
    )
    p_sync.set_defaults(func=cmd_sync)

    # bootstrap
    p_boot = subparsers.add_parser(
        "bootstrap",
        help="Seed the database from tracklist without downloading.",
    )
    p_boot.add_argument("artist", help="Artist or playlist name.").completer = artist_completer
    p_boot.add_argument("-p", "--playlist", action="store_true",
                        help="Target a playlist instead of an artist.")
    p_boot.add_argument(
        "--no-sync-delete",
        action="store_true",
        help="Only upsert — do not remove tracks absent from the tracklist.",
    )
    p_boot.set_defaults(func=cmd_bootstrap)

    # status
    p_status = subparsers.add_parser("status", help="Show track statuses for an artist or playlist.")
    p_status.add_argument("artist", help="Artist or playlist name.").completer = artist_completer
    p_status.add_argument("-p", "--playlist", action="store_true",
                        help="Target a playlist instead of an artist.")
    p_status.add_argument("--show-failed", action="store_true",
                          help="Print details of all failed tracks.")
    p_status.set_defaults(func=cmd_status)

    # list
    p_list = subparsers.add_parser("list", help="List all artists and playlists in the database.")
    p_list.set_defaults(func=cmd_list)

    # remove
    p_remove = subparsers.add_parser(
        "remove",
        help="Remove tracks from the database (files on disk are untouched).",
    )
    p_remove.add_argument("artist", help="Artist or playlist name.").completer = artist_completer
    p_remove.add_argument("-p", "--playlist", action="store_true",
                        help="Target a playlist instead of an artist.")
    grp = p_remove.add_mutually_exclusive_group(required=True)
    grp.add_argument("--track", metavar="TITLE",
                     help="Remove tracks whose title/query contains TITLE (case-insensitive) from the DB (files on disk are untouched).")
    grp.add_argument("--failed", action="store_true",
                     help="Remove all failed tracks from the DB (files on disk are untouched).")
    grp.add_argument("--all", action="store_true",
                     help="Remove ALL tracks for this artist/playlist from the DB (files on disk are untouched).")
    p_remove.set_defaults(func=cmd_remove)

    # delete
    p_delete = subparsers.add_parser(
        "delete",
        help="Remove tracks from the database AND delete their files from disk.",
    )
    p_delete.add_argument("artist", help="Artist or playlist name.").completer = artist_completer
    p_delete.add_argument("-p", "--playlist", action="store_true",
                        help="Target a playlist instead of an artist.")
    grp_del = p_delete.add_mutually_exclusive_group(required=True)
    grp_del.add_argument("--track", metavar="TITLE",
                     help="Delete tracks whose title/query contains TITLE (case-insensitive), removing files and database entries.")
    grp_del.add_argument("--failed", action="store_true",
                     help="Delete all failed tracks, removing files and database entries.")
    grp_del.add_argument("--all", action="store_true",
                     help="Delete ALL tracks for this artist/playlist, removing files and database entries.")
    p_delete.set_defaults(func=cmd_delete)

    # repair-paths
    p_repair = subparsers.add_parser(
        "repair-paths",
        help="Rename completed tracks to canonical titles and fix DB file paths.",
    )
    p_repair.add_argument("artist", help="Artist or playlist name.").completer = artist_completer
    p_repair.add_argument("-p", "--playlist", action="store_true",
                          help="Target a playlist instead of an artist.")
    p_repair.add_argument("--dry-run", action="store_true",
                          help="Preview renames and DB updates without writing changes.")
    p_repair.set_defaults(func=cmd_repair_paths)

    # re-embed
    p_reembed = subparsers.add_parser(
        "re-embed",
        help="Re-fetch iTunes metadata and embed tags into existing audio files.",
    )
    p_reembed.add_argument("artist", help="Artist or playlist name.").completer = artist_completer
    p_reembed.add_argument("-p", "--playlist", action="store_true",
                           help="Target a playlist instead of an artist.")
    p_reembed.add_argument("--dry-run", action="store_true",
                           help="Preview which tracks would be re-embedded without writing changes.")
    grp_reembed = p_reembed.add_mutually_exclusive_group(required=True)
    grp_reembed.add_argument("--all", action="store_true",
                             help="Re-embed ALL tracks for this artist/playlist.")
    grp_reembed.add_argument("--failed", action="store_true",
                             help="Re-embed only tracks with status 'failed' that have a file on disk.")
    grp_reembed.add_argument("--track", nargs="+", metavar="TITLE",
                             help="Re-embed tracks whose title/query contains any TITLE (case-insensitive). "
                                  "Pass multiple titles to re-embed several tracks at once.")
    p_reembed.add_argument("--threads", type=int, default=3, metavar="N",
                           help="Concurrent embed workers (default: 3). Use 1 for sequential.")

    p_reembed.set_defaults(func=cmd_reembed)

    # repair-lyrics
    p_repair_lyrics = subparsers.add_parser(
        "repair-lyrics",
        help="Detect and fix lyrics sync drift (duration offset; optional redownload / ASR).",
    )
    p_repair_lyrics.add_argument("artist", help="Artist or playlist name.").completer = artist_completer
    p_repair_lyrics.add_argument("-p", "--playlist", action="store_true",
                                 help="Target a playlist instead of an artist.")
    p_repair_lyrics.add_argument("--dry-run", action="store_true",
                                 help="Preview repairs without writing changes.")
    p_repair_lyrics.add_argument("--redownload", action="store_true",
                                 help="Re-download audio when wrong-cut drift is detected.")
    p_repair_lyrics.add_argument("--asr", action="store_true",
                                 help="Use local Whisper for low-confidence first-line alignment.")
    p_repair_lyrics.add_argument("--backup", action="store_true",
                                 help="Write .lrc.bak before overwriting (first run only per file).")
    grp_repair_lyrics = p_repair_lyrics.add_mutually_exclusive_group(required=True)
    grp_repair_lyrics.add_argument("--all", action="store_true",
                                   help="Repair ALL completed tracks for this artist/playlist.")
    grp_repair_lyrics.add_argument("--track", nargs="+", metavar="TITLE",
                                   help="Repair tracks whose title/query contains any TITLE (case-insensitive). "
                                        "Pass multiple titles to repair several tracks at once.")
    p_repair_lyrics.add_argument("--threads", type=int, default=3, metavar="N",
                                   help="Concurrent repair workers (default: 3). Use 1 for sequential.")
    p_repair_lyrics.set_defaults(func=cmd_repair_lyrics)

    # romanize-lrc
    p_roman = subparsers.add_parser(
        "romanize-lrc",
        help="Romanize sidecar .lrc files to Latin (rules or AI). Does not change M4A tags.",
    )
    p_roman.add_argument("artist", help="Artist or playlist name.").completer = artist_completer
    p_roman.add_argument("-p", "--playlist", action="store_true",
                         help="Target a playlist instead of an artist.")
    p_roman.add_argument("--dry-run", action="store_true",
                         help="Preview which .lrc files would change.")
    p_roman.add_argument("--backup", action="store_true",
                         help="Write .lrc.bak before overwriting (first run only per file).")
    p_roman.add_argument(
        "--method",
        choices=("rules", "ai"),
        default="rules",
        help="rules=Aksharamukha/indic (offline); ai=Gemma via GEMINI_API_KEY (default: rules).",
    )
    p_roman.add_argument(
        "--no-informal-hindi",
        action="store_true",
        help="Disable informal Hindi tweaks when using --method rules.",
    )
    grp_roman = p_roman.add_mutually_exclusive_group(required=True)
    grp_roman.add_argument("--all", action="store_true",
                           help="Romanize .lrc for all tracks in the collection.")
    grp_roman.add_argument("--track", nargs="+", metavar="TITLE",
                           help="Romanize tracks whose title/query contains any TITLE.")
    p_roman.add_argument("--threads", type=int, default=3, metavar="N",
                         help="Parallel workers for --method rules (default: 3). Ignored for ai.")
    p_roman.set_defaults(func=cmd_romanize_lrc)

    # romanize-embed (library-wide AI + lyrics-only embed)
    p_remb = subparsers.add_parser(
        "romanize-embed",
        help="Scan all .lrc under MUSIC_DIR; AI romanize non-Latin; embed lyrics tag only.",
    )
    p_remb.add_argument(
        "--music-dir",
        metavar="PATH",
        help="Root to scan (default: MUSIC_DIR from config / .env).",
    )
    p_remb.add_argument("--dry-run", action="store_true",
                        help="List matching files only; no API calls or writes.")
    p_remb.add_argument("--backup", action="store_true",
                        help="Write .lrc.bak before overwriting (once per file).")
    p_remb.add_argument("--workers", type=int, default=2, metavar="N",
                        help="Concurrent Gemma requests (default: 2; mind free-tier RPM).")
    p_remb.add_argument("--limit", type=int, metavar="N",
                        help="Process at most N files (for testing).")
    p_remb.add_argument(
        "--min-indic-percent",
        type=float,
        default=20.0,
        metavar="PCT",
        help="Only process files where more than PCT%% of letters are Indic script (default: 20).",
    )
    p_remb.add_argument("--model", default=None,
                        help="Gemini model id (default: gemma-4-31b-it).")
    p_remb.set_defaults(func=cmd_romanize_embed)

    # export-m3u
    p_export = subparsers.add_parser(
        "export-m3u",
        help="Export a playlist to .m3u and unresolved track report.",
    )
    p_export.add_argument("artist", help="Playlist name.").completer = artist_completer
    p_export.add_argument(
        "--fail-on-missing",
        action="store_true",
        help="Exit non-zero if unresolved tracks exist.",
    )
    p_export.set_defaults(func=cmd_export_m3u)

    # cleanup-playlist-links
    p_cleanup = subparsers.add_parser(
        "cleanup-playlist-links",
        help="Remove playlist-local audio files after migrating to reference-only playlists.",
    )
    p_cleanup.add_argument("artist", help="Playlist name.").completer = artist_completer
    p_cleanup.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview deletions without writing changes.",
    )
    p_cleanup.set_defaults(func=cmd_cleanup_playlist_links)

    # pull-playlist (optional Spotify source → contract CSV)
    p_pull = subparsers.add_parser(
        "pull-playlist",
        help="Pull Spotify playlist into playlist/<name>/playlist.csv (optional module).",
    )
    p_pull.add_argument("name", help="Local playlist collection name.").completer = artist_completer
    p_pull.add_argument("--url", required=True, metavar="SPOTIFY_URL",
                        help="Spotify playlist URL or ID.")
    p_pull.add_argument(
        "--browser", required=True, metavar="BROWSER",
        help="Browser logged into Spotify (firefox, chrome, …).",
    ).completer = argcomplete.completers.ChoicesCompleter(
        ["chrome", "firefox", "brave", "edge", "opera", "vivaldi", "chromium"]
    )
    p_pull.add_argument(
        "--require-album",
        action="store_true",
        help="Fail if any track lacks album (do not silently accept embed fallback).",
    )
    p_pull.add_argument("--bootstrap", action="store_true",
                        help="Run bootstrap after writing playlist.csv.")
    p_pull.add_argument("--sync", action="store_true",
                        help="Run bootstrap then sync after writing playlist.csv.")
    p_pull.add_argument("--threads", type=int, default=3, metavar="N")
    p_pull.add_argument("--format", default="m4a", metavar="FMT")
    p_pull.add_argument("--cookies-from-browser", metavar="BROWSER",
                        help="Browser cookies for --sync only.")
    p_pull.set_defaults(func=cmd_pull_playlist)

    return parser


def run_cli(argv=None):
    import argcomplete
    from music_manager.database import init_db
    
    # Ensure database is initialized and migrated before running any command
    init_db()
    
    parser = build_parser()
    argcomplete.autocomplete(parser)
    args = parser.parse_args(argv)
    args.func(args)
