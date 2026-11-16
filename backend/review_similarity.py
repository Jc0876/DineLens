"""Batch-local similarity candidates, with complete-link grouping."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
import math

from .review_signals import validate_review_batch

VERSION = "review-similarity-1"


def _ngrams(text, width=3):
    compact = "".join(char for char in text.casefold() if char.isalnum())
    return {compact[index:index + width] for index in range(max(0, len(compact) - width + 1))}


def _opposing(left, right):
    return {left.get("polarity"), right.get("polarity")} == {"positive", "negative"}


def _group(method, members, similarity, informational=False):
    members = sorted(members)
    digest = hashlib.sha256(json.dumps([method, members]).encode()).hexdigest()[:16]
    return {"group_id": "group_" + digest, "method": method, "review_ids": members,
            "size": len(members), "min_similarity": round(similarity, 6),
            "informational_only": informational}


def _groups(ids, scores, threshold, method, *, informational=False):
    clusters = []
    for review_id in sorted(ids):
        for cluster in clusters:
            if all(scores.get(tuple(sorted((review_id, member))), -1) >= threshold for member in cluster):
                cluster.append(review_id)
                break
        else:
            clusters.append([review_id])
    result = []
    for members in clusters:
        if len(members) < 2:
            continue
        similarities = [scores[tuple(sorted((left, right)))]
                        for index, left in enumerate(members) for right in members[index + 1:]]
        result.append(_group(method, members, min(similarities), informational))
    return result


def _vectors(ids, embeddings, cancel_check):
    if embeddings is None:
        return {}, {"status": "unavailable", "reason": "EMBEDDINGS_NOT_CONFIGURED", "vectors": 0}
    if not isinstance(embeddings, dict):
        return {}, {"status": "unavailable", "reason": "INVALID_EMBEDDINGS", "vectors": 0}
    vectors, dimensions = {}, set()
    try:
        for review_id in ids:
            cancel_check()
            if review_id not in embeddings:
                continue
            values = embeddings[review_id]
            if not isinstance(values, (list, tuple)) or not values:
                raise ValueError("Empty embedding")
            if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
                raise ValueError("Invalid embedding value")
            norm = math.hypot(*values)
            if not math.isfinite(norm) or norm == 0:
                raise ValueError("Invalid embedding norm")
            dimensions.add(len(values))
            vectors[review_id] = [value / norm for value in values]
        if len(dimensions) > 1:
            raise ValueError("Embedding dimensions differ")
    except ValueError:
        return {}, {"status": "unavailable", "reason": "INVALID_EMBEDDINGS", "vectors": 0}
    if not vectors:
        return {}, {"status": "unavailable", "reason": "NO_MATCHING_EMBEDDINGS", "vectors": 0}
    return vectors, {"status": "available" if len(vectors) == len(ids) else "partial",
                     "reason": None if len(vectors) == len(ids) else "MISSING_EMBEDDINGS",
                     "vectors": len(vectors), "dimension": next(iter(dimensions))}


def analyse_similarity(reviews, *, embeddings=None, lexical_threshold=0.80,
                       semantic_threshold=0.90, min_text_length=20, max_pairwise_reviews=200,
                       cancel_check=lambda: None):
    """Consume canonical, identity-deduplicated reviews from one branch.

    Embeddings are an optional ID-to-vector mapping. Output contains only IDs
    and aggregate similarities. Short exact matches are informational groups.
    """
    validate_review_batch(reviews)
    for threshold in (lexical_threshold, semantic_threshold):
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not math.isfinite(threshold) or not 0 < threshold <= 1:
            raise ValueError("Similarity thresholds must be in (0, 1]")
    if isinstance(min_text_length, bool) or not isinstance(min_text_length, int) or min_text_length < 3:
        raise ValueError("min_text_length must be an integer of at least 3")
    if isinstance(max_pairwise_reviews, bool) or not isinstance(max_pairwise_reviews, int) or max_pairwise_reviews < 2:
        raise ValueError("max_pairwise_reviews must be an integer of at least 2")
    by_id = {row["review_id"]: row for row in reviews}
    exact = defaultdict(list)
    for review_id, row in by_id.items():
        cancel_check()
        if row["content"].strip():
            exact[row["content"].casefold()].append(review_id)
    groups = []
    for content, ids in sorted(exact.items()):
        cancel_check()
        if len(ids) > 1:
            groups.append(_group("normalized_exact", ids, 1.0, len(content) < min_text_length))
    eligible = sorted(rid for rid, row in by_id.items() if len(row["content"].strip()) >= min_text_length)
    result = {"groups": groups, "reviews": len(reviews), "eligible_reviews": len(eligible),
              "compared_pairs": 0, "opposing_sentiment_pairs": 0,
              "parameters": {"lexical_threshold": lexical_threshold, "semantic_threshold": semantic_threshold,
                             "min_text_length": min_text_length, "max_pairwise_reviews": max_pairwise_reviews}}
    if len(eligible) > max_pairwise_reviews:
        result.update(lexical={"status": "unavailable", "reason": "PAIRWISE_LIMIT_EXCEEDED"},
                      semantic={"status": "unavailable", "reason": "PAIRWISE_LIMIT_EXCEEDED", "vectors": 0})
        return result
    if not eligible:
        result.update(lexical={"status": "available", "reason": None},
                      semantic={"status": "unavailable", "reason": "NO_ELIGIBLE_TEXT", "vectors": 0})
        return result
    grams = {rid: _ngrams(by_id[rid]["content"]) for rid in eligible}
    vectors, semantic_status = _vectors(eligible, embeddings, cancel_check)
    lexical_scores, semantic_scores = {}, {}
    for index, left in enumerate(eligible):
        for right in eligible[index + 1:]:
            cancel_check()
            result["compared_pairs"] += 1
            if _opposing(by_id[left], by_id[right]):
                result["opposing_sentiment_pairs"] += 1
                continue
            pair = left, right
            union = grams[left] | grams[right]
            lexical_scores[pair] = len(grams[left] & grams[right]) / len(union) if union else 0.0
            if left in vectors and right in vectors:
                semantic_scores[pair] = max(-1.0, min(1.0, sum(a * b for a, b in zip(vectors[left], vectors[right]))))
    groups.extend(_groups(eligible, lexical_scores, lexical_threshold, "character_ngram"))
    groups.extend(_groups(sorted(vectors), semantic_scores, semantic_threshold, "semantic_embedding"))
    result.update(groups=sorted(groups, key=lambda group: (group["method"], group["review_ids"])),
                  lexical={"status": "available", "reason": None}, semantic=semantic_status)
    return result
