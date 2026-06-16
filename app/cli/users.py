import argparse
import asyncio
import getpass
from datetime import UTC, datetime

from app.db.session import SessionLocal
from app.models.auth import User
from app.repositories.auth import AbstractAuthRepository, SqlAlchemyAuthRepository
from app.services.auth_security import hash_password, normalize_username

PASSWORD_MISMATCH_ERROR = "Passwords do not match"  # noqa: S105
USER_EXISTS_ERROR = "User already exists"
USER_NOT_FOUND_ERROR = "User not found"


def read_password() -> str:
    password = getpass.getpass("Password: ")
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        raise ValueError(PASSWORD_MISMATCH_ERROR)
    return password


def reset_lockout(user: User) -> None:
    user.failed_login_attempts = 0
    user.lockout_count = 0
    user.locked_until = None


async def create_user(repository: AbstractAuthRepository, username: str) -> None:
    if await repository.get_user(username) is not None:
        raise ValueError(USER_EXISTS_ERROR)
    await repository.add_user(User(username=username, password_hash=hash_password(read_password())))


async def update_user(repository: AbstractAuthRepository, user: User, command: str) -> None:
    now = datetime.now(UTC)
    if command == "set-password":
        user.password_hash = hash_password(read_password())
        reset_lockout(user)
        await repository.save_user(user)
        await repository.revoke_user_sessions(user.id, now)
    elif command == "disable":
        user.is_active = False
        await repository.save_user(user)
        await repository.revoke_user_sessions(user.id, now)
    elif command == "enable":
        user.is_active = True
        await repository.save_user(user)
    elif command == "unlock":
        reset_lockout(user)
        await repository.save_user(user)
    elif command == "revoke-sessions":
        await repository.revoke_user_sessions(user.id, now)


async def run_command(args: argparse.Namespace) -> None:
    async with SessionLocal() as db:
        repository = SqlAlchemyAuthRepository(db)
        if args.command == "list":
            for user in await repository.list_users():
                print(f"{user.username}\t{'active' if user.is_active else 'disabled'}")  # noqa: T201
            return

        username = normalize_username(args.username)
        if args.command == "create":
            await create_user(repository, username)
            return
        user = await repository.get_user(username)
        if user is None:
            raise ValueError(USER_NOT_FOUND_ERROR)
        await update_user(repository, user, args.command)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage Diplome API users")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("list")
    for command in ("create", "set-password", "disable", "enable", "unlock", "revoke-sessions"):
        subparser = subparsers.add_parser(command)
        subparser.add_argument("username")
    return parser


def main() -> None:
    asyncio.run(run_command(build_parser().parse_args()))


if __name__ == "__main__":
    main()
