import os
import unittest
import uuid


@unittest.skipUnless(
    os.getenv("BOOKFLOW_NEO4J_INTEGRATION_TEST") == "1",
    "Set BOOKFLOW_NEO4J_INTEGRATION_TEST=1 to run the rollback-only Neo4j test",
)
class ActivityGraphTests(unittest.TestCase):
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
