#!/usr/bin/env python3
"""
Administrative database cleanup (separate from music-manager).

Dry-run by default. Pass --apply to mutate. Never modifies schema (no DROP/ALTER).

Examples:
  python scripts/db_admin.py inspect
  python scripts/db_admin.py collections remove "Lana Del Rey" --artist
  python scripts/db_admin.py collections remove "Lana Del Rey" --artist --apply
  python scripts/db_admin.py duplicates resolve chill --keep-playlist --apply
  python scripts/db_admin.py prune-empty --apply
  python scripts/db_admin.py --apply prune-empty
"""

from __future__ import annotations

import argparse
import sys


def _print_plan_and_result(plan, result, *, applied_flag: bool) -> int:
    print(plan.format_text())
    print()
    print(result["message"])
    if not applied_flag and plan.steps:
        print("(Re-run with --apply at the end, e.g. … prune-empty --apply)")
    return 0


def cmd_inspect(_args: argparse.Namespace) -> int:
    from music_manager.admin_db import inspect

    print(inspect().format_text())
    return 0


def cmd_collection_list(_args: argparse.Namespace) -> int:
    from music_manager.admin_db import inspect

    report = inspect()
    for c in report.collections:
        kind = "playlist" if c.is_playlist else "artist"
        print(f"{c.id}\t{kind}\t{c.name}\ttracks={c.total}")
    return 0


