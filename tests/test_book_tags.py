import unittest

from goodreads_agent.hardcover_activities_models import Book, book_series_params, book_tag_params


class BookTagTests(unittest.TestCase):
    def test_extracts_all_series_and_optional_positions(self):
        book = Book.model_validate({
            "id": 1,
            "title": "Example",
            "book_series": [
                {"position": 1.5, "series": {"id": 10, "name": "A", "books_count": 3}},
                {"position": None, "series": {"id": 11, "name": "B", "books_count": 4}},
            ],
        })
        self.assertEqual(book_series_params(book), [
            {"id": 10, "name": "A", "position": 1.5},
            {"id": 11, "name": "B", "position": None},
        ])
        self.assertEqual(book_series_params(Book(id=2, title="Standalone")), [])

    def test_extracts_genres_and_moods_but_not_other_tags(self):
        book = Book(
            id=1,
            title="Example",
            cached_tags={
                "Genre": [{"tag": "Fantasy", "tagSlug": "fantasy"}],
                "Mood": [{"tag": "Adventurous", "tagSlug": "adventurous"}],
                "Tag": [{"tag": "Other", "tagSlug": "other"}],
            },
        )
        self.assertEqual(
            book_tag_params(book),
            {
                "genres": [{"name": "Fantasy", "slug": "fantasy"}],
                "moods": [{"name": "Adventurous", "slug": "adventurous"}],
            },
        )

    def test_missing_categories_are_empty(self):
        self.assertEqual(
            book_tag_params(Book(id=1, title="Example", cached_tags=None)),
            {"genres": [], "moods": []},
        )

    def test_invalid_tag_data_is_reported(self):
        for tags in ({"Genre": {}}, {"Mood": [{"tag": "Happy"}]}):
            with self.subTest(tags=tags), self.assertRaises(TypeError):
                book_tag_params(Book(id=1, title="Example", cached_tags=tags))

        with self.assertRaises(ValueError):
            book_tag_params(Book(id=1, title="Example", cached_tags={
                "Genre": [{"tag": "", "tagSlug": "fantasy"}]
            }))


if __name__ == "__main__":
    unittest.main()
