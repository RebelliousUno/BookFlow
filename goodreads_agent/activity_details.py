import math
from typing import Any


def _slate_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(_slate_text(child) for child in value)
    if isinstance(value, dict):
        if "text" in value:
            if not isinstance(value["text"], str):
                raise ValueError("Review Slate text must be a string")
            return value["text"]
        if "document" in value:
            return _slate_text(value["document"])
        if "children" in value:
            children = value["children"]
            if not isinstance(children, list):
                raise ValueError("Review Slate children must be a list")
            separator = "\n" if value.get("object") == "document" else ""
            return separator.join(_slate_text(child) for child in children)
        if not value:
            return ""
    raise ValueError("Unsupported review Slate format")


def activity_details(data: dict[str, Any]) -> dict[str, Any]:
    user_book = data.get("userBook")
    if user_book is None:
        user_book = {}
    if not isinstance(user_book, dict):
        raise ValueError("Activity userBook must be an object")

    raw_rating = user_book.get("rating")
    rating = None
    if raw_rating is not None:
        if isinstance(raw_rating, bool) or not isinstance(raw_rating, (int, float, str)):
            raise ValueError(f"Invalid rating: {raw_rating!r}")
        try:
            rating = float(raw_rating)
        except ValueError as exc:
            raise ValueError(f"Invalid rating: {raw_rating!r}") from exc
        if not math.isfinite(rating) or not 0 <= rating <= 5:
            raise ValueError(f"Rating must be between 0 and 5: {raw_rating!r}")

    review = user_book.get("review")
    if review is not None and not isinstance(review, str):
        raise ValueError("Activity review must be a string")
    if (not review or not review.strip()) and user_book.get("reviewSlate"):
        review = _slate_text(user_book["reviewSlate"])
    return {"rating": rating, "review": review if review and review.strip() else None}
