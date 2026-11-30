
import asyncio
import os
from datetime import UTC, datetime
from pathlib import Path

from dotenv import load_dotenv
from gql import Client, gql
from gql.transport.httpx import HTTPXAsyncTransport

from goodreads_agent.hardcover_activities_models import (
    ActivityItem,
    Book,
    HardcoverActivityResponse,
)

load_dotenv()
ACTIVITY_PAGE_SIZE = 100


def _create_client() -> Client:
    api_key = os.getenv("HARDCOVER_APP_API_KEY")
    api_url = os.getenv("HARDCOVER_APP_API_URL")

    if not api_key:
        raise ValueError("HARDCOVER_APP_API_KEY is not set in the environment variables.")

    if not api_url:
        raise ValueError("HARDCOVER_APP_API_URL is not set in the environment variables.")

    transport = HTTPXAsyncTransport(
    url=api_url,
    headers={"Authorization": f"Bearer {api_key}"},
   )

    return Client(transport=transport, fetch_schema_from_transport=False)


async def get_books_by_ids(ids: list[int]) -> list[Book]:
    if not ids:
        return []
    query_path = Path(__file__).parent / "queries" / "get_books.graphql"
    query = gql(query_path.read_text(encoding="utf-8"))
    books = []
    async with _create_client() as session:
        for start in range(0, len(ids), 100):
            result = await session.execute(query, variable_values={"ids": ids[start:start + 100]})
            books.extend(Book.model_validate(book) for book in result["books"])
    return books


async def get_activites(
    last_run_time: str = "2024-06-01T00:00:00Z",
    run_until: str | None = None,
) -> list[ActivityItem]:
    """Fetch activities from the Hardcover API since the last run time."""
    if run_until is None:
        run_until = datetime.now(UTC).isoformat()
    client = _create_client()
    query_path = Path(__file__).parent / "queries" / "get_activities.graphql"
    query = gql(query_path.read_text(encoding="utf-8"))
    activities = []
    offset = 0
    async with client as session:
        while True:
            result = await session.execute(
                query,
                variable_values={
                    "lastRunTime": last_run_time,
                    "runUntil": run_until,
                    "offset": offset,
                    "limit": ACTIVITY_PAGE_SIZE,
                },
            )
            page = HardcoverActivityResponse.model_validate(result).activities
            activities.extend(page)
            if len(page) < ACTIVITY_PAGE_SIZE:
                break
            offset += len(page)

    for activity in activities:
        book_title = activity.book.title if activity.book else "Unknown"
        print(f"Activity {activity.id}: {activity.event} | Book: {book_title}")
        if activity.book and activity.book.book_series:
            series = activity.book.book_series[0]
            print(f"Series: {series.series.name} (#{series.position})")
    return activities


def main():
    asyncio.run(get_activites())


if __name__ == "__main__":
    main()  