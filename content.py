"""Verified religious content, shared by admin previews and channel publishing."""
import json
from datetime import date
from html import escape
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).parent
EPOCH = date(2026, 12, 25)
QURAN_API = "https://quranenc.com/api/v1/translation/aya/arabic_moyassar"
HADITH_API = "https://hadeethenc.com/api/v1"
ALLOWED_GRADES = {"صحيح", "حسن", "صحيح لغيره", "حسن لغيره", "حسن صحيح"}


def request_json(url, payload=None):
    headers = {"User-Agent": "GumBot-Telegram/1.0", "Accept": "application/json"}
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode("utf-8")
    try:
        with urlopen(Request(url, data=body, headers=headers), timeout=20) as response:
            return json.load(response)
    except HTTPError as error:
        # Never include a Telegram URL (it contains the bot token).
        raise RuntimeError(f"API returned HTTP {error.code}") from None
    except (URLError, TimeoutError, ValueError):
        raise RuntimeError("API connection or JSON response failed") from None


def load_data(filename):
    with (ROOT / filename).open(encoding="utf-8") as file:
        return json.load(file)


def telegram(token, method, payload):
    result = request_json(f"https://api.telegram.org/bot{token}/{method}", payload)
    if result.get("ok") is not True:
        raise RuntimeError("Telegram rejected the request")
    return result["result"]


def title(text, preview):
    return text + ("\n<i>معاينة للأدمن</i>" if preview else "") + "\n\n"


