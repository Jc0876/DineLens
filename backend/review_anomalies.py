"""Descriptive batch patterns with explicit coverage and timestamp assumptions."""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone
import json
import math
import re

from .review_signals import validate_review_batch

VERSION = "review-anomalies-1"


def _author_id(row):
    value = row.get("source_author_id")
    if value is None:
        raw = row.get("raw", {})
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except ValueError:
                raw = {}
        value = raw.get("author_id") if isinstance(raw, dict) else None
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    value = str(value).strip()
    return value if value not in {"", "0", "-1", "None", "null"} else None


def _timezone_known(value):
    if isinstance(value, datetime):
        return value.utcoffset() is not None
    return bool(re.fullmatch(r"\d{10,}(?:\.\d+)?", str(value)) or
                re.search(r"(?:Z|[+-]\d\d:\d\d)$", str(value)))


def _window(counts, days, cancel_check):
    ordered = sorted(counts)
    total = sum(counts.values())
    left, count, best = 0, 0, None
    for day in ordered:
        cancel_check()
        count += counts[day]
        start = date.fromordinal(max(1, day.toordinal() - days + 1))
        while ordered[left] < start:
            count -= counts[ordered[left]]
            left += 1
        if best is None or count > best["count"]:
            best = {"start": start.isoformat(), "end": day.isoformat(), "count": count,
                    "share": count / total, "window_days": days}
    return best


def analyse_anomalies(reviews, *, similarity_groups=(), high_rating=4.5, window_days=3,
                      sample_complete=False, date_semantics="unconfirmed", timezone_confirmed=False,
                      now=None, cancel_check=lambda: None):
    """Describe one sampled branch batch without inferring fake-review labels."""
    from .analysis import parse_date, rating_value

    validate_review_batch(reviews)
    if isinstance(high_rating, bool) or not isinstance(high_rating, (int, float)) or not math.isfinite(high_rating) or not 1 <= high_rating <= 5:
        raise ValueError("high_rating must be in [1, 5]")
    if isinstance(window_days, bool) or not isinstance(window_days, int) or not 1 <= window_days <= 366:
        raise ValueError("window_days must be an integer in [1, 366]")
    if not isinstance(sample_complete, bool) or not isinstance(timezone_confirmed, bool):
        raise ValueError("Coverage declarations must be boolean")
    if date_semantics not in {"unconfirmed", "published", "updated", "collected"}:
        raise ValueError("Unknown date semantics")
    now = now or datetime.now(timezone.utc)
    if now.utcoffset() is None:
        raise ValueError("now must include a timezone")
    ratings, dates, authors, by_id = {}, {}, {}, {}
    missing_dates, invalid_dates, future_dates, assumed_timezone = 0, 0, 0, 0
    for row in reviews:
        cancel_check()
        review_id = row["review_id"]
        by_id[review_id] = row
        rating = rating_value(row)
        if rating is not None:
            ratings[review_id] = rating
        raw_date = row.get("date")
        date = parse_date(raw_date)
        if raw_date in (None, ""):
            missing_dates += 1
        elif date is None:
            invalid_dates += 1
        elif date > now + timedelta(days=1):
            future_dates += 1
        else:
            dates[review_id] = date.date()
            assumed_timezone += not _timezone_known(raw_date)
        author_id = _author_id(row)
        if author_id is not None:
            authors[review_id] = author_id
    histogram = Counter(format(rating, "g") for rating in ratings.values())
    day_counts = Counter(dates.values())
    author_counts = Counter(authors.values())
    repeated = [count for count in author_counts.values() if count > 1]
    limitations = []
    if not sample_complete:
        limitations.append("SAMPLED_INPUT_WITH_UNKNOWN_COVERAGE")
    if date_semantics != "published":
        limitations.append("PUBLISH_TIME_SEMANTICS_UNCONFIRMED")
    if assumed_timezone and not timezone_confirmed:
        limitations.append("TIMEZONE_ASSUMED_UTC")
    temporal = {"status": "limited" if limitations else "available", "limitations": limitations,
                "basis": "parsed_utc_calendar_days", "valid_dates": len(dates),
                "missing_dates": missing_dates, "invalid_dates": invalid_dates,
                "future_dates_excluded": future_dates, "assumed_timezone_dates": assumed_timezone,
                "daily_counts": [{"date": day.isoformat(), "count": count} for day, count in sorted(day_counts.items())],
                "max_window": _window(day_counts, window_days, cancel_check)}
    if not dates:
        temporal.update(status="unavailable", reason="NO_VALID_DATES")
    count = len(ratings)
    rating_patterns = {"valid_count": count, "invalid_or_missing_count": len(reviews) - count,
                       "distribution": dict(sorted(histogram.items(), key=lambda item: float(item[0]))),
                       "high_rating_threshold": high_rating,
                       "high_rating_share": sum(value >= high_rating for value in ratings.values()) / count if count else None,
                       "largest_rating_share": max(histogram.values()) / count if count else None,
                       "entropy_bits": -sum((n / count) * math.log2(n / count) for n in histogram.values()) if count else None}
    intersections = []
    for group in similarity_groups:
        cancel_check()
        if group.get("informational_only"):
            continue
        ids = group.get("review_ids", [])
        if len(ids) != len(set(ids)) or any(review_id not in by_id for review_id in ids):
            raise ValueError("Similarity group references must belong to this batch")
        group_days = Counter(dates[rid] for rid in ids if rid in dates)
        group_authors = Counter(authors[rid] for rid in ids if rid in authors)
        intersections.append({"group_id": group["group_id"], "method": group["method"], "size": len(ids),
                              "dated_reviews": sum(group_days.values()),
                              "max_window": _window(group_days, window_days, cancel_check),
                              "valid_ratings": sum(rid in ratings for rid in ids),
                              "high_ratings": sum(ratings.get(rid, 0) >= high_rating for rid in ids),
                              "known_author_reviews": sum(group_authors.values()),
                              "distinct_source_author_ids": len(group_authors)})
    return {"population": "all_validated_unique_reviews_before_content_screening",
            "reviews": len(reviews), "rating_patterns": rating_patterns, "temporal_patterns": temporal,
            "author_patterns": {"known_author_reviews": len(authors), "distinct_source_author_ids": len(author_counts),
                                "repeated_author_ids": len(repeated), "reviews_with_repeated_author": sum(repeated),
                                "identity_scope": "source_provided_ids_within_batch"},
            "group_intersections": sorted(intersections, key=lambda item: item["group_id"]),
            "historical_comparison": {"status": "unavailable", "reason": "COMPARABLE_HISTORY_REQUIRED"}}
