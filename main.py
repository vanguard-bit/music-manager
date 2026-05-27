"""
main.py
=======
Entrypoint for Music Manager.

Dispatch table
--------------
  python main.py tui               → open the interactive TUI dashboard
  python main.py <cli-args>        → run the CLI subcommand (sync/status/list/bootstrap)
  python main.py                   → show help

Examples
--------
  python main.py tui
  python main.py sync "Sabrina Carpenter" --threads 4
  python main.py status "Sabrina Carpenter" --show-failed
  python main.py list
  python main.py bootstrap "Taylor Swift"
"""
import sys


def main():
    from music_manager.database import init_db
    init_db()

    # Route 'tui' to the interactive dashboard
    if len(sys.argv) >= 2 and sys.argv[1].lower() == "tui":
        from music_manager.tui import run_tui
        run_tui()
        return

    # Everything else goes through the CLI argument parser
    from music_manager.cli import run_cli
    run_cli()


if __name__ == "__main__":
    main()
