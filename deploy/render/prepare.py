"""Turns Render's settings into the app's and gets the database's roles ready. Runs on every start, before migrations.

Render gives one connection string for the database owner (RENDER_DATABASE_URL). The app also connects as two
least-privilege roles, jg_app and jg_sim. They are created (or their passwords reset) here with the passwords Render
generated (JG_APP_DB_PASSWORD, JG_SIM_DB_PASSWORD), so the first migration finds them and never uses its local
default password. Prints shell exports for start.sh; nothing secret is written to the log.
"""

import asyncio
import os
import shlex
import sys
from urllib.parse import quote, urlsplit

import asyncpg

ROLES = {"jg_app": "JG_APP_DB_PASSWORD", "jg_sim": "JG_SIM_DB_PASSWORD"}


def database_urls(owner_url: str) -> dict[str, str]:
    parts = urlsplit(owner_url)
    where = f"{parts.hostname}:{parts.port or 5432}/{parts.path.lstrip('/')}"

    def url(user: str, password: str) -> str:
        return f"postgresql+asyncpg://{quote(user, safe='')}:{quote(password, safe='')}@{where}"

    return {
        "ADMIN_DATABASE_URL": url(parts.username or "", parts.password or ""),
        "DATABASE_URL": url("jg_app", os.environ[ROLES["jg_app"]]),
        "SIM_DATABASE_URL": url("jg_sim", os.environ[ROLES["jg_sim"]]),
    }


async def ensure_roles(owner_url: str) -> None:
    conn = await asyncpg.connect(owner_url)
    try:
        for role, env in ROLES.items():
            password = os.environ[env].replace("'", "''")
            verb = "ALTER" if await conn.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", role) else "CREATE"
            await conn.execute(f"{verb} ROLE {role} WITH LOGIN PASSWORD '{password}'")
    except asyncpg.InsufficientPrivilegeError as exc:
        sys.exit(f"The database user may not create roles ({exc.__class__.__name__}); jg_app and jg_sim are needed.")
    finally:
        await conn.close()


def main() -> None:
    owner_url = os.environ["RENDER_DATABASE_URL"]
    asyncio.run(ensure_roles(owner_url))
    for key, value in database_urls(owner_url).items():
        print(f"export {key}={shlex.quote(value)}")


if __name__ == "__main__":
    main()
