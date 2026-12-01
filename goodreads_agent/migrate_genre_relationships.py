"""Rename legacy book-to-genre relationships."""

from dotenv import load_dotenv

load_dotenv("goodreads_agent/.env")

from goodreads_agent import database

MIGRATE_GENRE_RELATIONSHIPS = """
MATCH (b:Book)-[legacy:BELONGS_TO]->(genre:Genre)
WHERE $book_node_ids IS NULL OR elementId(b) IN $book_node_ids
MERGE (b)-[current:HAS_GENRE]->(genre)
FOREACH (key IN keys(legacy) |
    SET current[key] = coalesce(current[key], legacy[key])
)
DELETE legacy
RETURN count(*) AS migrated
"""


def migrate(tx):
    return tx.run(MIGRATE_GENRE_RELATIONSHIPS, book_node_ids=None).single(strict=True)["migrated"]


def main():
    try:
        with database.driver.session(database=database.database) as session:
            count = session.execute_write(migrate)
        print(f"Migrated {count} genre relationships in database {database.database}.")
    finally:
        database.driver.close()


if __name__ == "__main__":
    main()
