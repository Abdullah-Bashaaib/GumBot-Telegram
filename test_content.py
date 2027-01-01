import unittest
from unittest.mock import patch
from datetime import date, datetime, timedelta, timezone
import content as c
import publish_content as p
import weekly_quiz as w

FRI = date(2026,12,25)
SAT = date(2026,12,26)

class PublicationTest(unittest.TestCase):
    def test_schedule(self):
        self.assertEqual(p.actual_kind("morning", FRI), "friday")
        self.assertEqual(p.actual_kind("morning", SAT), "hadith")
        self.assertEqual(p.SCHEDULE, {"21 21 * * *":"quran", "9 3 * * *":"morning",
                                      "28 8 * * *":"dhikr", "35 8 * * 5":"quiz"})

    def test_per_schedule_advance(self):
        self.assertEqual(set(p.SCHEDULE_ADVANCE_MINUTES), set(p.SCHEDULE) | set(p.LEGACY_SCHEDULE))
        self.assertEqual(set(p.SCHEDULE) & set(p.LEGACY_SCHEDULE), set())
        self.assertEqual(p.SCHEDULE_ADVANCE_MINUTES["45 17 * * *"], 510)
        self.assertEqual(p.SCHEDULE_ADVANCE_MINUTES["45 18 * * *"], 450)
        self.assertEqual(p.SCHEDULE_ADVANCE_MINUTES["45 19 * * *"], 390)
        for cron in ("5 2 * * *", "50 5 * * *", "5 9 * * 5"):
            self.assertEqual(p.SCHEDULE_ADVANCE_MINUTES[cron], 450)
        self.assertEqual(p.scheduled_day("45 17 * * *", datetime(2026,12,26,18,0,tzinfo=timezone.utc)), date(2026,12,27))
        friday = p.scheduled_day("45 17 * * *", datetime(2026,12,31,18,0,tzinfo=timezone.utc))
        self.assertEqual(friday, date(2027,1,1))
        self.assertEqual(p.actual_kind("morning", friday), "friday")

    def test_approved_publication_windows(self):
        expected = {
            "21 21 * * *": 399,
            "9 3 * * *": 231,
            "28 8 * * *": 392,
            "35 8 * * 5": 480,
        }
        for cron, advance in expected.items():
            self.assertEqual(p.SCHEDULE_ADVANCE_MINUTES[cron], advance)
        checks = [
            # Quran starts on the previous UTC date, but belongs to the new Yemen date.
            ("21 21 * * *", datetime(2026,12,28,21,21,tzinfo=timezone.utc), date(2026,12,29)),
            ("21 21 * * *", datetime(2026,12,29,4,0,tzinfo=timezone.utc), date(2026,12,29)),
            ("21 21 * * *", datetime(2026,12,31,21,21,tzinfo=timezone.utc), date(2027,1,1)),
            ("9 3 * * *", datetime(2026,12,29,7,0,tzinfo=timezone.utc), date(2026,12,29)),
            ("9 3 * * *", datetime(2027,1,1,7,0,tzinfo=timezone.utc), date(2027,1,1)),
            ("28 8 * * *", datetime(2026,12,29,15,0,tzinfo=timezone.utc), date(2026,12,29)),
            ("35 8 * * 5", datetime(2027,1,1,16,35,tzinfo=timezone.utc), date(2027,1,1)),
        ]
        for cron, now, day in checks:
            self.assertEqual(p.scheduled_day(cron, now), day)
        self.assertEqual(p.actual_kind(p.SCHEDULE["9 3 * * *"], date(2027,1,1)), "friday")

    def test_previous_eight_hour_slots(self):
        for cron in ("15 18 * * *", "35 1 * * *", "20 5 * * *"):
            self.assertEqual(p.SCHEDULE_ADVANCE_MINUTES[cron], 480)
            self.assertIn(cron, p.LEGACY_SCHEDULE)
        self.assertEqual(p.scheduled_day("15 18 * * *", datetime(2026,12,26,21,53,tzinfo=timezone.utc)), date(2026,12,27))
        self.assertEqual(p.scheduled_day("35 1 * * *", datetime(2026,12,28,8,45,tzinfo=timezone.utc)), date(2026,12,28))
        self.assertEqual(p.scheduled_day("20 5 * * *", datetime(2026,12,28,12,0,tzinfo=timezone.utc)), date(2026,12,28))

    def test_intended_date_across_midnight(self):
        # Both the new experiment and any queued previous-experiment run must keep intended dates.
        self.assertEqual(p.scheduled_day("45 18 * * *", datetime(2026,12,25,19,0,tzinfo=timezone.utc)), SAT)
        self.assertEqual(p.scheduled_day("5 2 * * *", datetime(2026,12,26,9,0,tzinfo=timezone.utc)), SAT)
        self.assertEqual(p.scheduled_day("50 5 * * *", datetime(2026,12,26,14,0,tzinfo=timezone.utc)), SAT)
        self.assertEqual(p.scheduled_day("5 9 * * 5", datetime(2026,12,26,1,0,tzinfo=timezone.utc)), FRI)
        self.assertEqual(p.scheduled_day("45 19 * * *", datetime(2026,12,25,20,0,tzinfo=timezone.utc)), SAT)
        self.assertEqual(p.scheduled_day("45 19 * * *", datetime(2026,12,26,3,0,tzinfo=timezone.utc)), SAT)
        friday = date(2027,1,1)
        target = p.scheduled_day("45 19 * * *", datetime(2026,12,31,20,0,tzinfo=timezone.utc))
        self.assertEqual(target, friday)
        self.assertEqual(p.actual_kind("morning", target), "friday")
        self.assertEqual(p.scheduled_day("5 10 * * 5", datetime(2026,12,26,1,0,tzinfo=timezone.utc)), FRI)
        self.assertEqual(p.scheduled_day("35 16 * * 5", datetime(2026,12,26,1,0,tzinfo=timezone.utc)), FRI)
        self.assertEqual(p.scheduled_day("5 3 * * *", datetime(2026,12,26,9,0,tzinfo=timezone.utc)), SAT)
        self.assertEqual(p.scheduled_day("50 6 * * *", datetime(2026,12,26,14,0,tzinfo=timezone.utc)), SAT)
    def test_local_rotation_and_preview_label(self):
        self.assertNotEqual(c.dhikr_content(FRI),c.dhikr_content(SAT))
        self.assertIn("معاينة للأدمن",c.dhikr_content(preview=True))
        self.assertNotIn("معاينة للأدمن",c.dhikr_content(FRI))
        self.assertIn("<blockquote>",c.dhikr_content(FRI))
        self.assertNotEqual(c.friday_content(FRI),c.friday_content(date(2027,1,1)))
        self.assertNotEqual(c.quiz_payload(-1001,FRI)["question"],
                            c.quiz_payload(-1001,date(2027,1,1))["question"])
    def test_quran_coverage_and_rotation(self):
        from datetime import timedelta
        data = c.load_data("quran_sections.json")
        sections = data["sections"]
        flattened = [(s, a) for s, first, last, _ in sections for a in range(first, last+1)]
        expected = [(s, a) for s, count in enumerate(data["verse_counts"], 1) for a in range(1,count+1)]
        self.assertEqual(len(sections),556)
        self.assertEqual(len(flattened),6236)
        self.assertEqual(flattened,expected)
        self.assertEqual(len(set(flattened)),6236)
        self.assertEqual(sections[0],[1,1,7,"الفاتحة"])
        self.assertEqual(sections[-1],[114,1,6,"الناس"])
        self.assertEqual(c.day_index(FRI + timedelta(days=556), sections),0)

    def test_quran_validated_and_escaped(self):
        rows=[{"sura":"1","aya":str(i),"arabic_text":"A&B","translation":"<text>","footnotes":""} for i in range(1,8)]
        with patch.object(c,"request_json",return_value={"result":rows}):
            posts=c.quran_content(FRI)
            self.assertEqual(len(posts),1)
            self.assertEqual(posts[0].count("A&amp;B"),7)
            self.assertEqual(posts[0].count("&lt;text&gt;"),7)
            self.assertIn("/1/1",posts[0])
        with patch.object(c,"request_json",return_value={"result":rows[:-1]}):
            with self.assertRaises(ValueError): c.quran_content(FRI)

    def test_quran_long_section_preserves_all_verses(self):
        rows=[{"sura":"1","aya":str(i),"arabic_text":f"verse-{i}-"+"x"*400,"translation":f"tafsir-{i}-"+"y"*700,"footnotes":"footnote-"+str(i)} for i in range(1,8)]
        with patch.object(c,"request_json",return_value={"result":rows}):
            posts=c.quran_content(FRI)
        self.assertGreater(len(posts),1)
        self.assertTrue(all(len(p)<=4000 for p in posts))
        combined="".join(posts)
        for i in range(1,8):
            for prefix in ("verse","tafsir","footnote"):
                self.assertEqual(combined.count(f"{prefix}-{i}"),1)

    def test_quran_multipart_send_and_partial_failure(self):
        post=["<blockquote>first</blockquote>","<blockquote>second</blockquote>"]
        sent=[]
        def fake(token,method,payload):
            if method=="getChat": return {"id":-100123,"type":"channel"}
            if method=="sendMessage":
                sent.append(payload["text"])
                if len(sent)==2: raise RuntimeError("ambiguous second delivery")
                return {"date":1800000000,"chat":{"id":-100123,"type":"channel"},"entities":[{"type":"blockquote"},{"type":"text_link"}]}
            raise AssertionError(method)
        with patch.object(p,"telegram",fake),patch.object(p,"content_for",return_value=post),patch.object(p.time,"sleep"):
            with self.assertRaises(RuntimeError):p.publish("quran",FRI,"fake","@test")
        self.assertEqual(sent,post)

    def test_channel_only_and_dedup(self):
        calls=[]
        def telegram(token, method, payload):
            calls.append((method,payload))
            if method=="getChat": return {"id":-100123,"type":"channel"}
            if method=="sendSticker": return {"chat":{"id":-100123,"type":"channel"},"sticker":{"file_id":"fake"}}
            if method=="sendMessage": return {"date":1800000000,"chat":{"id":-100123,"type":"channel"},
                                "entities":[{"type":"blockquote"},{"type":"text_link"}]}
            raise AssertionError(method)
        with patch.object(p,"telegram",telegram), patch.object(p,"content_for",return_value="<blockquote>x</blockquote>"):
            p.publish("dhikr",FRI,"fake","@test,-100123,@test")
        sends=[x for method,x in calls if method=="sendMessage"]
        self.assertEqual(len(sends),1);self.assertEqual(sends[0]["chat_id"],-100123)
        self.assertEqual([m for m,_ in calls if m.startswith("send")],["sendMessage","sendSticker"])
        self.assertEqual(calls[-1][1],{"chat_id":-100123,"sticker":p.STICKER_FILE_ID})
    def test_reject_private_before_sends(self):
        with patch.object(p,"telegram",return_value={"type":"private","id":1}) as call, patch.object(p,"content_for",return_value="message"):
            with self.assertRaises(RuntimeError):p.publish("dhikr",FRI,"fake","@test")
            self.assertEqual(call.call_count,1)
        with self.assertRaises(ValueError):p.channel_ids("123")
    def test_quiz_publishes_one_poll(self):
        calls=[]
        def telegram(token,method,payload):
            calls.append((method,payload))
            if method=="getChat":return {"type":"channel","id":-1001}
            if method=="sendSticker":return {"chat":{"type":"channel","id":-1001},"sticker":{"file_id":"fake"}}
            return {"date":1800000000,"chat":{"type":"channel","id":-1001},
                    "poll":{"type":"quiz","correct_option_ids":payload["correct_option_ids"],
                            "options":payload["options"],"explanation_entities":[{"type":"text_link"}]}}
        record = {"version":1,"kind":"dhikr","day":FRI.isoformat(),
                  "published_at":datetime(2026,12,25,10,0,tzinfo=w.YEMEN).isoformat(),
                  "parts":[c.dhikr_content(FRI)]}
        with patch.object(w,"load_history",return_value=[record]), patch.object(p,"telegram",telegram):
            p.publish("quiz",FRI,"fake","@test")
        self.assertEqual([m for m,_ in calls],["getChat","sendPoll","sendSticker"])
    def test_multipart_separator_only_after_final_part(self):
        calls=[]
        def fake(token,method,payload):
            calls.append(method)
            if method=="getChat": return {"id":-100123,"type":"channel"}
            if method=="sendSticker": return {"chat":{"id":-100123,"type":"channel"},"sticker":{"file_id":"fake"}}
            return {"date":1800000000,"chat":{"id":-100123,"type":"channel"},
                    "entities":[{"type":"blockquote"},{"type":"text_link"}]}
        with patch.object(p,"telegram",fake),patch.object(p,"content_for",return_value=["first","second"]),patch.object(p.time,"sleep"):
            p.publish("quran",FRI,"fake","@test")
        self.assertEqual(calls,["getChat","sendMessage","sendMessage","sendSticker"])

    def test_sticker_failure_does_not_repeat_content_or_block_other_channels(self):
        calls=[]
        def fake(token,method,payload):
            calls.append((method,payload["chat_id"]))
            if method=="getChat": return {"id":payload["chat_id"],"type":"channel"}
            if method=="sendSticker": raise RuntimeError("unverified sticker")
            return {"date":1800000000,"chat":{"id":payload["chat_id"],"type":"channel"},
                    "entities":[{"type":"blockquote"},{"type":"text_link"}]}
        with patch.object(p,"telegram",fake),patch.object(p,"content_for",return_value="message"),patch.object(p.time,"sleep"):
            p.publish("dhikr",FRI,"fake","-1001,-1002")
        self.assertEqual([x for x in calls if x[0].startswith("send")],
                         [("sendMessage",-1001),("sendSticker",-1001),("sendMessage",-1002),("sendSticker",-1002)])

    def test_read_only_api_retries_transient_errors(self):
        import io
        from urllib.error import URLError, HTTPError
        url = "https://quranenc.com/example"
        response = io.BytesIO(b'{"result": []}')
        with patch.object(c, "urlopen", side_effect=[URLError("private detail"),
                 HTTPError(url, 503, "unavailable", {}, None), response]) as call, patch.object(c.time, "sleep") as sleep:
            self.assertEqual(c.request_json(url), {"result": []})
            self.assertEqual(call.call_count, 3)
            self.assertEqual([x.args[0] for x in sleep.call_args_list], [2, 5])

    def test_permanent_http_error_not_retried(self):
        from urllib.error import HTTPError
        url = "https://quranenc.com/example"
        with patch.object(c, "urlopen", side_effect=HTTPError(url, 404, "missing", {}, None)) as call:
            with self.assertRaisesRegex(c.ApiRequestError, "QuranEnc: HTTP 404"):
                c.request_json(url)
            self.assertEqual(call.call_count, 1)

    def test_telegram_get_chat_retries_but_send_never_retries(self):
        import io
        from urllib.error import URLError
        token = "private-token"
        with patch.object(c, "urlopen", side_effect=[URLError(token), io.BytesIO(b'{"ok": true, "result": {"type":"channel"}}')]) as call, patch.object(c.time, "sleep"):
            self.assertEqual(c.telegram(token, "getChat", {"chat_id": -1}), {"type":"channel"})
            self.assertEqual(call.call_count, 2)
        with patch.object(c, "urlopen", side_effect=URLError(token)) as call, patch.object(c.time, "sleep") as sleep:
            with self.assertRaises(c.ApiRequestError) as error:
                c.telegram(token, "sendMessage", {"chat_id": -1, "text":"test"})
            self.assertIn("Telegram sendMessage", str(error.exception))
            self.assertNotIn(token, str(error.exception))
            self.assertEqual(call.call_count, 1)
            sleep.assert_not_called()

    def test_no_auto_retry(self):
        with patch.dict(p.os.environ,{"GITHUB_RUN_ATTEMPT":"2","POST_KIND":"dhikr","BOT_TOKEN":"fake"},clear=True),patch.object(p,"publish") as sent:
            with patch("sys.argv",["publish_content.py"]):
                with self.assertRaises(RuntimeError):p.main()
            sent.assert_not_called()

if __name__ == "__main__":
    unittest.main(verbosity=2)
