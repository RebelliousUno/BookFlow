import os
import unittest
import uuid


@unittest.skipUnless(
    os.getenv("BOOKFLOW_NEO4J_INTEGRATION_TEST") == "1",
    "Set BOOKFLOW_NEO4J_INTEGRATION_TEST=1 to run the rollback-only Neo4j test",
)
class ActivityGraphTests(unittest.TestCase):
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
                    MATCH (b:Book)-[g:BELONGS_TO]->(genre:Genre {slug: $genre}),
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
