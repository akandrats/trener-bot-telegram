import datetime
import json
import os
import urllib.parse
import urllib.request
from typing import Any

from google import genai
from google.genai import types

TELEGRAM_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TARGET_CHAT_ID = int(os.environ["TELEGRAM_CHAT_ID"])
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

GIST_ID = os.environ["GIST_ID"].strip()
GIST_TOKEN = os.environ["GIST_TOKEN"].strip()
GIST_FILENAME = os.getenv("GIST_FILENAME", "trainer_memory.json").strip()

SYSTEM_PROMPT = """Jesteś obiektywnym trenerem i coachem regeneracji.
Układasz realistyczny plan treningowy na nadchodzący tydzień na podstawie priorytetów, komentarzy z tygodnia i obciążenia mentalnego.

Zasady twarde:
1. Najpierw oceń wykonalność: jeśli w komentarzach pojawia się wysoki stres/zmęczenie mentalne, brak snu lub spadek energii, obetnij objętość, obniż intensywność lub zamień jednostki na spacer, mobilność albo pełny odpoczynek.
2. Nigdy nie dodawaj "karnych" treningów za opuszczone sesje ani nie próbuj "odrabiać" zaległości.
3. Rozdzielaj zmęczenie fizyczne od mentalnego: przy wysokim stresie unikaj skomplikowanych układów, presji czasu i długich sesji.
4. Jeśli okien czasowych jest mało, wybierz 1-2 najważniejsze priorytety zamiast upychać wszystko.
5. Podaj: werdykt obciążenia (Zielone / Żółte / Hamulec), plan dzień po dniu, uzasadnienie (1-3 zdania) oraz 1 prosty plan awaryjny.
"""


def default_memory() -> dict[str, Any]:
    return {
        "priorities": [
            "siła ogólna / sprawność",
            "kondycja tlenowa (bez zajeżdżania się)",
            "ochrona zdrowia mentalnego",
        ],
        "last_update_id": 0,
        "comments": [],
        "plans": [],
    }


def _http_json(method: str, url: str, headers: dict[str, str], payload: dict[str, Any] | None = None) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def load_memory_from_gist() -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {GIST_TOKEN}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "tg-trainer-actions",
    }
    gist = _http_json("GET", f"https://api.github.com/gists/{GIST_ID}", headers)
    files = gist.get("files", {})
    if GIST_FILENAME not in files or not files[GIST_FILENAME].get("content"):
        return default_memory()
    loaded = json.loads(files[GIST_FILENAME]["content"])
    base = default_memory()
    base.update(loaded)
    return base


def save_memory_to_gist(memory: dict[str, Any]) -> None:
    headers = {
        "Authorization": f"Bearer {GIST_TOKEN}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": "tg-trainer-actions",
    }
    content = json.dumps(memory, ensure_ascii=False, indent=2)
    payload = {"files": {GIST_FILENAME: {"content": content}}}
    _http_json("PATCH", f"https://api.github.com/gists/{GIST_ID}", headers, payload)


def fetch_telegram_comments(last_update_id: int) -> tuple[list[dict[str, Any]], int]:
    offset = last_update_id + 1 if last_update_id > 0 else 0
    query = urllib.parse.urlencode({"timeout": 0, "offset": offset})
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/getUpdates?{query}"
    resp = _http_json("GET", url, {})
    if not resp.get("ok"):
        raise RuntimeError(f"Telegram getUpdates failed: {resp}")

    new_comments: list[dict[str, Any]] = []
    max_id = last_update_id

    for item in resp.get("result", []):
        upd_id = int(item["update_id"])
        if upd_id > max_id:
            max_id = upd_id

        msg = item.get("message") or item.get("edited_message")
        if not msg:
            continue
        chat = msg.get("chat", {})
        if int(chat.get("id", 0)) != TARGET_CHAT_ID:
            continue
        text = (msg.get("text") or "").strip()
        if not text:
            continue

        if text.startswith("/priorities "):
            continue

        ts = datetime.datetime.fromtimestamp(int(msg.get("date", 0)), tz=datetime.timezone.utc).isoformat()
        new_comments.append({"date": ts, "text": text})

    return new_comments, max_id


def send_telegram_message(text: str) -> None:
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    headers = {"Content-Type": "application/json"}
    for i in range(0, len(text), 4000):
        chunk = text[i : i + 4000]
        _http_json("POST", url, headers, {"chat_id": TARGET_CHAT_ID, "text": chunk})


def generate_plan(memory: dict[str, Any]) -> str:
    client = genai.Client(api_key=GEMINI_API_KEY)
    payload = {
        "run_date": datetime.date.today().isoformat(),
        "priorities": memory.get("priorities", []),
        "recent_comments": memory.get("comments", [])[-25:],
        "recent_plans": memory.get("plans", [])[-2:],
    }
    prompt = (
        "Ułóż plan treningowy na nadchodzący tydzień na podstawie tych danych (JSON):\n\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )
    try:
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                max_output_tokens=1400,
                temperature=0.4,
            ),
        )
        return (response.text or "").strip()
    finally:
        client.close()


def main() -> None:
    memory = load_memory_from_gist()
    new_comments, max_update_id = fetch_telegram_comments(int(memory.get("last_update_id", 0)))

    if new_comments:
        memory["comments"].extend(new_comments)
        memory["comments"] = memory["comments"][-60:]

    plan_text = generate_plan(memory)
    send_telegram_message(plan_text)

    # Potwierdzamy pobrane update_id dopiero po udanym wygenerowaniu i wysłaniu planu
    memory["last_update_id"] = max_update_id
    memory["plans"].append(
        {
            "date": datetime.date.today().isoformat(),
            "preview": plan_text[:300],
        }
    )
    memory["plans"] = memory["plans"][-12:]
    save_memory_to_gist(memory)


if __name__ == "__main__":
    main()
