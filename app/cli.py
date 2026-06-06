"""Command line interface for running and administering Family Vault."""

from __future__ import annotations

import argparse
import getpass
import secrets
import sys

from .config import get_settings
from .database import Database


def _get_db() -> Database:
    return Database(get_settings().db_path)


def _prompt_password(provided: str | None) -> str:
    if provided:
        return provided
    first = getpass.getpass("Password: ")
    second = getpass.getpass("Confirm password: ")
    if first != second:
        print("Passwords do not match.", file=sys.stderr)
        raise SystemExit(1)
    return first


def cmd_run(args: argparse.Namespace) -> None:
    import uvicorn

    settings = get_settings()
    db = Database(settings.db_path)
    # Bootstrap a first admin so a fresh install is immediately usable.
    if db.count_users() == 0:
        password = secrets.token_urlsafe(9)
        db.create_user("admin", "Administrator", password, is_admin=True)
        (settings.users_root / "admin").mkdir(parents=True, exist_ok=True)
        print("=" * 60)
        print("No members found. Created an initial admin account:")
        print("  username: admin")
        print(f"  password: {password}")
        print("Sign in and change it / add family members under 'Members'.")
        print("=" * 60)
    db.close()

    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


def cmd_create_user(args: argparse.Namespace) -> None:
    db = _get_db()
    settings = get_settings()
    password = _prompt_password(args.password)
    try:
        user = db.create_user(
            args.username, args.display_name or "", password, is_admin=args.admin
        )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    (settings.users_root / user.username).mkdir(parents=True, exist_ok=True)
    role = "admin" if user.is_admin else "member"
    print(f"Created {role} '{user.username}'.")


def cmd_list_users(args: argparse.Namespace) -> None:
    db = _get_db()
    users = db.list_users()
    if not users:
        print("No members yet.")
        return
    for user in users:
        tag = " (admin)" if user.is_admin else ""
        print(f"{user.username}{tag} - {user.display_name}")


def cmd_reset_password(args: argparse.Namespace) -> None:
    db = _get_db()
    user = db.get_user_by_username(args.username)
    if user is None:
        print(f"No such user: {args.username}", file=sys.stderr)
        raise SystemExit(1)
    password = _prompt_password(args.password)
    db.set_password(user.id, password)
    print(f"Password updated for '{user.username}'.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="familyvault", description="Family Vault admin tools")
    sub = parser.add_subparsers(dest="command")

    run = sub.add_parser("run", help="Start the web server")
    run.add_argument("--host", default="0.0.0.0")
    run.add_argument("--port", type=int, default=8000)
    run.add_argument("--reload", action="store_true", help="Auto-reload (development)")
    run.set_defaults(func=cmd_run)

    create = sub.add_parser("create-user", help="Create a family member")
    create.add_argument("username")
    create.add_argument("--display-name", default="")
    create.add_argument("--password", default=None, help="Set non-interactively")
    create.add_argument("--admin", action="store_true", help="Grant admin rights")
    create.set_defaults(func=cmd_create_user)

    list_cmd = sub.add_parser("list-users", help="List family members")
    list_cmd.set_defaults(func=cmd_list_users)

    reset = sub.add_parser("reset-password", help="Reset a member's password")
    reset.add_argument("username")
    reset.add_argument("--password", default=None, help="Set non-interactively")
    reset.set_defaults(func=cmd_reset_password)

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        # Default to running the server when no subcommand is given.
        args = parser.parse_args(["run"])
    args.func(args)


if __name__ == "__main__":
    main()
