import unittest
from unittest.mock import patch
from datetime import date
import content as c
import publish_content as p

FRI = date(2026,12,25)
SAT = date(2026,12,26)

class PublicationTest(unittest.TestCase):
    def test_schedule(self):
        self.assertEqual(p.actual_kind("morning", FRI), "friday")
        self.assertEqual(p.actual_kind("morning", SAT), "hadith")
        self.assertEqual(p.SCHEDULE, {"15 2 * * *":"morning", "35 9 * * *":"quran",
                                      "20 13 * * *":"dhikr", "35 16 * * 5":"quiz"})
    def test_local_rotation_and_preview_label(self):
        self.assertNotEqual(c.dhikr_content(FRI),c.dhikr_content(SAT))
        self.assertIn("معاينة للأدمن",c.dhikr_content(preview=True))
        self.assertNotIn("معاينة للأدمن",c.dhikr_content(FRI))
        self.assertIn("<blockquote>",c.dhikr_content(FRI))
        self.assertNotEqual(c.friday_content(FRI),c.friday_content(date(2027,1,1)))
        self.assertNotEqual(c.quiz_payload(-1001,FRI)["question"],
                            c.quiz_payload(-1001,date(2027,1,1))["question"])
    def test_quran_validated_and_escaped(self):
        fixture={"result":{"sura":"94","aya":"5","arabic_text":"A&B","translation":"<text>","footnotes":""}}
        with patch.object(c,"request_json",return_value=fixture):
            msg=c.quran_content(FRI)
            self.assertIn("A&amp;B",msg);self.assertIn("&lt;text&gt;",msg)
            self.assertIn("/94/5",msg)
        fixture["result"]["aya"]="3"
        with patch.object(c,"request_json",return_value=fixture):
            with self.assertRaises(ValueError):c.quran_content(FRI)
    def test_quran_expanded_rotation(self):
        from datetime import timedelta
        verses = c.load_data("weekly_content.json")["verses"]
        self.assertEqual(len(verses), 180)
        self.assertEqual(len({(sura, aya) for sura, aya, _ in verses}), 180)
        self.assertEqual(verses[0], [94, 5, "الشرح"])
        self.assertEqual(verses[37], [23, 1, "المؤمنون"])
        for i in range(len(verses)):
            self.assertEqual(c.day_index(FRI + timedelta(days=i), verses), i)
        self.assertEqual(c.day_index(FRI + timedelta(days=len(verses)), verses), 0)
    def test_channel_only_and_dedup(self):
        calls=[]
        def telegram(token, method, payload):
            calls.append((method,payload))
            if method=="getChat": return {"id":-100123,"type":"channel"}
            if method=="sendMessage": return {"date":1800000000,"chat":{"id":-100123,"type":"channel"},
                                "entities":[{"type":"blockquote"},{"type":"text_link"}]}
            raise AssertionError(method)
        with patch.object(p,"telegram",telegram), patch.object(p,"content_for",return_value="<blockquote>x</blockquote>"):
            p.publish("dhikr",FRI,"fake","@test,-100123,@test")
        sends=[x for method,x in calls if method=="sendMessage"]
        self.assertEqual(len(sends),1);self.assertEqual(sends[0]["chat_id"],-100123)
    def test_reject_private_before_sends(self):
        with patch.object(p,"telegram",return_value={"type":"private","id":1}) as call, patch.object(p,"content_for",return_value="message"):
            with self.assertRaises(RuntimeError):p.publish("dhikr",FRI,"fake","@test")
            self.assertEqual(call.call_count,1)
        with self.assertRaises(ValueError):p.channel_ids("123")
    def test_quiz_source(self):
        for week in range(8):
            q=c.quiz_payload(-100123,FRI + __import__("datetime").timedelta(weeks=week))
            self.assertEqual(q["type"],"quiz");self.assertEqual(len(q["options"]),4)
            self.assertIn(q["correct_option_ids"][0],range(4))
            self.assertIn("<a href=",q["explanation"])
    def test_quiz_publishes_one_poll(self):
        calls=[]
        def telegram(token,method,payload):
            calls.append((method,payload))
            if method=="getChat":return {"type":"channel","id":-1001}
            return {"date":1800000000,"chat":{"type":"channel","id":-1001},
                    "poll":{"type":"quiz","correct_option_ids":payload["correct_option_ids"],
                            "options":payload["options"],"explanation_entities":[{"type":"text_link"}]}}
        with patch.object(p,"telegram",telegram):p.publish("quiz",FRI,"fake","@test")
        self.assertEqual([m for m,_ in calls],["getChat","sendPoll"])
    def test_no_auto_retry(self):
        with patch.dict(p.os.environ,{"GITHUB_RUN_ATTEMPT":"2","POST_KIND":"dhikr","BOT_TOKEN":"fake"},clear=True),patch.object(p,"publish") as sent:
            with patch("sys.argv",["publish_content.py"]):
                with self.assertRaises(RuntimeError):p.main()
            sent.assert_not_called()

if __name__ == "__main__":
    unittest.main(verbosity=2)
