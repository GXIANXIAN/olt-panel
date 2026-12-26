from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.security import (
    hash_password,
    password_strength_error,
)
from app.core.timeutils import utc_now
from app.models import Device, User
from app.services.onu_writes import RW_COMMUNITY_SETTING, OnuWriteError, set_rw_community
from app.services.settings import set_setting


def _read_password(password_stdin: bool, *, confirm: bool = True) -> str:
    if password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("Password: ")
        if confirm:
            again = getpass.getpass("Repeat password: ")
            if password != again:
                raise SystemExit("passwords do not match")
    error = password_strength_error(password)
    if error:
        raise SystemExit(f"weak password: {error}")
    return password


def _init_admin(args: argparse.Namespace) -> int:
    settings = get_settings()
    settings.ensure_directories()
    username = args.username.strip()
    if not username:
        raise SystemExit("username cannot be empty")
    with SessionLocal() as db:
        if db.scalar(select(User).where(User.username == username)) is not None:
            raise SystemExit(f"user already exists: {username}")
        password = _read_password(args.password_stdin)
        user = User(
            username=username,
            password_hash=hash_password(password),
            role="admin",
            disabled=False,
        )
        db.add(user)
        db.commit()
        print(f"initial admin created: {username} (id={user.id})")
    return 0


def _set_password(args: argparse.Namespace) -> int:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == args.username.strip()))
        if user is None:
            raise SystemExit(f"user not found: {args.username}")
        password = _read_password(args.password_stdin)
        user.password_hash = hash_password(password)
        user.updated_at = utc_now()
        db.commit()
        print(f"password updated for {user.username}")
    return 0


def _list_users(_args: argparse.Namespace) -> int:
    with SessionLocal() as db:
        users = db.scalars(select(User).order_by(User.id)).all()
        for user in users:
            state = "disabled" if user.disabled else "active"
            print(f"{user.id}\t{user.username}\t{user.role}\t{state}")
    return 0


def _show_device(_args: argparse.Namespace) -> int:
    with SessionLocal() as db:
        device = db.scalar(select(Device).order_by(Device.id).limit(1))
        if device is None:
            print("no device configured")
            return 1
        print(
            f"device id={device.id} name={device.name} mode={device.mode} "
            f"host={device.host} port={device.snmp_port} status={device.status} "
            f"last_poll_at={device.last_poll_at} last_success_at={device.last_success_at}"
        )
    return 0


def _set_rw_community(args: argparse.Namespace) -> int:
    value = (
        sys.stdin.readline().rstrip("\r\n")
        if args.community_stdin
        else getpass.getpass("Read-write community: ")
    )
    with SessionLocal() as db:
        try:
            set_rw_community(db, value)
        except OnuWriteError as exc:
            raise SystemExit(str(exc)) from None
        print("read-write community configured (encrypted; not displayed)")
    return 0


def _clear_rw_community(_args: argparse.Namespace) -> int:
    with SessionLocal() as db:
        set_setting(db, RW_COMMUNITY_SETTING, "")
        print("read-write community cleared; writes remain blocked until reconfigured")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="OLT panel CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init-admin", help="create the initial administrator")
    init.add_argument("--username", default="admin")
    init.add_argument(
        "--password-stdin",
        action="store_true",
        help="read password from stdin instead of prompting (for automation)",
    )
    init.set_defaults(func=_init_admin)

    reset = sub.add_parser("set-password", help="change a user's password")
    reset.add_argument("--username", default="admin")
    reset.add_argument("--password-stdin", action="store_true")
    reset.set_defaults(func=_set_password)

    users = sub.add_parser("list-users", help="list users")
    users.set_defaults(func=_list_users)

    device = sub.add_parser("show-device", help="show the seeded device")
    device.set_defaults(func=_show_device)

    rw = sub.add_parser(
        "set-rw-community", help="store the independent SNMP read-write community (encrypted)"
    )
    rw.add_argument(
        "--community-stdin",
        action="store_true",
        help="read community from stdin instead of prompting",
    )
    rw.set_defaults(func=_set_rw_community)
    clear_rw = sub.add_parser(
        "clear-rw-community", help="remove the stored read-write community (blocks writes)"
    )
    clear_rw.set_defaults(func=_clear_rw_community)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
