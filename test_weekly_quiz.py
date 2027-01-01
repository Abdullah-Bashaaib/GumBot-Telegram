import io
import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import content as c
import publish_content as p
import weekly_quiz as w

DAY = date(2027, 1, 1)
NOW = datetime(2027, 1, 1, 20, 0, tzinfo=w.YEMEN)
MON = date(2026, 12, 28)


def receipt(kind, day=MON, post=None, published=None):
    if post is None:
        post = c.dhikr_content(day)
    return {"version": 1, "kind": kind, "day": day.isoformat(),
            "published_at": (published or datetime.combine(day, datetime.min.time(),
                            w.YEMEN) + timedelta(hours=10)).isoformat(),
            "parts": [post] if isinstance(post, str) else post}


def zip_record(record):
    output = io.BytesIO()
    with ZipFile(output, "w") as z:
        z.writestr(w.RECEIPT, json.dumps(record))
    return output.getvalue()


def assert_payload(test, payload):
    opts = [item["text"] for item in payload["options"]]
    test.assertEqual(len(opts), 4)
    test.assertEqual(len(set(opts)), 4)
    test.assertEqual(len(payload["correct_option_ids"]), 1)
    test.assertIn(payload["correct_option_ids"][0], range(4))
    test.assertLessEqual(len(payload["question"]), 300)
    test.assertTrue(all(0 < len(x) <= 100 for x in opts))
    test.assertIn("المصدر</a>", payload["explanation"])
    test.assertIn("اختبر معلوماتك", payload["question"])
    test.assertEqual(payload["description"], "اختر الإجابة الصحيحة.")
    for text in (payload["question"], payload["description"], payload["explanation"]):
        for hint in ("منشور", "نُشر", "من القناة", "مراجعة الأسبوع"):
            test.assertNotIn(hint, text)
    test.assertTrue(payload["explanation"].startswith("الإجابة الصحيحة: "))
    return opts[payload["correct_option_ids"][0]]


