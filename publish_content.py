"""Publish one approved content slot to the configured Telegram channels."""
import argparse
import os
import time
from datetime import datetime, date, timedelta, timezone
from content import (quran_content, hadith_content, dhikr_content, friday_content,
                     telegram, message_payloads, verify_delivery, ApiRequestError)
from weekly_quiz import weekly_quiz_payload, write_receipt

YEMEN = timezone(timedelta(hours=3))
STICKER_FILE_ID = "CAACAgQAAxkBAAFJ0dFqCNqgqqCjECNmTxnrb4BkgfqbQgACOQ4AAmzbwVJxfz2bNDpn8TsE"
# Keep historical cron keys and their original advances for delayed runs.
LEGACY_SCHEDULE = {
    "15 2 * * *": "morning",
    "35 9 * * *": "quran",
    "20 13 * * *": "dhikr",
    "35 16 * * 5": "quiz",
    "45 19 * * *": "morning",
    "5 3 * * *": "quran",
    "50 6 * * *": "dhikr",
    "5 10 * * 5": "quiz",
    "45 18 * * *": "morning",
    "45 17 * * *": "morning",
    "5 2 * * *": "quran",
    "50 5 * * *": "dhikr",
    "5 9 * * 5": "quiz",
    "15 18 * * *": "morning",
    "35 1 * * *": "quran",
    "20 5 * * *": "dhikr",
}
SCHEDULE = {
    "21 21 * * *": "quran",
    "9 3 * * *": "morning",
    "28 8 * * *": "dhikr",
    "35 8 * * 5": "quiz",
}
SCHEDULE_ADVANCE_MINUTES = {
    "15 2 * * *": 0,
    "35 9 * * *": 0,
    "20 13 * * *": 0,
    "35 16 * * 5": 0,
    "45 19 * * *": 390,
    "5 3 * * *": 390,
    "50 6 * * *": 390,
    "5 10 * * 5": 390,
    "45 18 * * *": 450,
    "45 17 * * *": 510,
    "5 2 * * *": 450,
    "50 5 * * *": 450,
    "5 9 * * 5": 450,
    "15 18 * * *": 480,
    "35 1 * * *": 480,
    "20 5 * * *": 480,
    "35 8 * * 5": 480,
    # Selected from measured pre-start and delivery delays (28 Dec 2026).
    "21 21 * * *": 399,
    "9 3 * * *": 231,
    "28 8 * * *": 392,
}


def scheduled_day(cron, now):
    """Use the intended slot date, including the previous-evening morning trigger."""
    utc_now = now.astimezone(timezone.utc)
    minute, hour, _, _, weekday = cron.split()
    slot = utc_now.replace(hour=int(hour), minute=int(minute), second=0, microsecond=0)
    if slot > utc_now:
        slot -= timedelta(days=1)
    if weekday != "*":
        slot -= timedelta(days=(slot.weekday() - (int(weekday) - 1)) % 7)
    advance = timedelta(minutes=SCHEDULE_ADVANCE_MINUTES[cron])
    return (slot + advance).astimezone(YEMEN).date()


def actual_kind(kind, day):
    if kind == "morning":
        return "friday" if day.weekday() == 4 else "hadith"
    return kind


def content_for(kind, day):
    builders = {"hadith": hadith_content, "quran": quran_content,
                "dhikr": dhikr_content, "friday": friday_content}
    if kind == "quiz":
        return weekly_quiz_payload(0, day)
    return builders[kind](day)


def channel_ids(raw):
    ids = list(dict.fromkeys(value.strip() for value in raw.split(",") if value.strip()))
    if not ids:
        raise ValueError("CHANNEL_IDS is empty")
    # Only explicitly configured channel usernames or negative Telegram IDs.
    if not all((v.startswith("-") and v[1:].isascii() and v[1:].isdigit())
               or (v.startswith("@") and len(v) > 1) for v in ids):
        raise ValueError("CHANNEL_IDS must contain channel IDs or usernames")
    return ids


def notify_admin(token, text):
    admin_id = os.environ.get("ADMIN_ID", "").strip()
    if not admin_id.isascii() or not admin_id.isdigit() or int(admin_id) <= 0:
        return
    try:
        chat = telegram(token, "getChat", {"chat_id": int(admin_id)})
        if chat.get("type") == "private" and chat.get("id") == int(admin_id):
            telegram(token, "sendMessage", {"chat_id": int(admin_id), "text": text})
    except RuntimeError:
        print("Admin error notification could not be delivered")


def send_separator(token, channel):
    """Send one separator after confirmed content; never re-send the content if it fails."""
    try:
        time.sleep(1.1)
        sent = telegram(token, "sendSticker", {"chat_id": channel, "sticker": STICKER_FILE_ID})
        chat = sent.get("chat", {})
        if chat.get("type") != "channel" or chat.get("id") != channel or not sent.get("sticker", {}).get("file_id"):
            raise RuntimeError("Unexpected sticker delivery")
        print("Separator sticker delivered")
    except (RuntimeError, ValueError, KeyError):
        print("Separator sticker failed or was unverified; content already delivered, do not resend")


