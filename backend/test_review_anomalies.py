from datetime import datetime, timezone
import json
import unittest

from .review_anomalies import analyse_anomalies
from .test_review_similarity import review

NOW = datetime(2026, 11, 15, tzinfo=timezone.utc)


class ReviewAnomalyTests(unittest.TestCase):
    def test_concentrated_batch_has_descriptive_counts_and_coverage(self):
        rows = [review(str(i), rating=5, date="2026-11-01", raw={"author_id": "internal-account"}) for i in range(6)]
        result = analyse_anomalies(rows, now=NOW)
        self.assertEqual(result["rating_patterns"]["high_rating_share"], 1)
        self.assertEqual(result["rating_patterns"]["entropy_bits"], 0)
        self.assertEqual(result["temporal_patterns"]["max_window"]["count"], 6)
        self.assertEqual(result["temporal_patterns"]["status"], "limited")
        self.assertIn("TIMEZONE_ASSUMED_UTC", result["temporal_patterns"]["limitations"])
        self.assertNotIn("internal-account", json.dumps(result))
        self.assertNotIn("decision", result)
        self.assertEqual(result["author_patterns"]["repeated_author_ids"], 1)

    def test_dates_missing_invalid_future_and_known_offset(self):
        rows = [review("a", date=None), review("b", date="bad"), review("c", date="2030-01-01"),
                review("d", date="2026-11-01T10:00:00+08:00")]
        time = analyse_anomalies(rows, now=NOW)["temporal_patterns"]
        self.assertEqual((time["missing_dates"], time["invalid_dates"], time["future_dates_excluded"], time["valid_dates"]), (1, 1, 1, 1))
        self.assertEqual(time["assumed_timezone_dates"], 0)
        ancient = analyse_anomalies([review("a", date="0001-01-01")], now=NOW)["temporal_patterns"]
        self.assertEqual(ancient["max_window"]["start"], "0001-01-01")

    def test_valid_rating_population_and_empty_statistics(self):
        rows = [review(str(i), rating=value) for i, value in enumerate((0, 1, 4.5, 5, True, "NaN", None))]
        ratings = analyse_anomalies(rows, now=NOW)["rating_patterns"]
        self.assertEqual(ratings["valid_count"], 3)
        self.assertEqual(ratings["high_rating_share"], 2 / 3)
        empty = analyse_anomalies([], now=NOW)
        self.assertIsNone(empty["rating_patterns"]["high_rating_share"])
        self.assertIsNone(empty["rating_patterns"]["entropy_bits"])
        self.assertEqual(empty["temporal_patterns"]["status"], "unavailable")
        json.dumps(empty, allow_nan=False)

    def test_raw_ids_support_dict_json_and_missing_values(self):
        raw_values = ({"author_id": "a"}, '{"author_id":"a"}', "{bad", {"author_id": 0}, {"author_id": True}, None)
        rows = [review(str(i), raw=value, author="same nickname") for i, value in enumerate(raw_values)]
        result = analyse_anomalies(rows, now=NOW)["author_patterns"]
        self.assertEqual(result["known_author_reviews"], 2)
        self.assertEqual(result["distinct_source_author_ids"], 1)

    def test_rolling_windows_and_group_intersections(self):
        rows = [review("a", date="2026-11-01", rating=5, raw={"author_id": 11}),
                review("b", date="2026-11-03", rating=4, raw={"author_id": 12}),
                review("c", date="2026-11-06", rating=5)]
        group = {"group_id": "g", "method": "semantic_embedding", "review_ids": ["a", "b"], "informational_only": False}
        result = analyse_anomalies(rows, similarity_groups=[group], now=NOW)
        self.assertEqual(result["temporal_patterns"]["max_window"]["count"], 2)
        intersection = result["group_intersections"][0]
        self.assertEqual(intersection["distinct_source_author_ids"], 2)
        self.assertEqual(intersection["high_ratings"], 1)
        self.assertEqual(intersection["max_window"]["share"], 1)

    def test_confirmed_publish_coverage_and_holiday_activity(self):
        rows = [review(str(i), date="2026-10-01T12:00:00Z", rating=5) for i in range(5)]
        result = analyse_anomalies(rows, sample_complete=True, date_semantics="published", now=NOW)
        self.assertEqual(result["temporal_patterns"]["status"], "available")
        self.assertEqual(result["historical_comparison"]["reason"], "COMPARABLE_HISTORY_REQUIRED")
        self.assertNotIn("is_fake", json.dumps(result))

    def test_scope_parameters_and_group_references(self):
        with self.assertRaises(ValueError):
            analyse_anomalies([review("a"), review("b", source="baidu")], now=NOW)
        with self.assertRaises(ValueError):
            analyse_anomalies([], window_days=0, now=NOW)
        with self.assertRaises(ValueError):
            analyse_anomalies([], high_rating=float("nan"), now=NOW)
        with self.assertRaises(ValueError):
            analyse_anomalies([review("a")], similarity_groups=[{"review_ids": ["other"]}], now=NOW)

    def test_cancellation(self):
        def cancel():
            raise InterruptedError()
        with self.assertRaises(InterruptedError):
            analyse_anomalies([review("a")], cancel_check=cancel, now=NOW)
