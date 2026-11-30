"""Rename activity nodes and backfill their rating and review details."""

import json
from collections import Counter

from dotenv import load_dotenv

from goodreads_agent.activity_details import activity_details

load_dotenv("goodreads_agent/.env")

from goodreads_agent import database  # noqa: E402


MIGRATE_ACTIVITIES = """
UNWIND $activities AS activity
MATCH (u)
WHERE elementId(u) = activity.node_id
SET u:BookActivity
REMOVE u:Goodreads_Update
WITH u, activity
OPTIONAL MATCH (u)-[:IS_ABOUT]->(b:Book)
""" + database.SAVE_ACTIVITY_DETAILS + """
RETURN count(DISTINCT u) AS migrated
"""


def migrate(tx):
    records = list(
        tx.run(
            """
            MATCH (u)
            WHERE u:Goodreads_Update OR u:BookActivity
            RETURN elementId(u) AS node_id, u.update_id AS update_id,
                   u.content AS content
            """
        )
    )
    ids = [record["update_id"] for record in records]
    duplicates = [update_id for update_id, count in Counter(ids).items() if count > 1]
    if None in ids or duplicates:
        raise ValueError(f"Missing or duplicate activity IDs; duplicates: {duplicates}")

    activities = []
    for record in records:
        try:
            data = json.loads(record["content"])
            if not isinstance(data, dict):
                raise ValueError("Activity content must be a JSON object")
            activities.append({"node_id": record["node_id"], **activity_details(data)})
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid activity {record['update_id']}: {exc}") from exc

    if not activities:
        return 0
    result = tx.run(MIGRATE_ACTIVITIES, activities=activities).single(strict=True)
    if result["migrated"] != len(activities):
        raise RuntimeError("Not all activities were migrated")
    return result["migrated"]


def main():
    with database.driver.session(database=database.database) as session:
        count = session.execute_write(migrate)
    print(f"Migrated {count} activities in database {database.database}.")
    database.driver.close()


if __name__ == "__main__":
    main()