def day_index(day, entries, weekly=False):
    offset = (day - EPOCH).days
    return (offset // 7 if weekly else offset) % len(entries)


def quran_content(day=None, preview=False):
    entries = load_data("weekly_content.json")["verses"]
    sura, aya, name = entries[0 if day is None else day_index(day, entries)]
    verse = request_json(f"{QURAN_API}/{sura}/{aya}")["result"]
    if (str(verse["sura"]), str(verse["aya"])) != (str(sura), str(aya)):
        raise ValueError("Unexpected verse reference")
    if not verse["arabic_text"] or not verse["translation"]:
        raise ValueError("Missing Quran text or tafsir")
    notes = verse.get("footnotes")
    footnotes = f'\n\n<b>حاشية التفسير</b>\n{escape(notes)}' if notes else ""
    return (
        title("📖 <b>آية وتفسيرها</b>", preview)
        + f'<blockquote>{escape(verse["arabic_text"])}</blockquote>\n'
        + f"<i>سورة {escape(name)} • الآية {aya}</i>\n\n"
        + "🌿 <b>التفسير الميسر</b>\n"
        + escape(verse["translation"]) + footnotes + "\n\n"
        + f'🔗 <b>المصدر:</b> <a href="https://quranenc.com/ar/browse/arabic_moyassar/{sura}/{aya}">موسوعة القرآن الكريم (QuranEnc)</a>'
    )


def fetch_hadith(hadith_id):
    hadith = request_json(f"{HADITH_API}/hadeeths/one/?id={hadith_id}&language=ar")
    if str(hadith["id"]) != str(hadith_id) or hadith["grade"].strip() not in ALLOWED_GRADES:
        raise ValueError("Unexpected hadith or grade")
    if not all(hadith.get(field) for field in ("hadeeth", "explanation", "attribution", "reference")):
        raise ValueError("Missing hadith details")
    return hadith


def render_hadith(hadith, preview):
    benefits = "\n".join(f"• {escape(hint)}" for hint in hadith.get("hints", []))
    benefits_section = f"✨ <b>من فوائد الحديث</b>\n{benefits}\n\n" if benefits else ""
    return (
        title("📜 <b>حديث وشرحه</b>", preview)
        + f'<blockquote>{escape(hadith["hadeeth"])}</blockquote>\n\n'
        + f'✅ <b>الحكم:</b> {escape(hadith["grade"])}  •  {escape(hadith["attribution"])}\n\n'
        + f'🌿 <b>شرح الحديث</b>\n{escape(hadith["explanation"])}\n\n'
        + benefits_section
        + f'📚 <b>التخريج والمراجع</b>\n<blockquote expandable>{escape(hadith["reference"])}</blockquote>\n\n'
        + f'🔗 <b>المصدر:</b> <a href="https://hadeethenc.com/ar/browse/hadith/{escape(str(hadith["id"]))}">موسوعة الأحاديث النبوية (HadeethEnc)</a>'
    )


def hadith_content(day=None, preview=False):
    if day is None:
        return render_hadith(fetch_hadith(4560), preview)
    # Rotate through the virtues and manners collection by date, not by a fixed sample.
    per_page = 20
    base = f"{HADITH_API}/hadeeths/list/?language=ar&category_id=5&per_page={per_page}"
    first = request_json(f"{base}&page=1")
    total = int(first["meta"]["total_items"])
    if total <= 0:
        raise ValueError("No hadiths available")
    index = (day - EPOCH).days % total
    page_number = index // per_page + 1
    records = first["data"] if page_number == 1 else request_json(f"{base}&page={page_number}")["data"]
    if not records:
        raise ValueError("Empty hadith page")
    offset = index % per_page % len(records)
    for record in (records[offset:] + records[:offset])[:6]:
        try:
            message = render_hadith(fetch_hadith(record["id"]), preview)
            if len(message) <= 4000:
                return message
        except ValueError:
            continue
    raise ValueError("No complete, accepted hadith fits a single message")


def dhikr_content(day=None, preview=False):
    entries = load_data("adhkar.json")
    dhikr = entries[0 if day is None else day_index(day, entries)]
    count = f'🔢 <b>العدد:</b> {escape(dhikr["count"])}\n\n' if dhikr["count"] else ""
    return (
        title("📿 <b>ذِكر اليوم</b>", preview)
        + f'<b>{escape(dhikr["title"])}</b>\n'
        + f'<blockquote>{escape(dhikr["text"])}</blockquote>\n\n'
        + count
        + "✨ <b>فَضْل الذكر</b>\n"
        + f'قال رسول الله ﷺ:\n<blockquote>{escape(dhikr["virtue"])}</blockquote>\n\n'
        + f'📚 <b>التخريج:</b> {escape(dhikr["reference"])}\n'
        + f'🔗 <b>المصدر:</b> <a href="{escape(dhikr["url"])}">{escape(dhikr["source"])}</a>'
    )


def friday_content(day=None, preview=False):
    entries = load_data("weekly_content.json")["friday"]
    item = entries[0 if day is None else day_index(day, entries, weekly=True)]
    return (
        title("🕌 <b>نفحات الجمعة</b>", preview)
        + f'🌿 <b>{escape(item["title"])}</b>\n\n'
        + f'قال رسول الله ﷺ في شأن يوم الجمعة:\n<blockquote>{escape(item["text"])}</blockquote>\n\n'
        + f'✨ {escape(item["tip"])}\n\n'
        + f'📚 <b>التخريج:</b> {escape(item["reference"])}\n'
        + f'🔗 <b>المصدر:</b> <a href="{escape(item["url"])}">{escape(item["source"])}</a>'
    )


def quiz_payload(chat_id, day=None, preview=False):
    entries = load_data("weekly_content.json")["quizzes"]
    q = entries[0 if day is None else day_index(day, entries, weekly=True)]
    return {
        "chat_id": chat_id,
        "question": "🧠 اختبر معلوماتك | " + q["question"],
        "description": "اختر الإجابة الصحيحة لتعرف الدليل." + (" (معاينة للأدمن)" if preview else ""),
        "options": [{"text": option} for option in q["options"]],
        "type": "quiz",
        "correct_option_ids": [q["answer"]],
        "is_anonymous": True,
        "explanation": f'{escape(q["explanation"])} <a href="{escape(q["url"])}">{escape(q["source"])}</a>.',
        "explanation_parse_mode": "HTML",
    }


def message_payload(chat_id, post):
    if not post or len(post) > 4000:
        raise ValueError("Content exceeds safe Telegram length")
    return {"chat_id": chat_id, "text": post, "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True}}


def verify_delivery(sent, chat_id, chat_type, quiz=None):
    chat = sent.get("chat", {})
    if chat.get("type") != chat_type or str(chat.get("id")) != str(chat_id):
        raise RuntimeError("Unexpected message destination")
    if quiz is None:
        entities = {e.get("type") for e in sent.get("entities", [])}
        if not {"blockquote", "text_link"} <= entities:
            raise RuntimeError("Missing quote or source link")
    else:
        poll = sent.get("poll", {})
        if (poll.get("type") != "quiz"
                or poll.get("correct_option_ids") != quiz["correct_option_ids"]
                or len(poll.get("options", [])) != len(quiz["options"])):
            raise RuntimeError("Unexpected quiz format")
        if not any(e.get("type") == "text_link" for e in poll.get("explanation_entities", [])):
            raise RuntimeError("Quiz explanation link missing")
