import asyncio
from pathlib import Path

import asyncpg

from app.journeyguard.config import settings


def _asyncpg_dsn(sqlalchemy_url: str) -> str:
    return sqlalchemy_url.replace("postgresql+asyncpg://", "postgresql://")


async def run_seed() -> None:
    sql_path = Path(__file__).resolve().parents[2] / "seed" / "jg_seed.sql"
    sql_text = sql_path.read_text(encoding="utf-8")
    conn = await asyncpg.connect(_asyncpg_dsn(settings.ADMIN_DATABASE_URL))
    try:
        for stmt in [s.strip() for s in sql_text.split(";") if s.strip()]:
            await conn.execute(stmt)
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(run_seed())
    print("Mock hospital & synthetic demo seed applied.")
