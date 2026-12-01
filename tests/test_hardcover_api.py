import io
import unittest
from contextlib import asynccontextmanager, redirect_stdout
from unittest.mock import patch

from graphql import build_schema, execute, validate

from goodreads_agent import hardcover_api


class FakeHardcoverSession:
    def __init__(self):
        self.offsets = []

    async def execute(self, query, variable_values):
        self.query = query
        offset = variable_values["offset"]
        self.offsets.append(offset)
        items = [
            {
                "id": index,
                "event": "BookActivity",
                "data": {},
                "created_at": "2026-01-01T00:00:00Z",
                "book": None,
            }
            for index in range(offset + 1, min(offset + 101, 102))
        ]
        return {"activities": items}


class HardcoverApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_book_lookup_returns_series_ids_and_positions(self):
        schema = build_schema("""
            scalar JSON
            input IntFilter { _in: [Int!] }
            input BookFilter { id: IntFilter }
            type Series { id: Int!, name: String!, books_count: Int! }
            type BookSeries { position: Float, series: Series! }
            type Book { id: Int!, title: String!, cached_tags: JSON, book_series: [BookSeries!]! }
            type Query { books(where: BookFilter): [Book!]! }
        """)
        data = [{
            "id": 1290155,
            "title": "Heretical Fishing",
            "cached_tags": None,
            "book_series": [{
                "position": 1.0,
                "series": {"id": 10, "name": "Heretical Fishing", "books_count": 3},
            }],
        }]

        class FakeBookSession:
            async def execute(self, query, variable_values):
                errors = validate(schema, query.document)
                if errors:
                    raise AssertionError(errors)
                result = execute(
                    schema, query.document,
                    root_value={"books": lambda info, where: data},
                    variable_values=variable_values,
                )
                if result.errors:
                    raise AssertionError(result.errors)
                return result.data

        @asynccontextmanager
        async def fake_client():
            yield FakeBookSession()

        with patch.object(hardcover_api, "_create_client", return_value=fake_client()):
            books = await hardcover_api.get_books_by_ids([1290155])

        self.assertEqual(books[0].book_series[0].series.id, 10)
        self.assertEqual(books[0].book_series[0].position, 1.0)

    async def test_fetches_all_pages_and_accepts_activities_without_books(self):
        session = FakeHardcoverSession()
        @asynccontextmanager
        async def fake_client():
            yield session

        with (
            patch.object(hardcover_api, "_create_client", return_value=fake_client()),
            redirect_stdout(io.StringIO()),
        ):
            activities = await hardcover_api.get_activites(
                "2026-01-01T00:00:00Z",
                "2026-01-02T00:00:00Z",
            )

        self.assertEqual(len(activities), 101)
        self.assertIsNone(activities[0].book)
        self.assertEqual(session.offsets, [0, 100])


if __name__ == "__main__":
    unittest.main()
