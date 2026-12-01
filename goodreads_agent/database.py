import json
import os
from typing import Any

from neo4j import GraphDatabase

from goodreads_agent.activity_details import activity_details
from goodreads_agent.hardcover_activities_models import (
    ActivityItem,
    Book,
    book_series_params,
    book_tag_params,
)

ADD_BOOK_CYPHER = """
OPTIONAL MATCH (legacy:Book {hardcover_book_link: $hardcover_book_link})
WITH collect(legacy) AS legacy_books
FOREACH (legacy IN legacy_books |
    SET legacy.hardcover_book_id = coalesce(legacy.hardcover_book_id, $hardcover_book_id)
)
MERGE (b:Book {hardcover_book_id: $hardcover_book_id})
ON CREATE SET 
    b.title = $title,
    b.hardcover_book_link = $hardcover_book_link,
    b.page_count = $page_count,
    b.audio_seconds = $audio_seconds,
    b.description = $description,
    b.image_url = $image_url
ON MATCH SET 
    b.hardcover_book_link = coalesce($hardcover_book_link, b.hardcover_book_link),
    b.page_count = coalesce($page_count, b.page_count),
    b.audio_seconds = coalesce($audio_seconds, b.audio_seconds),
    b.description = coalesce($description, b.description),
    b.image_url = coalesce($image_url, b.image_url)
WITH b, $authors AS authors
UNWIND coalesce(authors, []) AS author_name
MERGE (a:Author {name: author_name})
MERGE (a)-[:WROTE]->(b)
RETURN b.title AS title
"""

SAVE_BOOK_TAGS = """
FOREACH (tag IN book.genres |
    MERGE (genre:Genre {slug: tag.slug})
    SET genre.name = tag.name
    MERGE (b)-[:HAS_GENRE]->(genre)
)
FOREACH (tag IN book.moods |
    MERGE (mood:Mood {slug: tag.slug})
    SET mood.name = tag.name
    MERGE (b)-[:HAS_MOOD]->(mood)
)
"""

UPDATE_BOOK_TAGS = """
MATCH (b:Book {hardcover_book_id: $hardcover_book_id})
WITH b, $book AS book
""" + SAVE_BOOK_TAGS + """
RETURN count(b) AS books_updated
"""

SAVE_BOOK_SERIES = """
FOREACH (entry IN book.series |
    MERGE (series:Series {hardcover_series_id: entry.id})
    SET series.name = entry.name
    MERGE (b)-[membership:IN_SERIES]->(series)
    SET membership.position = entry.position
)
"""

UPDATE_BOOK_SERIES = """
MATCH (b:Book {hardcover_book_id: $hardcover_book_id})
WITH b, $book AS book
""" + SAVE_BOOK_SERIES + """
RETURN count(b) AS books_updated
"""

GET_LAST_RUN_TIME = """
MATCH (c:Config {name: 'last_run_time'})
RETURN c.value AS last_run_time
"""

SET_LAST_RUN_TIME = """
MERGE (c:Config {name: 'last_run_time'})
SET c.value = $last_run_time
"""

START_BUFFER_DELIVERY = """
MERGE (d:BufferDelivery {delivery_id: $delivery_id})
ON CREATE SET
    d.content = $content,
    d.image_url = $image_url,
    d.stub_mode = $stub_mode,
    d.channel_ids = $channel_ids,
    d.delivered_channel_ids = [],
    d.activity_params_json = $activity_params_json,
    d.pending_run_time = $pending_run_time,
    d.created_at = datetime()
RETURN {
    delivery_id: d.delivery_id,
    content: d.content,
    image_url: d.image_url,
    stub_mode: d.stub_mode,
    channel_ids: d.channel_ids,
    delivered_channel_ids: d.delivered_channel_ids
} AS delivery
"""

GET_PENDING_BUFFER_DELIVERY = """
MATCH (d:BufferDelivery)
WHERE d.completed_at IS NULL
WITH d
ORDER BY d.created_at
LIMIT 1
RETURN {
    delivery_id: d.delivery_id,
    content: d.content,
    image_url: d.image_url,
    stub_mode: d.stub_mode,
    channel_ids: d.channel_ids,
    delivered_channel_ids: d.delivered_channel_ids
} AS delivery
"""

MARK_BUFFER_CHANNEL_DELIVERED = """
MATCH (d:BufferDelivery {delivery_id: $delivery_id})
WHERE $channel_id IN d.channel_ids
SET d.delivered_channel_ids =
    CASE
        WHEN $channel_id IN d.delivered_channel_ids THEN d.delivered_channel_ids
        ELSE d.delivered_channel_ids + $channel_id
    END
RETURN d.delivery_id AS delivery_id
"""

