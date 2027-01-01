"""Verified religious content, shared by admin previews and channel publishing."""
import json
import time
from http.client import HTTPException
from datetime import date
from html import escape
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import urlsplit

ROOT = Path(__file__).parent
EPOCH = date(2026, 12, 25)
QURAN_API = "https://quranenc.com/api/v1/translation/sura/arabic_moyassar"
HADITH_API = "https://hadeethenc.com/api/v1"
ALLOWED_GRADES = {"صحيح", "حسن", "صحيح لغيره", "حسن لغيره", "حسن صحيح"}


class ApiRequestError(RuntimeError):
    """Safe API diagnostics: never include URLs, response bodies or credentials."""


def request_json(url, payload=None, *, read_only=False, operation=None):
    headers = {"User-Agent": "GumBot-Telegram/1.0", "Accept": "application/json"}
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode("utf-8")
    host = urlsplit(url).hostname
    service = {"quranenc.com": "QuranEnc", "hadeethenc.com": "HadeethEnc",
               "api.telegram.org": "Telegram"}.get(host, "API")
    label = service + (f" {operation}" if operation else "")
    # GET sources and Telegram getChat are safe to retry. Never retry a send:
    # a response can be lost after Telegram has accepted the message.
    attempts = 3 if payload is None or read_only else 1
    for attempt in range(1, attempts + 1):
        try:
            with urlopen(Request(url, data=body, headers=headers), timeout=20) as response:
                return json.load(response)
        except HTTPError as error:
            problem = f"HTTP {error.code}"
            temporary = error.code in (408, 429, 500, 502, 503, 504)
            delay = 2 if attempt == 1 else 5
            retry_after = error.headers.get("Retry-After") if error.headers else None
            if retry_after and retry_after.isdigit():
                # Do not retry sooner than the server requests; fail if it
                # would exceed our bounded retry budget.
                if int(retry_after) > 30:
                    temporary = False
                else:
                    delay = max(delay, int(retry_after))
        except (OSError, HTTPException, ValueError):
            problem = "connection or JSON response failed"
            temporary, delay = True, 2 if attempt == 1 else 5
        if temporary and attempt < attempts:
            print(f"{label}: {problem}; retry {attempt + 1}/{attempts} in {delay}s", flush=True)
            time.sleep(delay)
            continue
        raise ApiRequestError(f"{label}: {problem} (attempt {attempt}/{attempts})") from None


def load_data(filename):
    with (ROOT / filename).open(encoding="utf-8") as file:
        return json.load(file)


def telegram(token, method, payload):
    result = request_json(f"https://api.telegram.org/bot{token}/{method}", payload,
                          read_only=(method == "getChat"), operation=method)
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise ApiRequestError(f"Telegram {method}: rejected or invalid response")
    return result["result"]


def title(text, preview):
    return text + ("\n<i>معاينة للأدمن</i>" if preview else "") + "\n\n"


def day_index(day, entries, weekly=False):
    offset = (day - EPOCH).days
    return (offset // 7 if weekly else offset) % len(entries)


def render_quran_part(sura, name, start, end, rows, part, total, preview):
    first, last = rows[0]["aya"], rows[-1]["aya"]
    label = f"سورة {escape(name)} • الآيات {start}–{end}"
    if total > 1:
        label += f" • الجزء {part}/{total} (الآيات {first}–{last})"
    quote = "\n".join(f'{escape(row["arabic_text"])} ﴿{row["aya"]}﴾' for row in rows)
    explanations = []
    for row in rows:
        notes = row.get("footnotes")
        explanation = f'<b>الآية {row["aya"]}</b>\n{escape(row["translation"])}'
        if notes:
            explanation += f"\n<b>حاشية التفسير</b>\n{escape(notes)}"
        explanations.append(explanation)
    return (
        title("📖 <b>آيات وتفسيرها</b>", preview)
        + f"<i>{label}</i>\n\n<blockquote>{quote}</blockquote>\n\n"
        + "🌿 <b>التفسير الميسر</b>\n"
        + "\n\n".join(explanations)
        + f'\n\n🔗 <b>المصدر:</b> <a href="https://quranenc.com/ar/browse/arabic_moyassar/{sura}/{first}">موسوعة القرآن الكريم (QuranEnc)</a>'
    )


def quran_content(day=None, preview=False):
    sections = load_data("quran_sections.json")["sections"]
    sura, start, end, name = sections[0 if day is None else day_index(day, sections)]
    rows = request_json(f"{QURAN_API}/{sura}")["result"]
    selected = [row for row in rows if start <= int(row["aya"]) <= end]
    expected = [(sura, aya) for aya in range(start, end + 1)]
    if [(int(row["sura"]), int(row["aya"])) for row in selected] != expected:
        raise ValueError("Missing, duplicate or unexpected Quran verse reference")
    if not all(row.get("arabic_text") and row.get("translation") for row in selected):
        raise ValueError("Missing Quran text or tafsir")

    # Preserve the complete ruku. Split only at verse boundaries if Telegram
    # cannot carry the section in one message; all parts are sent in one slot.
    parts, current = [], []
    for row in selected:
        candidate = current + [row]
        if len(render_quran_part(sura, name, start, end, candidate, 999, 999, preview)) > 4000:
            if not current:
                raise ValueError("A complete verse and tafsir exceed safe Telegram length")
            parts.append(current)
            current = [row]
        else:
            current = candidate
    if current:
        parts.append(current)
    posts = [
        render_quran_part(sura, name, start, end, batch, index, len(parts), preview)
        for index, batch in enumerate(parts, 1)
    ]
    # Validate every message before returning any part to the publisher.
    for post in posts:
        message_payload(0, post)
    return posts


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


def message_payloads(chat_id, post):
    posts = [post] if isinstance(post, str) else post
    if not isinstance(posts, list) or not posts:
        raise ValueError("Empty message list")
    return [message_payload(chat_id, message) for message in posts]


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
