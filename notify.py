"""Optional Telegram alerts. Silent no-op unless TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are set."""
import json
import os
import sys
import urllib.request


def send(text):
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return
    try:
        body = json.dumps({"chat_id": chat, "text": text}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=body,
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=15).read()
    except Exception as e:  # an alert must never break a run
        print(f"telegram failed: {type(e).__name__}")


if __name__ == "__main__":
    send(" ".join(sys.argv[1:]) or "nse-options-paper-bot test alert")