COMPLETE_BUFFER_DELIVERY = """
MATCH (d:BufferDelivery {delivery_id: $delivery_id})
RETURN properties(d) AS delivery
"""

SAVE_ACTIVITY_DETAILS = """
FOREACH (_ IN CASE WHEN activity.rating IS NULL THEN [] ELSE [1] END |
    MERGE (rating:Rating {update_id: u.update_id})
    SET rating.stars = activity.rating
    MERGE (u)-[:HAS_RATING]->(rating)
    FOREACH (_ IN CASE WHEN b IS NULL THEN [] ELSE [1] END |
        MERGE (rating)-[:RATED]->(b)
    )
)
FOREACH (_ IN CASE WHEN activity.review IS NULL THEN [] ELSE [1] END |
    MERGE (review:Review {update_id: u.update_id})
    SET review.details = activity.review
    MERGE (u)-[:HAS_REVIEW]->(review)
    FOREACH (_ IN CASE WHEN b IS NULL THEN [] ELSE [1] END |
        MERGE (review)-[:REVIEWED]->(b)
    )
)
"""

UPDATE_POSTS_AND_ACTIVITIES = """
CREATE (p:Social_Post {
    content: $social_media_post,
    posted_at: datetime()
})
WITH p
UNWIND $activities AS activity
MERGE (u:BookActivity {update_id: toString(activity.id)})
ON CREATE SET
    u.date = activity.created_at,
    u.post_type = activity.event,
    u.content = activity.data_json,
    u.image_url = activity.image_url,
    u.hardcover_book_id = activity.book_id
MERGE (u)-[:PROCESSED_BY]->(p)
WITH p, u, activity
OPTIONAL MATCH (b:Book {hardcover_book_link: activity.hardcover_book_link})
FOREACH (_ IN CASE WHEN b IS NULL THEN [] ELSE [1] END |
    MERGE (u)-[:IS_ABOUT]->(b)
)
""" + SAVE_ACTIVITY_DETAILS + """
RETURN count(DISTINCT u) AS activities_saved
"""


def _activity_database_params(activity: ActivityItem) -> dict[str, Any]:
    book_id = activity.book_id
    return {
        "id": activity.id,
        "created_at": activity.created_at,
        "event": activity.event,
        "data_json": json.dumps(activity.data, ensure_ascii=False),
        "image_url": (
            activity.book.image.url
            if activity.book and activity.book.image
            else None
        ),
        "book_id": book_id,
        "hardcover_book_link": (
            f"https://hardcover.app/books/{book_id}" if book_id is not None else None
        ),
        **activity_details(activity.data),
    }


def _activity_database_params_list(
    activities: list[ActivityItem],
) -> list[dict[str, Any]]:
    return [_activity_database_params(activity) for activity in activities]


def start_buffer_delivery(
    delivery_id: str,
    content: str,
    image_url: str | None,
    stub_mode: bool,
    channel_ids: list[str],
    activities: list[ActivityItem],
    pending_run_time: str,
) -> dict[str, Any]:
    with driver.session(database=database) as session:
        record = session.run(
            START_BUFFER_DELIVERY,
            delivery_id=delivery_id,
            content=content,
            image_url=image_url,
            stub_mode=stub_mode,
            channel_ids=channel_ids,
            activity_params_json=json.dumps(
                _activity_database_params_list(activities), ensure_ascii=False
            ),
            pending_run_time=pending_run_time,
        ).single(strict=True)
        return record["delivery"]


def get_pending_buffer_delivery() -> dict[str, Any] | None:
    with driver.session(database=database) as session:
        record = session.run(GET_PENDING_BUFFER_DELIVERY).single()
        return record["delivery"] if record else None


def mark_buffer_channel_delivered(delivery_id: str, channel_id: str) -> None:
    with driver.session(database=database) as session:
        record = session.run(
            MARK_BUFFER_CHANNEL_DELIVERED,
            delivery_id=delivery_id,
            channel_id=channel_id,
        ).single(strict=True)
        if record["delivery_id"] != delivery_id:
            raise RuntimeError(f"Failed to record Buffer delivery to {channel_id}")