def publish(kind, day, token, raw_ids):
    print(f"Preparing {kind} content", flush=True)
    post = content_for(kind, day)
    if kind != "quiz":
        message_payloads(0, post)  # validate all parts before any channel writes
    print("Content validated; checking channel destinations", flush=True)
    destinations = []
    for configured in channel_ids(raw_ids):
        key = int(configured) if configured.startswith("-") else configured
        chat = telegram(token, "getChat", {"chat_id": key})
        if chat.get("type") != "channel":
            raise RuntimeError("Configured destination is not a Telegram channel")
        channel = chat["id"]
        if channel not in destinations:
            destinations.append(channel)

    print(f"Channel preflight complete: {len(destinations)} destination(s); starting delivery", flush=True)
    successful, failed = 0, 0
    confirmed_at = None
    for channel in destinations:
        delivered_parts = 0
        try:
            if kind == "quiz":
                payload = {**post, "chat_id": channel}
                sent = telegram(token, "sendPoll", payload)
                verify_delivery(sent, channel, "channel", payload)
                last_sent = sent
            else:
                payloads = message_payloads(channel, post)
                first_sent = None
                for index, payload in enumerate(payloads):
                    if index:
                        time.sleep(1.1)
                    sent = telegram(token, "sendMessage", payload)
                    verify_delivery(sent, channel, "channel")
                    delivered_parts += 1
                    if first_sent is None:
                        first_sent = sent
                last_sent = sent
                sent = first_sent
                if len(payloads) > 1:
                    print(f"Verified all {len(payloads)} related message parts")
            published_at = datetime.fromtimestamp(sent["date"], timezone.utc).astimezone(YEMEN)
            last_at = datetime.fromtimestamp(last_sent["date"], timezone.utc).astimezone(YEMEN)
            confirmed_at = max(confirmed_at, last_at) if confirmed_at else last_at
            successful += 1
            print(f"Published {kind} to a channel at {published_at.isoformat()}")
            send_separator(token, channel)
        except (RuntimeError, ValueError, KeyError) as error:
            # Delivery may be ambiguous after a network error; never auto-resend.
            failed += 1
            detail = str(error) if isinstance(error, ApiRequestError) else type(error).__name__
            print(f"Failed or unverified delivery for {kind}; verified parts: {delivered_parts}; {detail}; inspect before retrying", flush=True)
    print(f"Publication result: {successful} successful, {failed} failed")
    if failed:
        raise RuntimeError(f"Publication incomplete: {successful} successful, {failed} failed")
    if confirmed_at is not None:
        write_receipt(kind, day, confirmed_at, post)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Build content without Telegram credentials or sends")
    parser.add_argument("--kind", choices=["morning", "quran", "dhikr", "quiz", "friday", "hadith"])
    parser.add_argument("--date", type=date.fromisoformat, help="Test content for a date; dry run only")
    args = parser.parse_args()
    if args.date and not args.dry_run:
        raise ValueError("--date is for dry-run only")
    now = datetime.now(YEMEN)
    cron = os.environ.get("POST_SCHEDULE", "")
    scheduled_kind = SCHEDULE.get(cron) or LEGACY_SCHEDULE.get(cron)
    day = args.date or (scheduled_day(cron, now) if scheduled_kind and not args.kind else now.date())
    kind = args.kind or scheduled_kind or os.environ.get("POST_KIND")
    if kind not in ("morning", "quran", "dhikr", "quiz", "friday", "hadith"):
        raise ValueError("No valid publication slot selected")
    kind = actual_kind(kind, day)
    if scheduled_kind and not args.kind:
        print(f"Scheduled slot: {cron} | intended content date: {day.isoformat()} | kind: {kind}")
    if args.dry_run:
        post = content_for(kind, day)
        if kind != "quiz":
            message_payloads(0, post)
        print(f"Dry run: {kind} content built for {day.isoformat()}; no messages sent")
        return

    # A GitHub rerun may duplicate delivery. Review failed sends before using a new manual dispatch.
    if os.environ.get("GITHUB_RUN_ATTEMPT", "1") != "1":
        raise RuntimeError("Do not rerun channel posting automatically; review the first attempt")
    token = os.environ.get("BOT_TOKEN", "")
    if not token:
        raise ValueError("BOT_TOKEN is not configured")
    try:
        publish(kind, day, token, os.environ.get("CHANNEL_IDS", ""))
    except (ValueError, RuntimeError, KeyError) as error:
        detail = str(error) if isinstance(error, ApiRequestError) else type(error).__name__
        print(f"Publication error: {detail}", flush=True)
        run = os.environ.get("GITHUB_RUN_ID", "")
        run_url = f"https://github.com/Abdullah-Bashaaib/GumBot-Telegram/actions/runs/{run}" if run.isdigit() else ""
        notify_admin(token, f"⚠️ تعثر نشر {kind}. راجع سجل التشغيل قبل إعادة النشر.\n{run_url}")
        raise RuntimeError(f"{kind} publication failed: {type(error).__name__}; see safe diagnostics") from None


if __name__ == "__main__":
    main()
