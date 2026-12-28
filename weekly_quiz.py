"""Build the weekly poll from verified, already-published channel content."""
import io
import json
import os
import random
import re
import subprocess
from datetime import date, datetime, timedelta, timezone
from html import escape, unescape
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile, BadZipFile
from content import load_data

YEMEN = timezone(timedelta(hours=3))
REPO = "Abdullah-Bashaaib/GumBot-Telegram"
WORKFLOW_ID = 467307814
BRANCH = "post_topic.py"
KINDS = ("quran", "hadith", "dhikr", "friday")
RECEIPT = "quiz-receipt.json"
PREFIX = "weekly-receipt-"


def write_receipt(kind, day, published_at, post):
    """Called only after every configured channel has confirmed all parts."""
    path = os.environ.get("QUIZ_RECEIPT_PATH")
    if path and kind in KINDS:
        data = {"version": 1, "kind": kind, "day": day.isoformat(),
                "published_at": published_at.isoformat(),
                "parts": [post] if isinstance(post, str) else post}
        try:
            Path(path).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except OSError:
            raise RuntimeError("Content delivered, but weekly receipt could not be saved") from None
        print("Weekly quiz receipt saved for confirmed content")


def week_start(day):
    # Saturday through Friday, in Yemen.
    return day - timedelta(days=(day.weekday() + 2) % 7)


