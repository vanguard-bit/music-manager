"""
music_manager/cli.py
====================
Argument-parser CLI frontend for Music Manager.

Subcommands
-----------
  sync    <artist>     Download/sync all pending tracks for an artist.
  status  <artist>     Show a summary of track statuses for an artist.
  list                 List all artists stored in the database.
  bootstrap <artist>   Scan disk and seed the database without downloading.
"""
import argparse
import sys
from rich.console import Console
from rich.table import Table
from rich import box

console = Console()


# ---------------------------------------------------------------------------
# Subcommand handlers
# ---------------------------------------------------------------------------

def cmd_sync(args):
    """Download all pending tracks for an artist."""
    from music_manager.downloader import run_yt_download

    artist = args.artist
    threads = args.threads
    audio_format = args.format
    browser = args.cookies_from_browser or None

    console.print(
        f"\n[bold cyan]Syncing[/bold cyan] artist: [bold]{artist}[/bold]  "
        f"(threads={threads}, format={audio_format})\n"
    )
    success = run_yt_download(
        artist,
        cookies_from_browser=browser,
        audio_format=audio_format,
        threads=threads,
    )
    if success:
        console.print(f"\n[bold green]✓ Sync complete for '{artist}'.[/bold green]")
    else:
        console.print(f"\n[bold red]✗ Sync encountered errors for '{artist}'.[/bold red]")
        sys.exit(1)


def cmd_bootstrap(args):
    """Scan disk and seed the database without downloading."""
    from music_manager.database import bootstrap_artist

    artist = args.artist
    console.print(f"\n[bold cyan]Bootstrapping[/bold cyan] artist: [bold]{artist}[/bold]…")
    bootstrap_artist(artist)
    console.print(f"[bold green]✓ Bootstrap complete for '{artist}'.[/bold green]")


def cmd_status(args):
    """Show track statuses for an artist."""
    from music_manager.database import get_db_connection

    artist = args.artist

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM artists WHERE name = ?", (artist,))
        row = cursor.fetchone()
        if not row:
            console.print(f"[yellow]Artist '{artist}' not found in the database.[/yellow]")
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
        title=f"Track Status — {artist}",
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

    for r in rows:
        status = r["status"]
        cnt = r["cnt"]
        pct = f"{cnt / total * 100:.1f}%" if total else "—"
        color = status_colors.get(status, "white")
        table.add_row(f"[{color}]{status}[/{color}]", str(cnt), pct)

    table.add_section()
    table.add_row("[bold]Total[/bold]", f"[bold]{total}[/bold]", "100%")

    console.print()
    console.print(table)
    console.print()

    if args.show_failed:
        cursor2 = None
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


def cmd_list(args):
    """List all artists in the database."""
    from music_manager.database import get_db_connection

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT a.name,
                   COUNT(t.id) AS total,
                   SUM(CASE WHEN t.status = 'completed' THEN 1 ELSE 0 END) AS completed,
                   SUM(CASE WHEN t.status = 'pending'   THEN 1 ELSE 0 END) AS pending,
                   SUM(CASE WHEN t.status = 'failed'    THEN 1 ELSE 0 END) AS failed
            FROM artists a
            LEFT JOIN tracks t ON t.artist_id = a.id
            GROUP BY a.id
            ORDER BY a.name COLLATE NOCASE
            """
        )
        artists = cursor.fetchall()

    if not artists:
        console.print("[yellow]No artists found in the database.[/yellow]")
        console.print("Run [bold]sync <artist>[/bold] to get started.")
        return

    table = Table(
        title="Music Manager — Artists",
        box=box.ROUNDED,
        header_style="bold magenta",
        show_lines=False,
    )
    table.add_column("Artist", style="cyan", ratio=3)
    table.add_column("Total",     justify="right")
    table.add_column("✓ Done",    justify="right", style="green")
    table.add_column("⏳ Pending", justify="right", style="yellow")
    table.add_column("✗ Failed",  justify="right", style="red")

    for a in artists:
        table.add_row(
            a["name"],
            str(a["total"] or 0),
            str(a["completed"] or 0),
            str(a["pending"] or 0),
            str(a["failed"] or 0),
        )

    console.print()
    console.print(table)
    console.print()


# ---------------------------------------------------------------------------
# Parser construction
# ---------------------------------------------------------------------------

def build_parser():
    parser = argparse.ArgumentParser(
        prog="music-manager",
        description="Music Manager — download, sync, and manage your music library.",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")
    subparsers.required = True

    # sync
    p_sync = subparsers.add_parser("sync", help="Download/sync all pending tracks for an artist.")
    p_sync.add_argument("artist", help="Artist name (must match folder name in MUSIC_DIR).")
    p_sync.add_argument("--threads", type=int, default=3, metavar="N",
                        help="Number of concurrent download threads (default: 3).")
    p_sync.add_argument("--format", default="m4a", metavar="FMT",
                        help="Output audio format (default: m4a).")
    p_sync.add_argument("--cookies-from-browser", metavar="BROWSER",
                        help="Pass browser name to use its cookies (e.g. chrome, firefox).")
    p_sync.set_defaults(func=cmd_sync)

    # bootstrap
    p_boot = subparsers.add_parser(
        "bootstrap",
        help="Scan disk and seed the database without downloading.",
    )
    p_boot.add_argument("artist", help="Artist name.")
    p_boot.set_defaults(func=cmd_bootstrap)

    # status
    p_status = subparsers.add_parser("status", help="Show track statuses for an artist.")
    p_status.add_argument("artist", help="Artist name.")
    p_status.add_argument("--show-failed", action="store_true",
                          help="Print details of all failed tracks.")
    p_status.set_defaults(func=cmd_status)

    # list
    p_list = subparsers.add_parser("list", help="List all artists in the database.")
    p_list.set_defaults(func=cmd_list)

    return parser


def run_cli(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)
