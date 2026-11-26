"""Create the first AgencyOS staff account (and its agency) on a new server.

    python -m chat_service.accounts bootstrap --email you@agencyos.com --name "Your Name" --agency "AgencyOS"

Prints a first password once; it must be changed at the first sign-in. Running it again for the same email keeps the
account and, with --reset-password, gives it a new first password. An agency created from a test site's invite-link
organisation name keeps that organisation's data (same ID).
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from chat_service.accounts.passwords import hash_password, temporary_password
from chat_service.accounts.store import AccountError, AccountStore, NotFound


async def bootstrap(args: argparse.Namespace) -> int:
    from sqlalchemy import update

    from chat_service.config import get_settings
    from chat_service.crypto import FieldCipher
    from chat_service.db import create_engine
    from chat_service.db.schema import auth_users
    from chat_service.engine.store import OrgSettingsStore
    from chat_service.invites import org_id_for

    settings = get_settings()
    engine = create_engine(settings.database_url)
    try:
        accounts = AccountStore(engine, FieldCipher(settings.data_encryption_keys))
        org_id = org_id_for(args.agency)
        try:
            org = await accounts.get_org(org_id)
        except NotFound:
            org = await accounts.create_org(args.agency, org_id)
        await OrgSettingsStore(engine).upsert(org_id, chat_enabled=True)
        user = await accounts.user_by_email(args.email)
        temp = None
        if user is None:
            temp = temporary_password()
            user = await accounts.create_user(
                args.email, args.name, hash_password(temp), password_allowed=True, must_change_password=True,
                is_staff=True,
            )  # fmt: skip
        else:
            async with engine.begin() as conn:
                await conn.execute(update(auth_users).where(auth_users.c.user_id == user.user_id).values(is_staff=True))
            if args.reset_password:
                temp = temporary_password()
                await accounts.set_password(user.user_id, hash_password(temp), must_change=True, allowed=True)
                await accounts.end_all_sessions(user.user_id)
        await accounts.set_member(org_id, user.user_id, status="active", role="org_admin")
        print(f"Staff account: {user.email} · agency: {org['name']} (join code {org['join_code']})")
        if temp:
            print(f"First password (shown once, change it when you sign in): {temp}")
        return 0
    except AccountError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        await engine.dispose()


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m chat_service.accounts")
    sub = ap.add_subparsers(dest="command", required=True)
    b = sub.add_parser("bootstrap", help="create the first staff account and its agency")
    b.add_argument("--email", required=True)
    b.add_argument("--name", required=True)
    b.add_argument("--agency", default="AgencyOS")
    b.add_argument("--reset-password", action="store_true")
    args = ap.parse_args()
    sys.exit(asyncio.run(bootstrap(args)))


if __name__ == "__main__":
    main()
