"""Manual review: only the configured private Telegram admin may receive content."""
import os
import time
from content import (quran_content, hadith_content, dhikr_content, friday_content,
                     telegram, message_payloads, verify_delivery)
from weekly_quiz import weekly_quiz_payload


def main():
    token = os.environ.get("BOT_TOKEN", "")
    admin_id = os.environ.get("ADMIN_ID", "").strip()
    if not token or not admin_id.isascii() or not admin_id.isdigit() or int(admin_id) <= 0:
        raise ValueError("BOT_TOKEN and private numeric ADMIN_ID are required")
    admin_id = int(admin_id)

    available = {"quran": quran_content, "hadith": hadith_content,
                 "dhikr": dhikr_content, "friday": friday_content}
    kind = os.environ.get("PREVIEW_KIND", "all")
    if kind not in (*available, "all", "quiz", "weekly"):
        raise ValueError("Invalid preview kind")
    selected = list(available) if kind == "all" else (
        ["friday"] if kind == "weekly" else [] if kind == "quiz" else [kind])
    previews = [(key, message_payloads(admin_id, available[key](preview=True))) for key in selected]
    quiz = None
    if kind in ("all", "weekly", "quiz"):
        try:
            quiz = weekly_quiz_payload(admin_id, preview=True)
        except ValueError:
            if kind == "quiz":
                raise
            print("No eligible verified weekly posts for quiz preview")

    chat = telegram(token, "getChat", {"chat_id": admin_id})
    if chat.get("type") != "private" or chat.get("id") != admin_id:
        raise RuntimeError("ADMIN_ID is not a private Telegram chat")
    for key, payloads in previews:
        for index, payload in enumerate(payloads):
            if index:
                time.sleep(1.1)
            sent = telegram(token, "sendMessage", payload)
            verify_delivery(sent, admin_id, "private")
        print(f"{key}: delivered to private admin with quote and source ({len(payloads)} parts)")
    if quiz:
        sent = telegram(token, "sendPoll", quiz)
        verify_delivery(sent, admin_id, "private", quiz)
        print("Quiz: delivered to private admin with correct answer and source")


if __name__ == "__main__":
    main()
