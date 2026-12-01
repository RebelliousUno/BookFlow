import asyncio
import json
import os
import unittest
import uuid
from contextlib import nullcontext
from unittest.mock import AsyncMock, patch


@unittest.skipUnless(
    os.getenv("BOOKFLOW_NEO4J_INTEGRATION_TEST") == "1",
    "Set BOOKFLOW_NEO4J_INTEGRATION_TEST=1 to run the rollback-only Neo4j test",
)
class ActivityGraphTests(unittest.TestCase):
    def test_migrates_only_legacy_genre_links_and_preserves_properties(self):
        from goodreads_agent import database
        from goodreads_agent.migrate_genre_relationships import MIGRATE_GENRE_RELATIONSHIPS

        suffix = uuid.uuid4().hex
        with database.driver.session(database=database.database) as session:
            tx = session.begin_transaction()
            try:
                record = tx.run(
                    """
                    CREATE (b:Book {title: $title})-[old:BELONGS_TO {old: 'kept', shared: 'old'}]
                           ->(g:Genre {slug: $title})
                    CREATE (b)-[:HAS_GENRE {shared: 'current'}]->(g)
                    CREATE (b)-[:BELONGS_TO]->(:Series {name: $title})
                    RETURN elementId(b) AS node_id
                    """,
                    title=suffix,
                ).single(strict=True)
                for expected in (1, 0):
                    result = tx.run(
                        MIGRATE_GENRE_RELATIONSHIPS, book_node_ids=[record["node_id"]]
                    ).single(strict=True)
                    self.assertEqual(result["migrated"], expected)

                result = tx.run(
                    """
                    MATCH (b:Book {title: $title})-[r:HAS_GENRE]->(:Genre)
                    RETURN count(r) AS links, collect(properties(r)) AS props,
                           COUNT { (b)-[:BELONGS_TO]->(:Genre) } AS old_genre_links,
                           COUNT { (b)-[:BELONGS_TO]->(:Series) } AS other_links
                    """,
                    title=suffix,
                ).single(strict=True)
                self.assertEqual(result["links"], 1)
                self.assertEqual(result["props"], [{"old": "kept", "shared": "current"}])
                self.assertEqual(result["old_genre_links"], 0)
                self.assertEqual(result["other_links"], 1)
            finally:
                tx.rollback()

    def test_book_series_updates_and_backfill_are_idempotent(self):
        from goodreads_agent import database
        from goodreads_agent import backfill_book_series, backfill_books
        from goodreads_agent.hardcover_activities_models import Book

        suffix = uuid.uuid4().hex
        first_id = int(suffix[:12], 16)
        second_id = int(suffix[12:24], 16)
        series_id = int(suffix[16:28], 16)
        other_series_id = int(suffix[20:32], 16)
        series_name = "Series " + suffix
        with database.driver.session(database=database.database) as session:
            tx = session.begin_transaction()
            try:
                records = list(tx.run(
                    """
                    UNWIND $books AS book
                    CREATE (b:Book {hardcover_book_id: book.id,
                                    hardcover_book_link: book.link})
                    RETURN elementId(b) AS node_id, b.hardcover_book_id AS id,
                           b.hardcover_book_link AS link
                    """,
                    books=[
                        {"id": first_id, "link": f"https://hardcover.app/books/{first_id}"},
                        {"id": second_id, "link": f"https://hardcover.app/books/{second_id}"},
                    ],
                ))
                tx.run(
                    """
                    MATCH (b:Book {hardcover_book_id: $book_id})
                    CREATE (b)-[:HAS_GENRE]->(:Genre {slug: $slug, name: $name})
                    """,
                    book_id=first_id,
                    slug=suffix,
                    name=series_name,
                ).consume()
                params = {"series": [
                    {"id": series_id, "name": series_name, "position": 1.0},
                    {"id": other_series_id, "name": series_name, "position": None},
                ]}
                for _ in range(2):
                    result = tx.run(
                        database.UPDATE_BOOK_SERIES,
                        hardcover_book_id=first_id,
                        book=params,
                    ).single(strict=True)
                    self.assertEqual(result["books_updated"], 1)

                fetched = [
                    Book.model_validate({
                        "id": book_id,
                        "title": "Test",
                        "book_series": [{
                            "position": position,
                            "series": {"id": series_id, "name": series_name, "books_count": 2},
                        }],
                    })
                    for book_id, position in ((first_id, 1.5), (second_id, 2.0))
                ]

                class BackfillSession:
                    def run(self, query):
                        return records

                    def execute_write(self, callback, *args):
                        return callback(tx, *args)

                with (
                    patch.object(database.driver, "session", return_value=nullcontext(BackfillSession())),
                    patch.object(backfill_books, "get_books_by_ids", new_callable=AsyncMock, return_value=fetched),
                ):
                    for _ in range(2):
                        self.assertEqual(asyncio.run(backfill_book_series.backfill()), 2)

                memberships = list(tx.run(
                    """
                    MATCH (b:Book)-[r:IN_SERIES]->(s:Series)
                    WHERE b.hardcover_book_id IN $ids
                    RETURN b.hardcover_book_id AS book_id, s.hardcover_series_id AS series_id,
                           s.name AS name, r.position AS position
                    ORDER BY book_id, series_id
                    """,
                    ids=[first_id, second_id],
                ))
                self.assertEqual(
                    {(r["book_id"], r["series_id"], r["name"], r["position"]) for r in memberships},
                    {
                        (first_id, series_id, series_name, 1.5),
                        (first_id, other_series_id, series_name, None),
                        (second_id, series_id, series_name, 2.0),
                    },
                )
                self.assertEqual(len(memberships), 3)
                genre = tx.run(
                    """
                    MATCH (:Book {hardcover_book_id: $book_id})
                          -[r:HAS_GENRE]->(g:Genre {slug: $slug})
                    RETURN count(r) AS links, g.name AS name
                    """,
                    book_id=first_id,
                    slug=suffix,
                ).single(strict=True)
                self.assertEqual(genre["links"], 1)
                self.assertEqual(genre["name"], series_name)
            finally:
                tx.rollback()

    def test_buffer_delivery_persists_activities_until_completion(self):
        from goodreads_agent import database
        from goodreads_agent.hardcover_activities_models import ActivityItem

        suffix = uuid.uuid4().hex
        book_id = int(suffix[:12], 16)
        link = f"https://hardcover.app/books/{book_id}"
        activities = [
            ActivityItem(
                id=int(suffix[12:24], 16),
                event="UserBookActivity",
                created_at="2026-12-01T06:20:30+00:00",
                book_id=book_id,
                data={"userBook": {"rating": 0, "review": "Café", "progress": 54.7}},
            ),
            ActivityItem(
                id=int(suffix[20:32], 16),
                event="UserBookActivity",
                created_at="2026-12-01T07:20:30+00:00",
                data={"userBook": {"rating": None, "review": None}},
            ),
        ]
        watermark = "2026-12-01T08:00:00+00:00"
        with database.driver.session(database=database.database) as session:
            tx = session.begin_transaction()
            try:
                tx.run(
                    "CREATE (:Book {hardcover_book_link: $link})", link=link
                ).consume()
                with patch.object(database.driver, "session", return_value=nullcontext(tx)):
                    delivery = database.start_buffer_delivery(
                        delivery_id=suffix,
                        content="Test post",
                        image_url=None,
                        stub_mode=False,
                        channel_ids=["first", "second"],
                        activities=activities,
                        pending_run_time=watermark,
                    )

                self.assertIsNone(delivery["image_url"])
                with self.assertRaisesRegex(RuntimeError, "channels still pending"):
                    database._complete_buffer_delivery(tx, suffix)

                tx.run(
                    database.MARK_BUFFER_CHANNEL_DELIVERED,
                    delivery_id=suffix,
                    channel_id="first",
                ).single(strict=True)
                pending = tx.run(
                    """
                    MATCH (d:BufferDelivery {delivery_id: $delivery_id})
                    RETURN d.activity_params_json AS activities,
                           d.delivered_channel_ids AS delivered
                    """,
                    delivery_id=suffix,
                ).single(strict=True)
                self.assertEqual(pending["delivered"], ["first"])
                self.assertEqual(
                    json.loads(pending["activities"]),
                    database._activity_database_params_list(activities),
                )
                with self.assertRaisesRegex(RuntimeError, "second"):
                    database._complete_buffer_delivery(tx, suffix)
                tx.run(
                    database.MARK_BUFFER_CHANNEL_DELIVERED,
                    delivery_id=suffix,
                    channel_id="second",
                ).single(strict=True)

                self.assertEqual(database._complete_buffer_delivery(tx, suffix), 2)
                result = tx.run(
                    """
                    MATCH (d:BufferDelivery {delivery_id: $delivery_id})
                    MATCH (u:BookActivity {update_id: $activity_id})
                          -[:PROCESSED_BY]->(p:Social_Post)
                    MATCH (u)-[:IS_ABOUT]->(b:Book {hardcover_book_link: $link})
                    MATCH (u)-[:HAS_RATING]->(r:Rating)-[:RATED]->(b)
                    MATCH (u)-[:HAS_REVIEW]->(v:Review)-[:REVIEWED]->(b)
                    MATCH (c:Config {name: 'last_run_time'})
                    RETURN d.completed_at IS NOT NULL AS completed, p.content AS post,
                           u.content AS activity_json, r.stars AS stars,
                           v.details AS review, c.value AS watermark
                    """,
                    delivery_id=suffix,
                    activity_id=str(activities[0].id),
                    link=link,
                ).single(strict=True)
                self.assertTrue(result["completed"])
                self.assertEqual(result["post"], "Test post")
                self.assertEqual(result["stars"], 0.0)
                self.assertEqual(result["review"], "Café")
                self.assertEqual(result["watermark"], watermark)
                self.assertEqual(json.loads(result["activity_json"]), activities[0].data)
                second = tx.run(
                    """
                    MATCH (u:BookActivity {update_id: $activity_id})
                          -[:PROCESSED_BY]->(:Social_Post {content: 'Test post'})
                    OPTIONAL MATCH (u)-[:HAS_RATING|HAS_REVIEW]->(details)
                    RETURN u.content AS activity_json, count(details) AS details
                    """,
                    activity_id=str(activities[1].id),
                ).single(strict=True)
                self.assertEqual(json.loads(second["activity_json"]), activities[1].data)
                self.assertEqual(second["details"], 0)
            finally:
                tx.rollback()

    def test_book_tags_for_existing_and_backfilled_books(self):
        from goodreads_agent import database
        from goodreads_agent.backfill_book_tags import BACKFILL_BOOK_TAGS

        suffix = uuid.uuid4().hex
        first_title, second_title = "first-" + suffix, "second-" + suffix
        genre = {"name": "Fantasy", "slug": "genre-" + suffix}
        mood = {"name": "Adventurous", "slug": "mood-" + suffix}
        with database.driver.session(database=database.database) as session:
            tx = session.begin_transaction()
            try:
                records = list(tx.run(
                    """
                    UNWIND $books AS book
                    CREATE (b:Book {
                        title: book.title,
                        hardcover_book_id: book.id,
                        hardcover_book_link: book.link
                    })
                    RETURN elementId(b) AS node_id, b.title AS title
                    """,
                    books=[
                        {"title": first_title, "id": 101, "link": first_title},
                        {"title": second_title, "id": 102, "link": second_title},
                    ],
                ))
                params = {"genres": [genre], "moods": [mood]}
                for _ in range(2):
                    result = tx.run(
                        database.UPDATE_BOOK_TAGS,
                        hardcover_book_id=101,
                        book=params,
                    ).single(strict=True)
                    self.assertEqual(result["books_updated"], 1)

                backfill = [
                    {"node_id": record["node_id"], "link": record["title"], **params}
                    for record in records
                ]
                for _ in range(2):
                    result = tx.run(BACKFILL_BOOK_TAGS, books=backfill).single(strict=True)
                    self.assertEqual(result["books_updated"], 2)

                result = tx.run(
                    """
                    MATCH (b:Book)-[g:HAS_GENRE]->(genre:Genre {slug: $genre}),
                          (b)-[m:HAS_MOOD]->(mood:Mood {slug: $mood})
                    WHERE b.title IN $titles
                    RETURN count(DISTINCT b) AS books, count(DISTINCT genre) AS genres,
                           count(DISTINCT mood) AS moods,
                           count(DISTINCT g) AS genre_links, count(DISTINCT m) AS mood_links
                    """,
                    titles=[first_title, second_title],
                    genre=genre["slug"],
                    mood=mood["slug"],
                ).single(strict=True)
                self.assertEqual(dict(result), {
                    "books": 2, "genres": 1, "moods": 1, "genre_links": 2, "mood_links": 2
                })
            finally:
                tx.rollback()

    def test_new_and_migrated_activity_links(self):
        from goodreads_agent import database
        from goodreads_agent.migrate_activities import MIGRATE_ACTIVITIES

        suffix = uuid.uuid4().hex
        link = "https://example.test/" + suffix
        with database.driver.session(database=database.database) as session:
            tx = session.begin_transaction()
            try:
                tx.run(
                    "CREATE (:Book {hardcover_book_link: $link, title: $title})",
                    link=link,
                    title=suffix,
                ).consume()
                activity = {
                    "id": "new-" + suffix,
                    "created_at": "2026-01-01",
                    "event": "test",
                    "data_json": "{}",
                    "image_url": None,
                    "book_id": None,
                    "hardcover_book_link": link,
                    "rating": 0.0,
                    "review": "test review",
                }
                result = tx.run(
                    database.UPDATE_POSTS_AND_ACTIVITIES,
                    social_media_post="test post",
                    activities=[activity],
                ).single(strict=True)
                self.assertEqual(result["activities_saved"], 1)

                legacy = tx.run(
                    """
                    MATCH (b:Book {hardcover_book_link: $link})
                    CREATE (u:Goodreads_Update {update_id: $id})-[:IS_ABOUT]->(b)
                    CREATE (u)-[:PROCESSED_BY]->(:Social_Post {content: 'legacy'})
                    RETURN elementId(u) AS node_id
                    """,
                    link=link,
                    id="old-" + suffix,
                ).single(strict=True)
                params = [
                    {"node_id": legacy["node_id"], "rating": 4.5, "review": "old review"}
                ]
                for _ in range(2):
                    result = tx.run(MIGRATE_ACTIVITIES, activities=params).single(strict=True)
                    self.assertEqual(result["migrated"], 1)

                for prefix, stars, review in (
                    ("new-", 0.0, "test review"),
                    ("old-", 4.5, "old review"),
                ):
                    result = tx.run(
                        """
                        MATCH (u:BookActivity {update_id: $id})
                              -[:HAS_RATING]->(r:Rating)-[:RATED]->(b:Book),
                              (u)-[:HAS_REVIEW]->(v:Review)-[:REVIEWED]->(b),
                              (u)-[:IS_ABOUT]->(b),
                              (u)-[:PROCESSED_BY]->(:Social_Post)
                        RETURN count(DISTINCT r) AS ratings, count(DISTINCT v) AS reviews,
                               collect(DISTINCT r.stars) AS stars,
                               collect(DISTINCT v.details) AS reviews_text,
                               count(CASE WHEN u:Goodreads_Update THEN 1 END) AS legacy
                        """,
                        id=prefix + suffix,
                    ).single(strict=True)
                    self.assertEqual(result["ratings"], 1)
                    self.assertEqual(result["reviews"], 1)
                    self.assertEqual(result["stars"], [stars])
                    self.assertEqual(result["reviews_text"], [review])
                    self.assertEqual(result["legacy"], 0)
            finally:
                tx.rollback()
