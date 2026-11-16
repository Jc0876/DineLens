"""Observable text signals with offsets into the existing canonical text."""
from __future__ import annotations

import re

VERSION = "review-signals-1"

CONTACT = re.compile(r"(?:加|联系|私聊|私信)(?:我)?(?:微信|微(?!辣)|薇|v信|vx|v|wechat)", re.I)
REVIEW_ACTION = re.compile(r"(?:写|代写|刷|出售|卖|招人写|帮忙写)(?:个|条)?(?:好评|评论|评价|点评|评)")
REWARD = re.compile(r"返现|返钱|返红包|有礼|送礼|免单|赠品|送饮料|送甜点")
REPORTED = re.compile(r"怀疑|听说|拒绝|抵制|不要|别信|不接|没有参加|没参加|让我|要求我")
DISCLOSURE = re.compile(
    r"商业合作|品牌合作|广告合作|推广合作|商单|赞助|"
    r"(?:商家|店家|品牌)(?:邀请|赠餐|免单|提供餐食)|餐食由(?:商家|店家|品牌)提供")
INVITATION = re.compile(r"受邀|邀请.{0,8}(?:探店|体验|试吃)")
SELF_DISCLOSURE = re.compile(
    r"(?:我|本次|此次|这次|本篇|本文|本视频|本探店).{0,8}(?:品牌合作|商业合作|广告合作|商单)|"
    r"餐食由(?:商家|店家|品牌)提供|(?:商家|店家|品牌)(?:邀请我|为我赠餐|为我免单)")
NEGATION = re.compile(r"不(?:是|算|怎么|太|够).{0,5}(?:好吃|好|满意|推荐|值得)")
PRAISE = re.compile(r"服务真好|真棒|太棒了|真贴心|五星服务|great|wonderful", re.I)
COMPLAINT = re.compile(r"等了|等到|小时|没上菜|还没|难吃|失望|waited|waiting|neverarrived", re.I)
SENTENCE_BREAK = re.compile(r"[。！？.!?;；\n]")


def validate_review_batch(reviews):
    """Require unique IDs and a single source/branch after engine validation."""
    if not isinstance(reviews, (list, tuple)) or any(not isinstance(row, dict) for row in reviews):
        raise ValueError("Batch reviews must be a sequence of review objects")
    ids = [row.get("review_id") for row in reviews]
    if any(not isinstance(value, str) or not value for value in ids):
        raise ValueError("Batch reviews require nonempty string review_id values")
    if len(ids) != len(set(ids)):
        raise ValueError("Batch reviews must already be identity-deduplicated")
    if any(not isinstance(row.get("source"), str) or not row["source"].strip() for row in reviews):
        raise ValueError("Batch source must be a nonempty string")
    if any(row.get("polarity") is not None and (not isinstance(row["polarity"], str) or
           row["polarity"] not in {"positive", "negative", "mixed", "neutral", "unknown"}) for row in reviews):
        raise ValueError("Invalid polarity hint")
    scopes = {(row.get("source"), str(row.get("poi_id") or "")) for row in reviews}
    if len(scopes) > 1 or any(not source or not poi for source, poi in scopes):
        raise ValueError("Batch reviews must belong to one source and branch")
    if any(not isinstance(row.get("content"), str) for row in reviews):
        raise ValueError("Batch content must be canonical text")


def _detection_view(text):
    characters, positions = [], []
    for index, character in enumerate(text):
        if SENTENCE_BREAK.fullmatch(character):
            characters.append("\n")
            positions.append(index)
        elif character == "➕":
            characters.append("加")
            positions.append(index)
        elif character.isalnum():
            for folded in character.casefold():
                characters.append(folded)
                positions.append(index)
    return "".join(characters), positions


def _combined_span(left, right, text, max_gap=80):
    start, end = min(left.start(), right.start()), max(left.end(), right.end())
    if end - start > max_gap or "\n" in text[start:end]:
        return None
    return start, end


def detect_text_signals(text):
    """Return candidates and disclosures, independently of exclusion decisions.

    ``text`` is normalized by analysis.normalized_text before calling here.
    The compact detection view is never used as report evidence.
    """
    if not isinstance(text, str):
        raise TypeError("Expected canonical text")
    view, positions = _detection_view(text)
    signals, seen = [], set()

    def add(code, start, end, category, review_required=False, stance=None):
        if start == end:
            return
        begin, finish = positions[start], positions[end - 1] + 1
        key = code, begin, finish
        if key in seen:
            return
        seen.add(key)
        item = {"code": code, "category": category, "start": begin, "end": finish,
                "requires_semantic_review": review_required, "method": "rules"}
        if stance:
            item["stance"] = stance
        signals.append(item)

    actions = list(REVIEW_ACTION.finditer(view))
    contacts = list(CONTACT.finditer(view)) + list(REWARD.finditer(view))
    for action in actions:
        for contact in contacts:
            span = _combined_span(action, contact, view)
            if span:
                start, end = span
                clause_start = view.rfind("\n", 0, start) + 1
                reported = bool(REPORTED.search(view[clause_start:end]))
                add("PROMOTION_VARIANT", start, end, "promotion", True,
                    "reported_or_negated" if reported else "unspecified")

    disclosures = list(DISCLOSURE.finditer(view))
    invitations = list(INVITATION.finditer(view))
    affirmed_disclosures = []
    for match in disclosures:
        clause_start = view.rfind("\n", 0, match.start()) + 1
        clause_end = view.find("\n", match.end())
        clause = view[clause_start:clause_end if clause_end >= 0 else len(view)]
        prefix = view[clause_start:match.start()]
        reported = REPORTED.search(prefix) or re.search(r"(?:没有|不是|并非|无|未).{0,3}$", prefix)
        if reported or not SELF_DISCLOSURE.search(clause):
            add("COMMERCIAL_MENTION", match.start(), match.end(), "disclosure",
                stance="reported_or_negated" if reported else "unspecified")
        else:
            affirmed_disclosures.append(match)
            add("COMMERCIAL_DISCLOSURE", match.start(), match.end(), "disclosure")
    for match in invitations:
        add("INVITATION_MENTION", match.start(), match.end(), "disclosure")
    for match in NEGATION.finditer(view):
        add("NEGATION_SCOPE", match.start(), match.end(), "sentiment", True)
    for praise in PRAISE.finditer(view):
        for complaint in COMPLAINT.finditer(view):
            span = _combined_span(praise, complaint, view, max_gap=120)
            if span:
                add("SARCASM_CANDIDATE", *span, "sentiment", True)

    signals.sort(key=lambda item: (item["start"], item["end"], item["code"]))
    disclosure = "not_observed"
    if affirmed_disclosures:
        disclosure = "self_reported_commercial"
    elif disclosures:
        disclosure = "mentioned_unverified"
    elif invitations:
        disclosure = "invitation_mention"
    return {"signals": signals, "commercial_disclosure": disclosure,
            "requires_semantic_review": any(item["requires_semantic_review"] for item in signals)}
