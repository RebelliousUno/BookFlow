import os
import unittest
from contextlib import nullcontext
from unittest.mock import patch

from goodreads_agent import buffer


class FakeBufferSession:
    def __init__(self, results):
        self.results = results
        self.channel_ids = []

    def execute(self, mutation, variable_values):
        self.mutation = mutation
        channel_id = variable_values["input"]["channelId"]
        self.channel_ids.append(channel_id)
        return {"createPost": self.results[channel_id]}


class BufferDeliveryTests(unittest.TestCase):
    def test_partial_delivery_retries_only_channels_not_yet_delivered(self):
        first_session = FakeBufferSession(
            {
                "first": {"post": {"id": "post-1"}},
                "second": {"message": "temporary failure"},
            }
        )
        successful_channels = []
        with (
            patch.dict(
                os.environ,
                {"BUFFER_ACCESS_TOKEN": "test-token", "GOODREADS_BACKFILL": ""},
            ),
            patch.object(buffer, "_create_client", return_value=nullcontext(first_session)),
        ):
            result = buffer.post_to_buffer(
                "A reading update",
                channel_ids=["first", "second"],
                mark_delivered=successful_channels.append,
            )

        self.assertEqual(result["buffer_status"], "buffer_partial_failure")
        self.assertEqual(successful_channels, ["first"])

        retry_session = FakeBufferSession({"second": {"post": {"id": "post-2"}}})
        with (
            patch.dict(
                os.environ,
                {"BUFFER_ACCESS_TOKEN": "test-token", "GOODREADS_BACKFILL": ""},
            ),
            patch.object(buffer, "_create_client", return_value=nullcontext(retry_session)),
        ):
            result = buffer.post_to_buffer(
                "A reading update",
                channel_ids=["first", "second"],
                delivered_channel_ids=successful_channels,
                mark_delivered=successful_channels.append,
            )

        self.assertEqual(result["buffer_status"], "posted_all")
        self.assertEqual(retry_session.channel_ids, ["second"])
        self.assertEqual(successful_channels, ["first", "second"])


if __name__ == "__main__":
    unittest.main()
