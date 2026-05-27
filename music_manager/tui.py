"""
music_manager/tui.py
====================
Interactive Rich TUI dashboard for Music Manager.

Presents a terminal UI that lets the user:
  • Browse all artists and playlists in the database with their stats.
  • Select an artist/playlist to view/manage their tracks.
  • Trigger a sync (download) for any artist/playlist.

Usage:
    python main.py tui               # via main.py
    from music_manager.tui import run_tui; run_tui()   # programmatic
"""
import os
from datetime import datetime

from rich import box
from rich.align import Align
from rich.console import Console, Group
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table
from rich.text import Text

console = Console()

# ─────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────

APP_TITLE = "[bold cyan]♪ Music Manager[/bold cyan]"


def _header() -> Panel:
    now = datetime.now().strftime("%Y-%m-%d  %H:%M:%S")
    header_text = Text.from_markup(
        f"{APP_TITLE}   [dim]|   {now}[/dim]",
        justify="center",
    )
    return Panel(header_text, box=box.HEAVY, style="on grey7", padding=(0, 2))


def _track_table(tracks: list[dict]) -> Table:
    """Render the track detail table for a selected collection."""
    table = Table(
        box=box.SIMPLE_HEAVY,
        header_style="bold magenta",
        show_lines=False,
        expand=True,
    )
    table.add_column("#",        style="dim",    width=5,   justify="right")
    table.add_column("Track",    style="white",  ratio=4)
    table.add_column("Status",                   width=11,  justify="center")
    table.add_column("File",     style="dim",    ratio=3)

    status_style = {
        "completed": "bold green",
        "pending":   "bold yellow",
        "failed":    "bold red",
    }

    for i, t in enumerate(tracks, 1):
        status  = t.get("status", "pending")
        color   = status_style.get(status, "white")
        file_p  = t.get("file_path") or "—"
        file_p  = os.path.basename(file_p) if file_p != "—" else "—"
        table.add_row(
            str(i),
            t.get("title") or t.get("query", ""),
            f"[{color}]{status}[/{color}]",
            file_p,
        )
    return table


# ─────────────────────────────────────────────────────────────
# DB queries
# ─────────────────────────────────────────────────────────────

def _fetch_artists() -> list[dict]:
    from music_manager.database import get_all_artist_stats
    return get_all_artist_stats()


def _fetch_tracks(name: str, is_playlist: bool = False) -> list[dict]:
    from music_manager.database import get_db_connection
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM artists WHERE name = ? AND is_playlist = ?", (name, 1 if is_playlist else 0))
        row = cursor.fetchone()
        if not row:
            return []
        cursor.execute(
            "SELECT id, query, title, status, file_path FROM tracks WHERE artist_id = ? ORDER BY id",
            (row["id"],),
        )
        return [dict(r) for r in cursor.fetchall()]


# ─────────────────────────────────────────────────────────────
# Screens
# ─────────────────────────────────────────────────────────────