class WeeklyQuizTests(unittest.TestCase):
    def test_week_is_saturday_to_friday(self):
        self.assertEqual(w.week_start(DAY), date(2026,12,26))
        self.assertEqual(w.week_start(MON), date(2026,12,26))
        self.assertEqual(w.week_start(date(2027,1,2)), date(2027,1,2))

    def test_dhikr_is_from_delivered_post(self):
        r = receipt("dhikr")
        payload = w.quiz_from_records(-1001, DAY, [r], now=NOW)
        answer = assert_payload(self, payload)
        self.assertIn(answer, w.plain(r["parts"][0]))
        self.assertNotIn("2026-12-28", payload["explanation"])
        self.assertIn(w.source_of(r["parts"][0]), payload["explanation"])

    def test_friday_note_is_eligible(self):
        r = receipt("friday", DAY, c.friday_content(DAY))
        payload = w.quiz_from_records(-1001, DAY, [r], now=NOW)
        answer = assert_payload(self, payload)
        self.assertIn(answer, w.plain(r["parts"][0]))

    def test_quran_uses_exact_posted_interpretation_or_surah(self):
        rows = [{"aya": i, "arabic_text": f"آية الاختبار {i}",
                 "translation": f"نص تفسير تجريبي مختلف للآية رقم {i}"}
                for i in range(1,5)]
        post = c.render_quran_part(1, "الفاتحة", 1, 4, rows, 1, 1, False)
        # Different verified posts supply similar answer choices, but never
        # a second answer within this post.
        records = [receipt("quran", MON, post)]
        for i in range(3):
            other = c.render_quran_part(2, "البقرة", i+1, i+1,
                [{"aya": i+1, "arabic_text": f"نص تجريبي {i}",
                  "translation": f"تفسير آخر موثق تجريبي رقم {i}"}], 1, 1, False)
            records.append(receipt("quran", MON+timedelta(days=i+1), other))
        payload = w.quiz_from_records(-1001, DAY, records, now=NOW)
        answer = assert_payload(self, payload)
        self.assertTrue(any(answer in w.plain(r["parts"][0]) for r in records))

    def test_hadith_uses_posted_grade_when_no_other_benefits(self):
        post = c.render_hadith({"id":"123","hadeeth":"نص حديث تجريبي",
             "grade":"صحيح","attribution":"متفق عليه","explanation":"شرح تجريبي",
             "reference":"مرجع تجريبي","hints":[]}, False)
        r = receipt("hadith", MON, post)
        payload = w.quiz_from_records(-1001, DAY, [r], now=NOW)
        self.assertEqual(assert_payload(self, payload), "صحيح")

    def test_all_question_styles_hide_publication_context(self):
        dhikr = [receipt("dhikr", MON + timedelta(days=i)) for i in range(5)]
        friday = [receipt("friday", DAY, c.friday_content(DAY))]
        quran = [receipt("quran", MON, c.render_quran_part(
            1, "الفاتحة", 1, 1, [{"aya": 1, "arabic_text": "آية تجريبية للاختبار",
            "translation": "تفسير تجريبي للآية لغرض الاختبار"}], 1, 1, False))]
        hadith = [receipt("hadith", MON, c.render_hadith({
            "id": "123", "hadeeth": "نص حديث تجريبي", "grade": "صحيح",
            "attribution": "متفق عليه", "explanation": "شرح تجريبي",
            "reference": "مرجع تجريبي", "hints": ["فائدة تجريبية من الحديث للاختبار"]}, False))]
        for group in (dhikr, friday, quran, hadith):
            entries = w.questions(group)
            self.assertTrue(entries)
            for _, question, _, _, _, _, _ in entries:
                for hint in ("منشور", "نُشر", "نفحة الجمعة", "مراجعة الأسبوع", "القناة"):
                    self.assertNotIn(hint, question)
        self.assertTrue(any("كم مرة" in row[1] for row in w.questions(dhikr)))
        self.assertTrue(any("تفسير" in row[1] for row in w.questions(quran)))
        self.assertTrue(any("فوائد" in row[1] for row in w.questions(hadith)))

    def test_ignores_outside_week_future_and_unpublished(self):
        old = receipt("dhikr", date(2026,12,25))
        future = receipt("dhikr", DAY, published=NOW+timedelta(hours=1))
        late = receipt("dhikr", DAY, published=NOW+timedelta(days=1))
        for r in (old, future, late, {"kind": "dhikr"}):
            self.assertFalse(w.valid_record(r, DAY, NOW))
        with self.assertRaises(ValueError):
            w.quiz_from_records(-1001, DAY, [old, future, late], now=NOW)

    def test_load_only_successful_workflow_receipts(self):
        good = {"id": 1, "workflow_id": w.WORKFLOW_ID, "head_branch": w.BRANCH, "conclusion":"success"}
        bad = {**good,"id":2,"conclusion":"failure"}
        wrong = {**good,"id":3,"head_branch":"other"}
        def api(endpoint):
            if "/workflows/" in endpoint:
                return {"workflow_runs":[good,bad,wrong]}
            if "/runs/1/artifacts" in endpoint:
                return {"artifacts":[{"name":"weekly-receipt-1","id":10,"expired":False,"size_in_bytes":100},
                    {"name":"irrelevant","id":11,"expired":False,"size_in_bytes":100}]}
            self.fail(endpoint)
        with patch.object(w,"api_json",side_effect=api), patch.object(w,"gh_api",return_value=zip_record(receipt("dhikr"))) as get:
            self.assertEqual(len(w.load_history(DAY,NOW)),1)
            get.assert_called_once_with(f"repos/{w.REPO}/actions/artifacts/10/zip")

    def test_no_receipt_after_partial_delivery(self):
        with tempfile.TemporaryDirectory() as d:
            target = str(Path(d)/w.RECEIPT)
            timestamp = int(datetime(2026,12,28,10,0,tzinfo=w.YEMEN).timestamp())
            def telegram(token, method, payload):
                if method == "getChat":
                    return {"id":payload["chat_id"], "type":"channel"}
                if method == "sendSticker":
                    return {"chat":{"id":payload["chat_id"],"type":"channel"},
                            "sticker":{"file_id":"fake"}}
                if payload["chat_id"] == -1002:
                    raise RuntimeError("unconfirmed delivery")
                return {"date":timestamp,"chat":{"id":payload["chat_id"],"type":"channel"},
                        "entities":[{"type":"blockquote"},{"type":"text_link"}]}
            with patch.dict(os.environ, {"QUIZ_RECEIPT_PATH":target}), patch.object(p,"telegram",telegram), patch.object(p.time,"sleep"):
                with self.assertRaises(RuntimeError):
                    p.publish("dhikr",MON,"fake","-1001,-1002")
                self.assertFalse(Path(target).exists())
                p.publish("dhikr",MON,"fake","-1001")
                data = json.loads(Path(target).read_text())
                self.assertTrue(w.valid_record(data,DAY,NOW))
                self.assertEqual(data["parts"],[c.dhikr_content(MON)])
                self.assertNotIn("chat_id",data)

    def test_missing_receipts_never_publish_old_quiz(self):
        with patch.object(w, "load_history", return_value=[]), patch.object(p,"telegram") as send:
            with self.assertRaises(ValueError):
                p.publish("quiz",DAY,"fake","-1001")
            send.assert_not_called()

    def test_publish_quiz_reads_history_not_old_list(self):
        r = receipt("dhikr")
        with patch.object(w,"load_history",return_value=[r]):
            payload = p.content_for("quiz",DAY)
        self.assertIn(assert_payload(self,payload), w.plain(r["parts"][0]))

if __name__ == "__main__":
    unittest.main(verbosity=2)
