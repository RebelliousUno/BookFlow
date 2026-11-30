import unittest

from goodreads_agent.activity_details import activity_details


class ActivityDetailsTests(unittest.TestCase):
    def test_extracts_decimal_and_zero_ratings(self):
        for value, expected in (("4.5", 4.5), (0, 0.0), (5, 5.0)):
            with self.subTest(value=value):
                self.assertEqual(activity_details({"userBook": {"rating": value}})["rating"], expected)

    def test_rejects_invalid_ratings(self):
        for value in (True, -1, 5.1, "NaN", "bad"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                activity_details({"userBook": {"rating": value}})

    def test_slate_review_preserves_paragraphs_and_spans(self):
        data = {
            "userBook": {
                "reviewSlate": {
                    "document": {
                        "object": "document",
                        "children": [
                            {"children": [{"text": "Great "}, {"text": "book"}]},
                            {"children": [{"text": "Second paragraph"}]},
                        ],
                    }
                }
            }
        }
        self.assertEqual(activity_details(data)["review"], "Great book\nSecond paragraph")

    def test_plain_review_takes_precedence_and_absent_values_are_omitted(self):
        self.assertEqual(
            activity_details({"userBook": {"review": "Nice", "reviewSlate": {}}}),
            {"rating": None, "review": "Nice"},
        )
        self.assertEqual(activity_details({"userBook": {}}), {"rating": None, "review": None})
        self.assertEqual(activity_details({"userBook": {"review": "  "}})["review"], None)

    def test_rejects_unknown_slate_shape(self):
        with self.assertRaises(ValueError):
            activity_details({"userBook": {"reviewSlate": {"unexpected": "value"}}})


if __name__ == "__main__":
    unittest.main()
