from typing import Any

from pydantic import BaseModel, Field


class ImageInfo(BaseModel):
    url: str | None = None


class Author(BaseModel):
    name: str
    slug: str


class Contribution(BaseModel):
    contribution: str | None = None
    author: Author


class SeriesInfo(BaseModel):
    id: int
    name: str
    books_count: int = Field(..., alias="books_count")


class BookSeriesItem(BaseModel):
    position: float | None = None
    series: SeriesInfo


class Book(BaseModel):
    id: int
    title: str
    subtitle: str | None = None
    description: str | None = None
    release_date: str | None = Field(None, alias="release_date")
    pages: int | None = None
    audio_seconds: int | None = Field(None, alias="audio_seconds")
    rating: float | None = None
    ratings_count: int | None = Field(None, alias="ratings_count")
    image: ImageInfo | None = None
    contributions: list[Contribution] = Field(default_factory=list)
    cached_tags: dict[str, Any] | None = Field(
        default_factory=dict, alias="cached_tags"
    )
    book_series: list[BookSeriesItem] = Field(default_factory=list, alias="book_series")


def book_series_params(book: Book) -> list[dict[str, Any]]:
    return [
        {
            "id": item.series.id,
            "name": item.series.name,
            "position": item.position,
        }
        for item in book.book_series
    ]


def book_tag_params(book: Book) -> dict[str, list[dict[str, str]]]:
    tags = book.cached_tags or {}
    result = {}
    for category, key in (("Genre", "genres"), ("Mood", "moods")):
        entries = tags.get(category, [])
        if not isinstance(entries, list):
            raise TypeError(f"{category} tags for book {book.id} must be a list")
        result[key] = []
        for entry in entries:
            if not isinstance(entry, dict):
                raise TypeError(f"{category} tag for book {book.id} must be an object")
            name, slug = entry.get("tag"), entry.get("tagSlug")
            if not isinstance(name, str) or not isinstance(slug, str):
                raise TypeError(f"{category} tag name and slug for book {book.id} must be strings")
            if not name.strip() or not slug.strip():
                raise ValueError(f"Invalid {category} tag name or slug for book {book.id}")
            result[key].append({"name": name, "slug": slug})
    return result


class ActivityItem(BaseModel):
    id: int
    event: str
    data: dict[str, Any]  # Retains raw userBook progress/edition metadata
    book_id: int | None = Field(None, alias="book_id")
    created_at: str = Field(..., alias="created_at")
    book: Book | None = None


class HardcoverActivityResponse(BaseModel):
    activities: list[ActivityItem] = Field(default_factory=list)
