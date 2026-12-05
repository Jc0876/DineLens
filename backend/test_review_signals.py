import unittest

from .analysis import normalized_text
from .review_signals import detect_text_signals


class ReviewSignalTests(unittest.TestCase):
    def detect(self, text):
        text = normalized_text(text)
        result = detect_text_signals(text)
        for signal in result["signals"]:
            self.assertTrue(0 <= signal["start"] < signal["end"] <= len(text))
        return text, result

    def test_obfuscated_offer_has_literal_evidence_offsets(self):
        text, result = self.detect("🍜环境很好，➕\u200b薇 写 评 有 礼。")
        offers = [item for item in result["signals"] if item["code"] == "PROMOTION_VARIANT"]
        self.assertTrue(offers)
        self.assertTrue(result["requires_semantic_review"])
        self.assertIn("➕\u200b薇", text[offers[0]["start"]:offers[0]["end"]])
        self.assertNotIn("decision", result)

    def test_normal_payment_and_positive_review_have_no_offer(self):
        for text in ("微信付款很方便，食物很好吃。", "加微辣更好吃。", "食物很好，但服务很慢。"):
            _, result = self.detect(text)
            self.assertNotIn("PROMOTION_VARIANT", [s["code"] for s in result["signals"]])

    def test_reported_offer_preserves_its_stance(self):
        _, result = self.detect("店员要求我加微信写好评返现，我拒绝了。")
        offers = [s for s in result["signals"] if s["code"] == "PROMOTION_VARIANT"]
        self.assertTrue(offers)
        self.assertEqual(offers[0]["stance"], "reported_or_negated")

    def test_sentiment_review_candidates(self):
        _, negative = self.detect("不是很好吃。")
        self.assertIn("NEGATION_SCOPE", [s["code"] for s in negative["signals"]])
        _, sarcastic = self.detect("服务真好，等了两小时还没上菜。")
        self.assertIn("SARCASM_CANDIDATE", [s["code"] for s in sarcastic["signals"]])
        _, english = self.detect("Great, another hour waiting for our food.")
        self.assertIn("SARCASM_CANDIDATE", [s["code"] for s in english["signals"]])

    def test_disclosure_and_general_invitation_are_separate(self):
        _, disclosed = self.detect("品牌合作，餐食由商家提供。")
        self.assertEqual(disclosed["commercial_disclosure"], "self_reported_commercial")
        self.assertFalse(disclosed["requires_semantic_review"])
        _, invited = self.detect("受邀体验，环境很好。")
        self.assertEqual(invited["commercial_disclosure"], "invitation_mention")
        _, friends = self.detect("朋友请我吃饭，味道不错。")
        self.assertEqual(friends["commercial_disclosure"], "not_observed")
        _, denied = self.detect("没有品牌合作，我是自费吃饭。")
        self.assertEqual(denied["commercial_disclosure"], "mentioned_unverified")
        self.assertNotIn("COMMERCIAL_DISCLOSURE", [s["code"] for s in denied["signals"]])
        _, mention = self.detect("广告合作太多，体验一般。")
        self.assertEqual(mention["commercial_disclosure"], "mentioned_unverified")
        _, self_report = self.detect("本次是品牌合作，分享一下用餐体验。")
        self.assertEqual(self_report["commercial_disclosure"], "self_reported_commercial")

    def test_sentence_boundaries_do_not_join_unrelated_offers(self):
        _, result = self.detect("请加微信。有人要求写好评。")
        self.assertNotIn("PROMOTION_VARIANT", [s["code"] for s in result["signals"]])

    def test_empty_text_and_repeated_calls(self):
        self.assertEqual(detect_text_signals("")["signals"], [])
        self.assertEqual(detect_text_signals("写好评返现"), detect_text_signals("写好评返现"))