def _screen_artist_list() -> tuple[str, bool] | None:
    """
    Display collections (artists and playlists). Returns (name, is_playlist) or None (quit).
    """
    collections = _fetch_artists()

    if not collections:
        console.print()
        console.print(Panel(
            "[yellow]No artists or playlists found in the database.[/yellow]\n\n"
            "Use [bold]sync <artist>[/bold] or [bold]sync -p <playlist>[/bold] from the CLI to get started, or\n"
            "enter a name below to bootstrap.",
            title="♪ Music Manager — Overview",
            border_style="yellow",
            padding=(1, 4),
        ))
        console.print()
        answer = Prompt.ask(
            "[cyan]Enter name to bootstrap[/cyan] (or [bold]q[/bold] to quit)",
            default="q",
        )
        if answer.strip().lower() in ("q", ""):
            return None
        
        name = answer.strip()
        is_pl_ans = Prompt.ask("[cyan]Is this a playlist?[/cyan] (y/n)", choices=["y", "n"], default="n")
        is_playlist = (is_pl_ans == "y")
        
        from music_manager.database import bootstrap_collection
        console.print(f"\n[dim]Bootstrapping '{name}'…[/dim]")
        bootstrap_collection(name, is_playlist=is_playlist)
        return name, is_playlist

    artists = [c for c in collections if not c.get("is_playlist")]
    playlists = [c for c in collections if c.get("is_playlist")]

    index_map = {}
    current_index = 1

    console.print()
    console.print(_header())
    console.print()

    if artists:
        table_artists = Table(
            box=box.SIMPLE_HEAVY,
            header_style="bold magenta",
            show_lines=False,
            expand=True,
        )
        table_artists.add_column("#",         style="dim",    width=4,  justify="right")
        table_artists.add_column("Artist",    style="cyan",   ratio=4)
        table_artists.add_column("Total",                     width=7,  justify="right")
        table_artists.add_column("✓ Done",    style="green",  width=8,  justify="right")
        table_artists.add_column("⏳ Pending", style="yellow", width=9,  justify="right")
        table_artists.add_column("✗ Failed",  style="red",    width=9,  justify="right")

        for a in artists:
            total     = a.get("total", 0)     or 0
            completed = a.get("completed", 0) or 0
            pending   = a.get("pending", 0)   or 0
            failed    = a.get("failed", 0)    or 0
            table_artists.add_row(
                str(current_index),
                a["name"],
                str(total),
                str(completed),
                str(pending),
                str(failed),
            )
            index_map[current_index] = (a["name"], False)
            current_index += 1

        console.print(Panel(
            table_artists,
            title="[bold magenta]Artists[/bold magenta]",
            border_style="magenta",
            padding=(0, 1),
        ))
        console.print()

    if playlists:
        table_playlists = Table(
            box=box.SIMPLE_HEAVY,
            header_style="bold cyan",
            show_lines=False,
            expand=True,
        )
        table_playlists.add_column("#",         style="dim",    width=4,  justify="right")
        table_playlists.add_column("Playlist",  style="cyan",   ratio=4)
        table_playlists.add_column("Total",                     width=7,  justify="right")
        table_playlists.add_column("✓ Done",    style="green",  width=8,  justify="right")
        table_playlists.add_column("⏳ Pending", style="yellow", width=9,  justify="right")
        table_playlists.add_column("✗ Failed",  style="red",    width=9,  justify="right")

        for p in playlists:
            total     = p.get("total", 0)     or 0
            completed = p.get("completed", 0) or 0
            pending   = p.get("pending", 0)   or 0
            failed    = p.get("failed", 0)    or 0
            table_playlists.add_row(
                str(current_index),
                p["name"],
                str(total),
                str(completed),
                str(pending),
                str(failed),
            )
            index_map[current_index] = (p["name"], True)
            current_index += 1

        console.print(Panel(
            table_playlists,
            title="[bold cyan]Playlists[/bold cyan]",
            border_style="cyan",
            padding=(0, 1),
        ))
        console.print()

    max_n = current_index - 1
    while True:
        answer = Prompt.ask(
            f"[cyan]Select collection[/cyan] [dim](1–{max_n})[/dim] or [bold]q[/bold] to quit",
            default="q",
        )
        answer = answer.strip()
        if answer.lower() == "q":
            return None
        try:
            idx = int(answer)
            if 1 <= idx <= max_n:
                return index_map[idx]
        except ValueError:
            pass
        console.print("[red]Invalid selection. Enter a number or 'q'.[/red]")


