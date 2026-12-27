import argparse
import asyncio
from uuid import UUID

from src.config import Settings
from src.database.pool import database_pool
from src.worker.repository import Repository


async def replay(job_id: UUID) -> bool:
    config = Settings()  # pyright: ignore[reportCallIssue]
    async with database_pool(config) as pool:
        return await Repository(pool, "operator-replay", config.lease_seconds).replay(job_id)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Authorize one new attempt for a failed Index job."
    )
    parser.add_argument("job_id", type=UUID)
    options = parser.parse_args()
    if asyncio.run(replay(options.job_id)):
        print("A new ingestion attempt was queued.")
        return 0
    print("The job is not an eligible failed ingestion.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
