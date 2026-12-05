import json
import unittest

from .review_similarity import analyse_similarity


def review(review_id, content=None, **extra):
    return {"review_id": review_id, "source": "amap", "poi_id": "p1",
            "content": content or ("这家餐厅的食物和环境评价需要结合实际用餐情况分析" + review_id), **extra}


class ReviewSimilarityTests(unittest.TestCase):
    def test_exact_matches_are_distinct_reviews_and_short_matches_informational(self):
        result = analyse_similarity([review("a", "好吃"), review("b", "好吃")])
        self.assertEqual(result["reviews"], 2)
        self.assertEqual(len(result["groups"]), 1)
        self.assertTrue(result["groups"][0]["informational_only"])
        self.assertEqual(result["semantic"]["reason"], "NO_ELIGIBLE_TEXT")

    def test_lexical_candidate_is_deterministic(self):
        rows = [review("a"), review("b")]
        first = analyse_similarity(rows)
        self.assertTrue(any(g["method"] == "character_ngram" for g in first["groups"]))
        self.assertEqual(first, analyse_similarity(list(reversed(rows))))

    def test_semantic_paraphrase_and_no_transitive_chain(self):
        rows = [review("a"), review("b"), review("c")]
        vectors = {"a": [1, 0], "b": [.9, .43589], "c": [.62, .78460]}
        result = analyse_similarity(rows, embeddings=vectors, semantic_threshold=.85)
        groups = [g for g in result["groups"] if g["method"] == "semantic_embedding"]
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["review_ids"], ["a", "b"])
        self.assertEqual(result, analyse_similarity(list(reversed(rows)), embeddings=vectors, semantic_threshold=.85))
        self.assertNotIn('"content"', json.dumps(result))

    def test_opposite_sentiment_is_not_merged_by_embedding(self):
        rows = [review("a", polarity="positive"), review("b", polarity="negative")]
        result = analyse_similarity(rows, embeddings={"a": [1, 0], "b": [1, 0]})
        self.assertEqual(result["groups"], [])
        self.assertEqual(result["opposing_sentiment_pairs"], 1)

    def test_invalid_and_partial_vectors_preserve_lexical_detection(self):
        rows = [review("a"), review("b")]
        for vectors in ({"a": [0, 0]}, {"a": [float("nan")]}, {"a": [1], "b": [1, 2]}, {"a": [True]}):
            result = analyse_similarity(rows, embeddings=vectors)
            self.assertEqual(result["semantic"]["status"], "unavailable")
            self.assertTrue(result["groups"])
            json.dumps(result, allow_nan=False)
        partial = analyse_similarity(rows, embeddings={"a": [1, 0]})
        self.assertEqual(partial["semantic"]["status"], "partial")

    def test_scope_identity_and_parameter_validation(self):
        for rows in ([review("a"), review("a")], [review("a"), review("b", poi_id="other")]):
            with self.assertRaises(ValueError):
                analyse_similarity(rows)
        for rows in ([None], (r for r in []), [review("a", source={})]):
            with self.assertRaises(ValueError):
                analyse_similarity(rows)
        for value in (float("nan"), 0, 1.1, True):
            with self.assertRaises(ValueError):
                analyse_similarity([], semantic_threshold=value)

    def test_empty_and_pairwise_limit(self):
        self.assertEqual(analyse_similarity([])["groups"], [])
        result = analyse_similarity([review(str(i)) for i in range(5)], max_pairwise_reviews=3)
        self.assertEqual(result["compared_pairs"], 0)
        self.assertEqual(result["lexical"]["reason"], "PAIRWISE_LIMIT_EXCEEDED")
        duplicates = analyse_similarity([review(str(i), "same") for i in range(500)])
        self.assertEqual(duplicates["groups"][0]["size"], 500)
        self.assertEqual(duplicates["compared_pairs"], 0)

    def test_cancellation_propagates(self):
        def cancel():
            raise InterruptedError()
        with self.assertRaises(InterruptedError):
            analyse_similarity([review("a"), review("b")], cancel_check=cancel)
