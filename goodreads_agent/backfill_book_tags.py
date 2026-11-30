"""Backfill genres and moods for books already in Neo4j."""

import asyncio

from dotenv import load_dotenv

load_dotenv("goodreads_agent/.env")

from goodreads_agent import database
from goodreads_agent.hardcover_activities_models import book_tag_params
from goodreads_agent.hardcover_api import get_books_by_ids

BACKFILL_BOOK_TAGS = """
UNWIND $books AS book
MATCH (b:Book)
WHERE elementId(b) = book.node_id AND b.hardcover_book_link = book.link
""" + database.SAVE_BOOK_TAGS + """
RETURN count(DISTINCT b) AS books_updated
"""

LINK_PREFIX = "https://hardcover.app/books/"


def _update_books(tx, books):
    record = tx.run(BACKFILL_BOOK_TAGS, books=books).single(strict=True)
    if record["books_updated"] != len(books):
        raise RuntimeError("Not all books were found; no tags were saved")
    return record["books_updated"]


async def backfill():
    with database.driver.session(database=database.database) as session:
        rows = list(
            session.run(
                "MATCH (b:Book) RETURN elementId(b) AS node_id, "
                "b.hardcover_book_link AS link"
            )
        )
        ids = []
        for row in rows:
            link = row["link"]
            if not isinstance(link, str):
                raise TypeError(f"Book has a non-string Hardcover link: {link!r}")
            if not link.startswith(LINK_PREFIX):
                raise ValueError(f"Book has an invalid Hardcover link: {link!r}")
            suffix = link.removeprefix(LINK_PREFIX)
            if not suffix.isascii() or not suffix.isdecimal():
                raise ValueError(f"Book has a non-numeric Hardcover ID: {link!r}")
            ids.append(int(suffix))
        if len(set(ids)) != len(ids):
            raise ValueError("Multiple books have the same Hardcover ID")
        if not ids:
            return 0

        fetched = await get_books_by_ids(ids)
        books_by_id = {book.id: book for book in fetched}
        if len(fetched) != len(books_by_id) or set(ids) != set(books_by_id):
            raise ValueError(f"Hardcover did not return exactly the requested books: {set(ids) - set(books_by_id)}")
        books = [
            {"node_id": row["node_id"], "link": row["link"], **book_tag_params(books_by_id[book_id])}
            for row, book_id in zip(rows, ids)
        ]
        return session.execute_write(_update_books, books)


def main():
    try:
        count = asyncio.run(backfill())
        print(f"Backfilled tags for {count} books in database {database.database}.")
    finally:
        database.driver.close()


if __name__ == "__main__":
    main()
