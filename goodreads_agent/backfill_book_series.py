"""Backfill series memberships for books already in Neo4j."""

import asyncio

from dotenv import load_dotenv

load_dotenv("goodreads_agent/.env")

from goodreads_agent import database
from goodreads_agent.backfill_books import backfill_books
from goodreads_agent.hardcover_activities_models import book_series_params

BACKFILL_BOOK_SERIES = """
UNWIND $books AS book
MATCH (b:Book)
WHERE elementId(b) = book.node_id AND b.hardcover_book_link = book.link
""" + database.SAVE_BOOK_SERIES + """
RETURN count(DISTINCT b) AS books_updated
"""


async def backfill():
    return await backfill_books(
        BACKFILL_BOOK_SERIES, lambda book: {"series": book_series_params(book)}
    )


def main():
    try:
        count = asyncio.run(backfill())
        print(f"Backfilled series for {count} books in database {database.database}.")
    finally:
        database.driver.close()


if __name__ == "__main__":
    main()