def gh_api(endpoint):
    if not os.environ.get("GH_TOKEN"):
        raise RuntimeError("GH_TOKEN is required to read publication receipts")
    try:
        return subprocess.run(["gh", "api", endpoint], capture_output=True,
                              check=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("Could not read verified publication receipts") from None


def api_json(endpoint):
    return json.loads(gh_api(endpoint))


def valid_record(record, day, now):
    try:
        if record["version"] != 1 or record["kind"] not in KINDS:
            return False
        intended = date.fromisoformat(record["day"])
        published = datetime.fromisoformat(record["published_at"])
        if published.tzinfo is None:
            return False
        local = published.astimezone(YEMEN)
        parts = record["parts"]
        return (week_start(day) <= intended <= day
                and week_start(day) <= local.date() <= day
                and local <= now
                and isinstance(parts, list) and 0 < len(parts) <= 60
                and all(isinstance(p, str) and 0 < len(p) <= 4000 for p in parts))
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def load_history(day, now=None):
    """Read only successful runs of the channel publisher and their receipts."""
    now = now or datetime.now(YEMEN)
    start = week_start(day) - timedelta(days=1)
    end = day + timedelta(days=1)
    records = []
    for page in range(1, 11):
        endpoint = (f"repos/{REPO}/actions/workflows/{WORKFLOW_ID}/runs"
                    f"?branch={BRANCH}&status=success&created={start}..{end}"
                    f"&per_page=100&page={page}")
        runs = api_json(endpoint)["workflow_runs"]
        for run in runs:
            if (run.get("workflow_id") != WORKFLOW_ID or run.get("head_branch") != BRANCH
                    or run.get("conclusion") != "success"):
                continue
            run_id = int(run["id"])
            artifacts = api_json(f"repos/{REPO}/actions/runs/{run_id}/artifacts")["artifacts"]
            for artifact in artifacts:
                if (artifact.get("name") != f"{PREFIX}{run_id}" or artifact.get("expired")
                        or not 0 < artifact.get("size_in_bytes", 0) <= 300000):
                    continue
                raw = gh_api(f"repos/{REPO}/actions/artifacts/{int(artifact['id'])}/zip")
                try:
                    with ZipFile(io.BytesIO(raw)) as archive:
                        info = archive.getinfo(RECEIPT)
                        if info.file_size > 300000:
                            continue
                        record = json.loads(archive.read(info))
                except (BadZipFile, KeyError, ValueError):
                    print("Invalid weekly receipt ignored")
                    continue
                if valid_record(record, day, now):
                    records.append(record)
        if len(runs) < 100:
            break
    # An accidental duplicate receipt must not give extra weight to the same post.
    unique = {}
    for item in records:
        key = (item["kind"], item["day"], tuple(item["parts"]))
        unique.setdefault(key, item)
    return sorted(unique.values(), key=lambda item: (item["day"], item["kind"], item["published_at"]))


def plain(value):
    return " ".join(unescape(re.sub(r"<[^>]*>", "", value)).split())


def source_of(post):
    links = re.findall(r'<a href="([^"]+)">', post)
    if not links:
        return None
    link = unescape(links[-1])
    url = urlsplit(link)
    return link if url.scheme == "https" and url.hostname in {
        "quranenc.com", "www.quranenc.com", "hadeethenc.com", "www.hadeethenc.com",
        "sunnah.com", "www.sunnah.com", "islamhouse.com", "www.islamhouse.com",
    } else None


def excerpt(text, limit=115):
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + "…"


def questions(records):
    """Question, exact answer and distractors grounded in published text."""
    entries = []
    tafsirs = []
    benefits = []
    all_surahs = list(dict.fromkeys(row[3] for row in load_data("quran_sections.json")["sections"]))
    dhikr_choices = [item["text"] for item in load_data("adhkar.json") if len(item["text"]) <= 100]
    friday_titles = [item["title"] for item in load_data("weekly_content.json")["friday"]]
    for record in records:
        kind = record["kind"]
        for part in record["parts"]:
            source = source_of(part)
            blocks = re.findall(r"<blockquote(?: [^>]*)?>(.*?)</blockquote>", part, re.S)
            if not source or not blocks:
                continue
            if kind == "quran":
                label = re.search(r"<i>سورة (.*?) • الآيات", part)
                if not label:
                    continue
                surah = plain(label.group(1))
                for verse, number in re.findall(r"([^\n]+?) ﴿(\d+)﴾", blocks[0]):
                    verse = plain(verse)
                    if 5 <= len(verse) <= 160:
                        entries.append((kind, f"في أي سورة وردت الآية المنشورة: ﴿{verse}﴾؟",
                                        surah, [s for s in all_surahs if s != surah],
                                        source, record["day"], False))
                        explanation = re.search(
                            rf"<b>الآية {number}</b>\s*([^<]+)", part)
                        if explanation:
                            answer = plain(explanation.group(1))
                            if 12 <= len(answer) <= 100:
                                tafsirs.append((verse, answer, source, record["day"], part))
            elif kind == "dhikr":
                title = re.search(r"<b>ذِكر اليوم</b>.*?<b>(.*?)</b>", part, re.S)
                if not title:
                    continue
                title = plain(title.group(1))
                answer = plain(blocks[0])
                if 3 <= len(answer) <= 100:
                    entries.append((kind, f"أي ذكر نُشر تحت عنوان «{title}»؟",
                                    answer, dhikr_choices, source, record["day"], True))
                count = re.search(r"<b>العدد:</b>\s*(\d+)", part)
                if count:
                    entries.append((kind, f"كم مرة ورد في منشور ذكر «{title}»؟",
                                    count.group(1), ["1", "3", "10", "33", "70", "100"],
                                    source, record["day"], True))
            elif kind == "friday":
                title = re.search(r"<b>نفحات الجمعة</b>.*?<b>(.*?)</b>", part, re.S)
                if title:
                    entries.append((kind, f"ما موضوع نفحة الجمعة التي ورد فيها «{excerpt(plain(blocks[0]))}»؟",
                                    plain(title.group(1)), friday_titles,
                                    source, record["day"], True))
            elif kind == "hadith":
                quote = excerpt(plain(blocks[0]))
                match = re.search(r"<b>الحكم:</b>\s*(.*?)\s*•", part)
                if match:
                    grade = plain(match.group(1))
                    entries.append((kind, f"ما الحكم الذي ورد في منشور الحديث «{quote}»؟",
                                    grade, ["صحيح", "حسن", "صحيح لغيره", "حسن لغيره", "حسن صحيح"],
                                    source, record["day"], False))
                match = re.search(r"<b>من فوائد الحديث</b>\s*(.*?)\s*📚", part, re.S)
                if match:
                    for line in match.group(1).splitlines():
                        if line.startswith("• "):
                            answer = plain(line[2:])
                            if 12 <= len(answer) <= 100:
                                benefits.append((quote, answer, source, record["day"], part))
    # Use the exact wording from the posted interpretation/benefits; alternatives
    # are other published explanations, not invented religious assertions.
    for kind, pool, wording in (
            ("quran", tafsirs, "أي تفسير ورد في المنشور للآية ﴿{}﴾؟"),
            ("hadith", benefits, "أي فائدة وردت نصًا في منشور الحديث «{}»؟")):
        for clue, answer, source, day, part in pool:
            wrong = [other[1] for other in pool
                     if other[1] != answer and other[1] not in plain(part)]
            entries.append((kind, wording.format(clue), answer, wrong, source, day, True))
    return entries


def quiz_from_records(chat_id, day, records, preview=False, now=None):
    now = now or datetime.now(YEMEN)
    records = [r for r in records if valid_record(r, day, now)]
    rng = random.Random(day.isoformat())
    available = []
    for kind, question, answer, alternatives, source, posted_day, substantive in questions(records):
        wrong = list(dict.fromkeys(opt for opt in alternatives
                                  if opt != answer and 0 < len(opt) <= 100))
        if len(wrong) < 3 or not 0 < len(answer) <= 100:
            continue
        options = [answer, *rng.sample(wrong, 3)]
        rng.shuffle(options)
        available.append((kind, substantive, question, answer, options, source, posted_day))
    if not available:
        raise ValueError("No eligible verified weekly posts; quiz not sent")
    # Rotate topic among the actually available posts, prioritizing meaning/count
    # questions over source/grade questions within a topic.
    kinds = sorted(set(item[0] for item in available))
    kind = kinds[(day.toordinal() // 7) % len(kinds)]
    options = [item for item in available if item[0] == kind]
    preferred = [item for item in options if item[1]]
    _, _, question, answer, choices, source, posted_day = rng.choice(preferred or options)
    print(f"Weekly quiz selected from verified {kind} post dated {posted_day}")
    return {
        "chat_id": chat_id,
        "question": "🧠 مراجعة الأسبوع | " + question,
        "description": "من منشورات القناة لهذا الأسبوع." + (" (معاينة للأدمن)" if preview else ""),
        "options": [{"text": value} for value in choices],
        "type": "quiz",
        "correct_option_ids": [choices.index(answer)],
        "is_anonymous": True,
        "explanation": f"من منشور {posted_day}: {escape(answer)}. <a href=\"{escape(source)}\">المصدر</a>",
        "explanation_parse_mode": "HTML",
    }


def weekly_quiz_payload(chat_id, day=None, preview=False):
    day = day or datetime.now(YEMEN).date()
    return quiz_from_records(chat_id, day, load_history(day), preview)