def _complete_buffer_delivery(tx, delivery_id: str) -> int:
    record = tx.run(
        COMPLETE_BUFFER_DELIVERY, delivery_id=delivery_id
    ).single(strict=True)
    delivery = record["delivery"]
    missing_channels = set(delivery["channel_ids"]) - set(
        delivery["delivered_channel_ids"]
    )
    if missing_channels:
        raise RuntimeError(
            f"Cannot complete Buffer delivery; channels still pending: {sorted(missing_channels)}"
        )

    activity_params = json.loads(delivery["activity_params_json"])
    result = tx.run(
        UPDATE_POSTS_AND_ACTIVITIES,
        social_media_post=delivery["content"],
        activities=activity_params,
    ).single(strict=True)
    saved_count = result["activities_saved"]
    if saved_count != len(activity_params):
        raise RuntimeError(
            f"Expected to save {len(activity_params)} activities, saved {saved_count}"
        )

    tx.run(
        SET_LAST_RUN_TIME, last_run_time=delivery["pending_run_time"]
    ).consume()
    tx.run(
        """
        MATCH (d:BufferDelivery {delivery_id: $delivery_id})
        SET d.completed_at = datetime()
        """,
        delivery_id=delivery_id,
    ).consume()
    return saved_count


def complete_buffer_delivery(delivery_id: str) -> int:
    with driver.session(database=database) as session:
        return session.execute_write(_complete_buffer_delivery, delivery_id)


def update_posts_and_activities(
    social_media_post: str, activities: list[ActivityItem]
) -> int:
    """Save a social post, its source activities, and links to known books."""
    activity_params = [_activity_database_params(activity) for activity in activities]

    with driver.session(database=database) as session:
        result = session.run(
            UPDATE_POSTS_AND_ACTIVITIES,
            social_media_post=social_media_post,
            activities=activity_params,
        )
        record = result.single()
        return record["activities_saved"] if record else 0


def get_last_run_time() -> str:
    with driver.session(database=database) as session:
        result = session.run(GET_LAST_RUN_TIME)
        record = result.single()
        if record:
            return record["last_run_time"]
        return None


def set_last_run_time(last_run_time: str):
    with driver.session(database=database) as session:
        session.run(SET_LAST_RUN_TIME, last_run_time=last_run_time)


def add_book(book: Book):        
    
    hardcover_link = f"https://hardcover.app/books/{book.id}" if book.id else ""    
    authors_list = (
            [c.author.name for c in book.contributions]
            if book
            and book.contributions
            else []
        )
    params = {
        "hardcover_book_id": book.id,
        "title": book.title,
        "hardcover_book_link": hardcover_link,
        "page_count": book.pages if book.pages else None,
        "audio_seconds": book.audio_seconds if book.audio_seconds else None,
        "description": book.description if book.description else None,
        "image_url": book.image.url if book.image and book.image.url else None,
        "authors": authors_list if authors_list else [],
    }

    with driver.session(database=database) as session:
        session.run(ADD_BOOK_CYPHER, params)

    print(f"[NEO4J] Merged book: {params['title']} with authors {params['authors']}")


def update_book_tags(book: Book):
    with driver.session(database=database) as session:
        record = session.run(
            UPDATE_BOOK_TAGS,
            hardcover_book_id=book.id,
            book=book_tag_params(book),
        ).single(strict=True)
        if record["books_updated"] != 1:
            raise ValueError(f"Expected one matching book for Hardcover ID {book.id}")


def update_book_series(book: Book):
    with driver.session(database=database) as session:
        record = session.run(
            UPDATE_BOOK_SERIES,
            hardcover_book_id=book.id,
            book={"series": book_series_params(book)},
        ).single(strict=True)
        if record["books_updated"] != 1:
            raise ValueError(f"Expected one matching book for Hardcover ID {book.id}")


def check_if_book_exists(hardcover_book_id: int) -> bool:
    with driver.session(database=database) as session:
        result = session.run(
            "MATCH (b:Book {hardcover_book_id: $hardcover_book_id}) RETURN b",
            hardcover_book_id=hardcover_book_id,
        )
        result = result.single()
        print(
            f"Database check for Hardcover ID '{hardcover_book_id}': {'Found' if result is not None else 'Not Found'}"
        )
        return result is not None


def connect_to_neo4j():
    neo4j_url = os.getenv("NEO4J_URL", "neo4j://localhost:7687")
    neo4j_username = os.getenv("NEO4J_USERNAME", "neo4j")
    neo4j_password = os.getenv("NEO4J_PASSWORD", "goodreads")
    neo4j_database = os.getenv("NEO4J_DATABASE", "goodreads")

    driver = GraphDatabase.driver(neo4j_url, auth=(neo4j_username, neo4j_password))
    return driver, neo4j_database


driver, database = connect_to_neo4j()

driver.verify_connectivity()