def _screen_collection_detail(name: str, is_playlist: bool = False) -> str:
    """
    Display collection detail. Returns:
      'sync'     → trigger sync for this collection
      'back'     → go back to list
      'quit'     → exit
    """
    tracks = _fetch_tracks(name, is_playlist=is_playlist)
    coll_type = "Playlist" if is_playlist else "Artist"

    console.print()
    console.print(_header())
    console.print()

    if not tracks:
        console.print(Panel(
            f"[yellow]No tracks for '{coll_type}: [bold]{name}[/bold]'.[/yellow]\n\n"
            "The collection exists in the database but has no tracks.\n"
            "Run [bold]sync[/bold] to download or [bold]bootstrap[/bold] to seed from disk.",
            border_style="yellow",
            padding=(1, 3),
        ))
    else:
        total     = len(tracks)
        completed = sum(1 for t in tracks if t["status"] == "completed")
        pending   = sum(1 for t in tracks if t["status"] == "pending")
        failed    = sum(1 for t in tracks if t["status"] == "failed")
        pct       = int(completed / total * 100) if total else 0

        summary = (
            f"[bold cyan]{coll_type}: {name}[/bold cyan]   "
            f"[green]{completed}✓[/green]  [yellow]{pending}⏳[/yellow]  [red]{failed}✗[/red]  "
            f"[dim]({pct}% complete)[/dim]"
        )
        console.print(Panel(
            Group(
                Align.center(Text.from_markup(summary)),
                Text(""),
                _track_table(tracks),
            ),
            title=f"[bold cyan]{coll_type} Track List[/bold cyan]",
            border_style="cyan",
            padding=(0, 1),
        ))

    console.print()
    console.print(
        "[dim]  [bold]s[/bold] sync   [bold]b[/bold] back   [bold]q[/bold] quit[/dim]\n"
    )

    while True:
        answer = Prompt.ask(
            "[cyan]Action[/cyan]",
            choices=["s", "b", "q"],
            default="b",
            show_choices=False,
        )
        if answer == "s":
            return "sync"
        if answer == "b":
            return "back"
        if answer == "q":
            return "quit"


def _screen_sync(name: str, is_playlist: bool = False) -> None:
    """
    Ask for thread count and run the sync with a live progress display.
    """
    console.print()
    threads_str = Prompt.ask(
        "[cyan]Concurrent download threads[/cyan]",
        default="3",
    )
    try:
        threads = max(1, int(threads_str))
    except ValueError:
        threads = 3

    coll_type = "playlist" if is_playlist else "artist"
    console.print()
    console.print(Panel(
        f"Syncing {coll_type} [bold cyan]{name}[/bold cyan] with [bold]{threads}[/bold] thread(s)…",
        border_style="cyan",
        padding=(0, 2),
    ))
    console.print()

    from music_manager.downloader import run_yt_download

    result_holder = {}
    try:
        result_holder["ok"] = run_yt_download(
            name,
            audio_format="m4a",
            threads=threads,
            is_playlist=is_playlist,
        )
    except Exception as exc:
        result_holder["error"] = str(exc)

    if result_holder.get("ok"):
        console.print(f"\n[bold green]✓ Sync complete for '{name}'.[/bold green]\n")
    elif "error" in result_holder:
        console.print(f"\n[bold red]✗ Sync failed:[/bold red] {result_holder['error']}\n")
    else:
        console.print(f"\n[bold red]✗ Sync encountered errors for '{name}'.[/bold red]\n")

    Prompt.ask("[dim]Press Enter to continue[/dim]", default="")


# ─────────────────────────────────────────────────────────────
# Dashboard Entry Point
# ─────────────────────────────────────────────────────────────

def run_tui() -> None:
    """
    Main TUI entry point — interactive artist/playlist browser with sync support.

    Calls init_db() so it can be used standalone (without going through main.py).
    """
    from music_manager.database import init_db
    init_db()

    console.print()
    console.print(Panel(
        Align.center(
            Text.from_markup(
                "[bold cyan]♪  Music Manager  ♪[/bold cyan]\n"
                "[dim]Interactive library dashboard[/dim]"
            )
        ),
        box=box.DOUBLE,
        style="on grey7",
        padding=(1, 8),
    ))

    current_collection: tuple[str, bool] | None = None

    try:
        while True:
            if current_collection is None:
                selected = _screen_artist_list()
                if selected is None:
                    break
                current_collection = selected
            else:
                name, is_playlist = current_collection
                action = _screen_collection_detail(name, is_playlist=is_playlist)
                if action == "sync":
                    _screen_sync(name, is_playlist=is_playlist)
                    current_collection = None  # refresh collection list after sync
                elif action == "back":
                    current_collection = None
                elif action == "quit":
                    break
    except KeyboardInterrupt:
        pass

    console.print("\n[dim]Goodbye! ♪[/dim]\n")