def cmd_collection_remove(args: argparse.Namespace) -> int:
    from music_manager.admin_db import AdminDbError, DependencyError, remove_collection

    try:
        is_playlist = bool(getattr(args, "playlist", False))
        plan, result = remove_collection(
            args.name,
            is_playlist=is_playlist,
            cascade_tracks=args.cascade_tracks,
            apply=args.apply,
        )
    except (AdminDbError, DependencyError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return _print_plan_and_result(plan, result, applied_flag=args.apply)


def cmd_tracks_remove(args: argparse.Namespace) -> int:
    from music_manager.admin_db import AdminDbError, remove_tracks, remove_tracks_filtered

    try:
        if args.ids:
            ids = [int(x.strip()) for x in args.ids.split(",") if x.strip()]
            plan, result = remove_tracks(ids, apply=args.apply)
        else:
            if not args.name:
                print("Error: --name required unless --ids is set.", file=sys.stderr)
                return 1
            if args.artist and args.playlist:
                print("Error: use only one of --artist or --playlist.", file=sys.stderr)
                return 1
            if not args.artist and not args.playlist:
                print("Error: --artist or --playlist required with --name.", file=sys.stderr)
                return 1
            plan, result = remove_tracks_filtered(
                args.name,
                is_playlist=bool(args.playlist),
                status=args.status,
                apply=args.apply,
            )
    except (AdminDbError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return _print_plan_and_result(plan, result, applied_flag=args.apply)


def cmd_duplicates_list(_args: argparse.Namespace) -> int:
    from music_manager.admin_db import inspect

    report = inspect()
    if not report.duplicate_names:
        print("No duplicate collection names.")
        return 0
    for name, group in sorted(report.duplicate_names.items()):
        print(f"{name!r}:")
        for c in group:
            kind = "playlist" if c.is_playlist else "artist"
            print(f"  id={c.id}  {kind}  tracks={c.total}")
    return 0


def cmd_duplicates_resolve(args: argparse.Namespace) -> int:
    from music_manager.admin_db import AdminDbError, resolve_duplicate_name

    keep_id = args.keep_id
    keep_playlist = None
    if args.keep_artist:
        keep_playlist = False
    elif args.keep_playlist:
        keep_playlist = True
    try:
        plan, result = resolve_duplicate_name(
            args.name,
            keep_id=keep_id,
            keep_playlist=keep_playlist,
            cascade_tracks=args.cascade_tracks,
            apply=args.apply,
        )
    except AdminDbError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return _print_plan_and_result(plan, result, applied_flag=args.apply)


def cmd_prune_empty(args: argparse.Namespace) -> int:
    from music_manager.admin_db import prune_empty

    plan, result = prune_empty(apply=args.apply)
    return _print_plan_and_result(plan, result, applied_flag=args.apply)


def _apply_parent() -> argparse.ArgumentParser:
    """Shared --apply flag (attached to root and mutating subcommands)."""
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument(
        "--apply",
        action="store_true",
        help="Execute planned mutations (default is dry-run only).",
    )
    return p


def build_parser() -> argparse.ArgumentParser:
    apply_flags = _apply_parent()
    parser = argparse.ArgumentParser(
        description="Music Manager — administrative DB cleanup (dry-run by default).",
        parents=[apply_flags],
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("inspect", help="Full database inspection report.").set_defaults(
        func=cmd_inspect
    )

    p_list = sub.add_parser("collections", help="Collection subcommands.")
    coll_sub = p_list.add_subparsers(dest="coll_cmd", required=True)
    coll_sub.add_parser("list", help="Tab-separated collection list.").set_defaults(
        func=cmd_collection_list
    )
    p_rem = coll_sub.add_parser(
        "remove",
        help="Remove a collection row (tracks first).",
        parents=[apply_flags],
    )
    p_rem.add_argument("name", help="Collection display name.")
    kind = p_rem.add_mutually_exclusive_group(required=True)
    kind.add_argument("--artist", action="store_true", help="Target artist (is_playlist=0).")
    kind.add_argument("--playlist", action="store_true", help="Target playlist (is_playlist=1).")
    p_rem.add_argument(
        "--cascade-tracks",
        action="store_true",
        help="Delete all tracks for this collection before removing it.",
    )
    p_rem.set_defaults(func=cmd_collection_remove)

    p_tr = sub.add_parser("tracks", help="Track row subcommands.")
    tr_sub = p_tr.add_subparsers(dest="tr_cmd", required=True)
    p_tr_rem = tr_sub.add_parser(
        "remove",
        help="Delete track rows from DB only.",
        parents=[apply_flags],
    )
    p_tr_rem.add_argument("--ids", metavar="ID,ID,…", help="Comma-separated track ids.")
    p_tr_rem.add_argument("--name", help="Collection name (with --artist or --playlist).")
    p_tr_rem.add_argument("--artist", action="store_true")
    p_tr_rem.add_argument("--playlist", action="store_true")
    p_tr_rem.add_argument(
        "--status",
        choices=("pending", "completed", "failed"),
        help="Only delete tracks with this status.",
    )
    p_tr_rem.set_defaults(func=cmd_tracks_remove)

    p_dup = sub.add_parser("duplicates", help="Duplicate collection name handling.")
    dup_sub = p_dup.add_subparsers(dest="dup_cmd", required=True)
    dup_sub.add_parser("list", help="List duplicate names.").set_defaults(
        func=cmd_duplicates_list
    )
    p_res = dup_sub.add_parser(
        "resolve",
        help="Remove duplicate rows; keep one.",
        parents=[apply_flags],
    )
    p_res.add_argument("name", help="Duplicated collection name.")
    keep = p_res.add_mutually_exclusive_group(required=True)
    keep.add_argument("--keep-id", type=int, metavar="ID")
    keep.add_argument("--keep-artist", action="store_true")
    keep.add_argument("--keep-playlist", action="store_true")
    p_res.add_argument(
        "--cascade-tracks",
        action="store_true",
        help="Allow deleting non-empty duplicate collections.",
    )
    p_res.set_defaults(func=cmd_duplicates_resolve)

    sub.add_parser(
        "prune-empty",
        help="Remove all collections with zero tracks.",
        parents=[apply_flags],
    ).set_defaults(func=cmd_prune_empty)

    return parser


def main(argv: list[str] | None = None) -> int:
    from music_manager.database import init_db

    init_db()
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    # collection remove sets playlist on args from --playlist flag
    sys.exit(main())
