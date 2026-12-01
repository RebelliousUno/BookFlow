# Neo4j Database Schema

## Nodes

### `Book`

| Property | Type | Description |
| :--- | :--- | :--- |
| `hardcover_book_id` | Integer | Stable Hardcover book ID; used to merge book nodes |
| `title` | String | Book title |
| `hardcover_book_link` | String | Hardcover book URL |
| `page_count` | Integer | Page count |
| `audio_seconds` | Integer | Audiobook runtime in seconds |
| `description` | String | Book description |
| `image_url` | String | Cover image URL |

### `Author`

| Property | Type | Description |
| :--- | :--- | :--- |
| `name` | String | Author name |

### `Genre` and `Mood`

| Property | Type | Description |
| :--- | :--- | :--- |
| `slug` | String | Hardcover tag slug; used to merge nodes |
| `name` | String | Hardcover tag name |

### `Series`

| Property | Type | Description |
| :--- | :--- | :--- |
| `hardcover_series_id` | Integer | Stable Hardcover series ID; used to merge series nodes |
| `name` | String | Series name |

### `BookActivity` (Hardcover activity)

| Property | Type | Description |
| :--- | :--- | :--- |
| `update_id` | String | Hardcover activity ID |
| `date` | String | Activity timestamp |
| `post_type` | String | Hardcover activity event |
| `content` | String | JSON-serialized activity data |
| `image_url` | String | Book cover image URL |
| `hardcover_book_id` | Integer | Hardcover book ID |

### `Rating`

| Property | Type | Description |
| :--- | :--- | :--- |
| `update_id` | String | Source activity ID |
| `stars` | Float | Rating from 0 to 5, including decimal values |

### `Review`

| Property | Type | Description |
| :--- | :--- | :--- |
| `update_id` | String | Source activity ID |
| `details` | String | Review text from the Hardcover activity |

### `Social_Post`

| Property | Type | Description |
| :--- | :--- | :--- |
| `content` | String | Final formatted text sent to platforms |
| `posted_at` | DateTime | Database persistence timestamp |

### `BufferDelivery`

| Property | Type | Description |
| :--- | :--- | :--- |
| `delivery_id` | String | Unique identifier for one pending batch |
| `content` | String | Generated post retained across retries |
| `image_url` | String | Optional cover image URL retained across retries |
| `channel_ids` | List[String] | Buffer channels selected for the batch |
| `delivered_channel_ids` | List[String] | Channels whose success was recorded |
| `stub_mode` | Boolean | Whether this batch uses local stub output |
| `activity_params_json` | String | JSON-serialized activities persisted when delivery completes |
| `pending_run_time` | String | UTC watermark committed after delivery completes |
| `completed_at` | DateTime | Set after post and activity persistence completes |

## Relationships

| From | Relationship | To | Description |
| :--- | :--- | :--- | :--- |
| `Author` | `WROTE` | `Book` | Connects a book to its authors |
| `Book` | `HAS_GENRE` | `Genre` | Connects a book to a Hardcover genre |
| `Book` | `IN_SERIES` | `Series` | Connects a book to a series; `position` is an optional Float |
| `Book` | `HAS_MOOD` | `Mood` | Connects a book to a Hardcover mood |
| `BookActivity` | `IS_ABOUT` | `Book` | Connects an activity to a matching book, when found |
| `BookActivity` | `PROCESSED_BY` | `Social_Post` | Connects each activity in the batch to its generated post |
| `BookActivity` | `HAS_RATING` | `Rating` | Connects an activity to its rating, if present |
| `Rating` | `RATED` | `Book` | Connects a rating to the activity's book, when found |
| `BookActivity` | `HAS_REVIEW` | `Review` | Connects an activity to its review, if present |
| `Review` | `REVIEWED` | `Book` | Connects a review to the activity's book, when found |

Genres and moods come from Hardcover's `cached_tags`. They are added for both
new and existing books when activities are processed. Existing relationships
are retained if Hardcover later omits a tag.

Series memberships come from Hardcover's `book_series` and are saved for both
new and existing books during activity processing. Series are keyed by ID,
not name, and a book can belong to multiple series. A missing position leaves
the relationship without a `position` property. Existing memberships are
retained if Hardcover later omits them. Genre and series relationships use
different types, `HAS_GENRE` and `IN_SERIES`.

To migrate existing `BELONGS_TO` genre links to `HAS_GENRE`, stop scheduled
workers, back up the database, and run:

```sh
uv run python -m goodreads_agent.migrate_genre_relationships
```

The migration preserves relationship properties, leaves other `BELONGS_TO`
links untouched, and can be rerun. Deploy the updated worker before restarting
the schedule so it does not recreate legacy links.

Book nodes are keyed by `hardcover_book_id`. A legacy book node with the
matching Hardcover URL is adopted and assigned that ID when it is next
processed.

To backfill books already in Neo4j, run the following from the project directory
with the Neo4j and Hardcover environment variables configured:

```sh
uv run python -m goodreads_agent.backfill_book_tags
```

Each book must have a numeric Hardcover ID in its `hardcover_book_link`.
Hardcover lookups are completed before the graph is updated in one transaction.
The backfill can be rerun without duplicating nodes or relationships.

To backfill series memberships for existing books, run:

```sh
uv run python -m goodreads_agent.backfill_book_series
```

It uses the same lookup validation and transactional update as the tag
backfill and can be rerun safely.

The original activity JSON is retained in `content`. Slate reviews are converted
to plain text; the original rich-text structure remains in that JSON. Missing
ratings or reviews do not create nodes. Each rating and review is keyed by its
source activity ID, so repeated migration does not duplicate them.

To migrate existing `Goodreads_Update` nodes and backfill their details, stop
scheduled workers, back up the database, and run from the project directory:

```sh
uv run python -m goodreads_agent.migrate_activities
```

The command uses `NEO4J_URL`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, and
`NEO4J_DATABASE` from the environment or `goodreads_agent/.env`. It updates all
activities in one transaction and can be rerun. Deploy the updated worker before
restarting the schedule; older workers still write `Goodreads_Update` nodes.

Activity IDs identify individual Hardcover updates. A uniqueness constraint is
recommended:

```cypher
CREATE CONSTRAINT book_activity_update_id_uniq IF NOT EXISTS
FOR (u:BookActivity) REQUIRE u.update_id IS UNIQUE;
```
