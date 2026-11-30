import io
import unittest
from contextlib import asynccontextmanager, redirect_stdout
from unittest.mock import patch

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
