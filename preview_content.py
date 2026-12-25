"""Send reviewed-source previews to the configured private admin only."""

import json
import os
from html import escape
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

QURAN_URL = "https://quranenc.com/api/v1/translation/aya/arabic_moyassar/94/5"
HADITH_URL = "https://hadeethenc.com/api/v1/hadeeths/one/?id=4560&language=ar"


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
        # Do not log the request URL because Telegram URLs contain the bot token.
        raise RuntimeError(f"API returned HTTP {error.code}") from None
    except (URLError, TimeoutError, ValueError):
        raise RuntimeError("API connection or JSON response failed") from None


def quran_preview():
    verse = request_json(QURAN_URL)["result"]
    if (str(verse["sura"]), str(verse["aya"])) != ("94", "5"):
        raise ValueError("Unexpected verse reference")
    if not verse["arabic_text"] or not verse["translation"]:
        raise ValueError("Missing Quran text or tafsir")
    return (
        "📖 <b>آية وتفسيرها</b>\n<i>معاينة للأدمن</i>\n\n"
        f'<blockquote>{escape(verse["arabic_text"])}</blockquote>\n'
        "<i>سورة الشرح • الآية 5</i>\n\n"
        "🌿 <b>التفسير الميسر</b>\n"
        f'{escape(verse["translation"])}\n\n'
        '🔗 <b>المصدر:</b> <a href="https://quranenc.com/ar/browse/arabic_moyassar/94/5">موسوعة القرآن الكريم (QuranEnc)</a>'
    )


def hadith_preview():
    hadith = request_json(HADITH_URL)
    if str(hadith["id"]) != "4560" or hadith["grade"] != "صحيح":
        raise ValueError("Unexpected hadith or grade")
    if not hadith["hadeeth"] or not hadith["explanation"]:
        raise ValueError("Missing hadith text or explanation")
    benefits = "\n".join(f"• {escape(hint)}" for hint in hadith["hints"])
    return (
        "📜 <b>حديث وشرحه</b>\n<i>معاينة للأدمن</i>\n\n"
        f'<blockquote>{escape(hadith["hadeeth"])}</blockquote>\n\n'
        f'✅ <b>الحكم:</b> {escape(hadith["grade"])}  •  {escape(hadith["attribution"])}\n\n'
        f'🌿 <b>شرح الحديث</b>\n{escape(hadith["explanation"])}\n\n'
        f"✨ <b>من فوائد الحديث</b>\n{benefits}\n\n"
        f'📚 <b>التخريج والمراجع</b>\n<blockquote expandable>{escape(hadith["reference"])}</blockquote>\n\n'
        '🔗 <b>المصدر:</b> <a href="https://hadeethenc.com/ar/browse/hadith/4560">موسوعة الأحاديث النبوية (HadeethEnc)</a>'
    )


def dhikr_preview():
    with (Path(__file__).parent / "adhkar.json").open(encoding="utf-8") as file:
        entries = json.load(file)
    dhikr = entries[0]
    count = f'🔢 <b>العدد:</b> {escape(dhikr["count"])}\n\n' if dhikr["count"] else ""
    return (
        "📿 <b>ذِكر اليوم</b>\n<i>معاينة للأدمن</i>\n\n"
        f'<b>{escape(dhikr["title"])}</b>\n'
        f'<blockquote>{escape(dhikr["text"])}</blockquote>\n\n'
        f'{count}'
        "✨ <b>فَضْل الذكر</b>\n"
        f'قال رسول الله ﷺ:\n<blockquote>{escape(dhikr["virtue"])}</blockquote>\n\n'
        f'📚 <b>التخريج:</b> {escape(dhikr["reference"])}\n'
        f'🔗 <b>المصدر:</b> <a href="{escape(dhikr["url"])}">{escape(dhikr["source"])}</a>'
    )


def friday_preview():
    return (
        "🕌 <b>نفحات الجمعة</b>\n<i>معاينة للأدمن</i>\n\n"
        "🌿 <b>الإكثار من الصلاة على النبي ﷺ</b>\n\n"
        "قال رسول الله ﷺ في شأن يوم الجمعة:\n"
        "<blockquote>فَأَكْثِرُوا عَلَيَّ مِنَ الصَّلَاةِ فِيهِ، فَإِنَّ صَلَاتَكُمْ مَعْرُوضَةٌ عَلَيَّ.</blockquote>\n\n"
        "✨ اغتنم يوم الجمعة بالإكثار من الصلاة والسلام على رسول الله ﷺ.\n\n"
        "📚 <b>التخريج:</b> سنن أبي داود (1047)، وصححه الألباني.\n"
        '🔗 <b>المصدر:</b> <a href="https://sunnah.com/abudawud:1047">سنن أبي داود</a>'
    )


def quiz_payload(admin_id):
    return {
        "chat_id": int(admin_id),
        "question": "🧠 اختبر معلوماتك | في أي سورة وردت البسملة في رسالة سليمان عليه السلام؟",
        "description": "اختر الإجابة الصحيحة لتعرف الدليل. (معاينة للأدمن)",
        "options": [
            {"text": "سورة الكهف"},
            {"text": "سورة النمل"},
            {"text": "سورة القصص"},
            {"text": "سورة مريم"},
        ],
        "type": "quiz",
        "correct_option_ids": [1],
        "is_anonymous": True,
        "explanation": 'وردت البسملة في رسالة سليمان عليه السلام في <a href="https://quranenc.com/ar/browse/arabic_moyassar/27/30">سورة النمل، الآية 30</a>.',
        "explanation_parse_mode": "HTML",
    }


def main():
    token = os.environ.get("BOT_TOKEN", "")
    admin_id = os.environ.get("ADMIN_ID", "").strip()
    # Positive numeric Telegram IDs belong to private users, not channels.
    if not token or not admin_id.isascii() or not admin_id.isdigit() or int(admin_id) <= 0:
        raise ValueError("BOT_TOKEN and a private numeric ADMIN_ID are required")

    # Load and validate all selected previews before sending any of them.
    available = {
        "quran": ("Quran preview", quran_preview),
        "hadith": ("Hadith preview", hadith_preview),
        "dhikr": ("Dhikr preview", dhikr_preview),
        "friday": ("Friday preview", friday_preview),
    }
    kind = os.environ.get("PREVIEW_KIND", "all")
    if kind not in (*available, "all", "quiz", "weekly"):
        raise ValueError("Invalid preview kind")
    if kind == "all":
        selected = available.values()
    elif kind == "weekly":
        selected = [available["friday"]]
    elif kind == "quiz":
        selected = []
    else:
        selected = [available[kind]]
    previews = [(title, build()) for title, build in selected]
    quiz = quiz_payload(admin_id) if kind in ("all", "weekly", "quiz") else None
    if any(not post or len(post) > 4000 for _, post in previews):
        raise ValueError("A preview exceeds the safe Telegram message length")

    def telegram(method, payload):
        result = request_json(f"https://api.telegram.org/bot{token}/{method}", payload)
        if result.get("ok") is not True:
            raise RuntimeError("Telegram rejected the request")
        return result["result"]

    chat = telegram("getChat", {"chat_id": int(admin_id)})
    if chat.get("type") != "private" or str(chat.get("id")) != admin_id:
        raise RuntimeError("ADMIN_ID is not the configured private Telegram chat")

    for title, post in previews:
        sent = telegram("sendMessage", {
            "chat_id": int(admin_id),
            "text": post,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        })
        if sent.get("chat", {}).get("type") != "private" or str(sent["chat"]["id"]) != admin_id:
            raise RuntimeError("Unexpected message destination")
        if not any(entity.get("type") == "text_link" for entity in sent.get("entities", [])):
            raise RuntimeError("Telegram did not return a clickable source link")
        if not any(entity.get("type") == "blockquote" for entity in sent.get("entities", [])):
            raise RuntimeError("Telegram did not return the quote formatting")
        print(f"{title}: delivered to private admin with clickable source and quotation")

    if quiz:
        sent = telegram("sendPoll", quiz)
        poll = sent.get("poll", {})
        if sent.get("chat", {}).get("type") != "private" or str(sent["chat"]["id"]) != admin_id:
            raise RuntimeError("Unexpected quiz destination")
        if poll.get("type") != "quiz" or poll.get("correct_option_ids") != [1] or len(poll.get("options", [])) != 4:
            raise RuntimeError("Unexpected quiz format")
        if not any(entity.get("type") == "text_link" for entity in poll.get("explanation_entities", [])):
            raise RuntimeError("Quiz explanation link missing")
        print("Quiz preview: delivered to private admin with verified correct answer and source")


if __name__ == "__main__":
    main()
