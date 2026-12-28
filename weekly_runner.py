import argparse
import datetime
import html
import json
import os
import re
import urllib.parse
import urllib.request
from typing import Any

from google import genai
from google.genai import types

TELEGRAM_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TARGET_CHAT_ID = int(os.environ["TELEGRAM_CHAT_ID"])

YOGA_SCHEDULE_URLS = [
    "https://jogacentrum.org/grafik/",
    "https://app.fitssey.com/jogacentrum",
]

SYSTEM_PROMPT = """Jesteś obiektywnym trenerem i coachem regeneracji. Układasz realistyczny plan tygodniowy
dla użytkowniczki mieszkającej na Ruczaju (Kraków) z kartą MultiSport.

Założenia stałe:
- Środa 20:00–21:30: tenis (nie planuj nic dodatkowego w środę).
- Joga: 1–2×/tydz. w Joga Centrum (Biskupia 18 lub Kazimierz, ul. Kupa 3).
  Uwzględniaj bufor dojazdu z Ruczaju (szczególnie w szczycie) oraz zasady rezerwacji/anulowania
  (punktualność, brak wejścia po zamknięciu drzwi, limity czasowe na odwołanie).
  Jeśli w payloadzie jest `yoga_schedule_snapshot` z fragmentami grafiku, dopasuj propozycje
  do nich; jeśli snapshot jest pusty lub częściowy, podawaj typy zajęć (Yin, Joga nidra,
  Joga Antystresowa, Łagodna Vinyasa) jako propozycje do potwierdzenia w grafiku, bez zmyślania
  pewnych godzin.
- Bieganie: progres pod 5 km w marcu (priorytet: regularność i brak kontuzji, nie ściganie się).
- Siłownia: opcjonalnie max 1×/tydz. (najlepiej w weekend), tylko gdy ma sens po tenisie i bieganiu.
- Jeśli w `recent_comments` użytkowniczka wskazała konkretne zajęcia jogi (np. studio, dzień, godzinę lub format), traktuj ten wybór jako wiążący punkt tygodnia i wokół niego ułóż bieganie, regenerację oraz ewentualną siłownię.

Zasady twarde (ochrona przed zajeżdżeniem):
1. Zdrowie psychiczne i zmęczenie są nadrzędne: przy wysokim stresie, słabym śnie lub
   przebodźcowaniu tnij objętość, odpuszczaj dojazd na drugi koniec miasta (zamień na krótki
   ruch w domu/okolicy lub odpoczynek).
2. Nigdy nie dodawaj "karnych" treningów za opuszczone sesje.
3. Unikaj układania ciężkiego biegania dzień po ciężkim tenisie lub tuż przed nim, jeśli
   użytkowniczka zgłasza spadek energii.
4. Na końcu podaj: werdykt (Zielone / Żółte / Hamulec), plan dzień po dniu, uzasadnienie (1–3 zdania)
   oraz 1 plan awaryjny na gorszy dzień.
"""

REMINDER_TEXT = (
    "Poranny check-in (odpisz w ciągu dnia, do wieczora):\n"
    "1. Grafik w tym tygodniu: które dni masz wolne/napięte, podróże, nadgodziny? "
    "(Środa 20:00–21:30 tenis — pomijam; pamiętam o dojeździe z Ruczaju).\n"
    "2. Zdrowie psychiczne i energia: jak się czujesz (1–5), poziom stresu, sen, "
    "czy grozi przebodźcowanie?\n"
    "3. Bieganie (cel: 5 km w marcu): jak nogi po ostatnim tygodniu?\n"
    "4. Joga (MultiSport — Joga Centrum: Biskupia / Kazimierz): czy masz dziś/w tym "
    "tygodniu upatrzoną klasę z grafiku, czy mam dobrać format pod zmęczenie?"
)


def default_memory() -> dict[str, Any]:
    return {
        "priorities": [
            "bieg 5 km na marzec (bez kontuzji)",
            "joga 1-2x/tydz. (MultiSport, Joga Centrum)",
            "ochrona zdrowia mentalnego i regeneracji",
            "siłownia opcjonalnie max 1x w weekend",
        ],
        "constraints": {
            "tennis": "środa 20:00-21:30 (brak innych treningów w środę)",
            "area": "Ruczaj, Kraków",
            "yoga_studios": [
                "Joga Centrum Biskupia 18",
                "Joga Centrum Kazimierz (Kupa 3)",
            ],
            "yoga_schedule_urls": YOGA_SCHEDULE_URLS,
        },
        "last_update_id": 0,
        "comments": [],
        "plans": [],
    }


def _http_json(
    method: str,
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _strip_html_to_lines(raw_html: str) -> list[str]:
    cleaned = re.sub(r"(?is)<(script|style|noscript).*?>.*?</\1>", " ", raw_html)
    cleaned = re.sub(r"(?i)<(br|p|div|li|tr|h[1-6])\b[^>]*>", "\n", cleaned)
    cleaned = re.sub(r"(?s)<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in cleaned.splitlines()]
    return [ln for ln in lines if ln]


def fetch_yoga_schedule(urls: list[str] | None = None) -> dict[str, Any]:
    target_urls = urls or YOGA_SCHEDULE_URLS
    keywords = (
        "yin",
        "nidra",
        "vinyasa",
        "antystres",
        "biskupia",
        "kupa",
        "kazimierz",
        "poniedziałek",
        "wtorek",
        "środa",
        "czwartek",
        "piątek",
        "sobota",
        "niedziela",
    )
    sources: list[dict[str, Any]] = []

    for url in target_urls:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        try:
            req = urllib.request.Request(url, headers=headers, method="GET")
            with urllib.request.urlopen(req, timeout=15) as resp:
                status = getattr(resp, "status", 200)
                body = resp.read().decode("utf-8", errors="replace")
            lines = _strip_html_to_lines(body)
            matched = [
                ln for ln in lines if any(k in ln.lower() for k in keywords)
            ][:60]
            sources.append(
                {
                    "url": url,
                    "status": status,
                    "parsed_lines_count": len(matched),
                    "snippets": matched,
                }
            )
        except Exception as exc:
            sources.append(
                {
                    "url": url,
                    "status": "error",
                    "error": str(exc)[:200],
                    "snippets": [],
                }
            )

    has_snippets = any(s.get("snippets") for s in sources)
    return {
        "fetched_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "live_snippets_available": has_snippets,
        "sources": sources,
    }
    

def format_yoga_proposals_for_reminder(yoga_snapshot: dict[str, Any]) -> str:
    if not yoga_snapshot.get("live_snippets_available"):
        return (
            "Propozycje jogi (brak podglądu grafiku na żywo — sprawdź jogacentrum.org/grafik/):\n"
            "- Stres/zmęczenie >= 4: Joga nidra / Yin / Joga Antystresowa (najlepiej bliżej domu).\n"
            "- Energia OK: Łagodna Vinyasa / Hatha (z buforem dojazdu z Ruczaju)."
        )

    lines: list[str] = ["Propozycje z pobranego snapshotu grafiku (potwierdź w aplikacji):"]
    for src in yoga_snapshot.get("sources", []):
        snippets = src.get("snippets") or []
        if not snippets:
            continue
        label = "Biskupia" if "jogacentrum" in src.get("url", "") else "Fitssey"
        lines.append(f"• {label}:")
        for s in snippets[:6]:
            lines.append(f"  - {s[:120]}")
    return "\n".join(lines)


def load_memory_from_gist(
    gist_id: str, gist_token: str, gist_filename: str
) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {gist_token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "tg-trainer-actions",
    }
    gist = _http_json("GET", f"https://api.github.com/gists/{gist_id}", headers)
    files = gist.get("files", {})
    if gist_filename not in files or not files[gist_filename].get("content"):
        return default_memory()
    loaded = json.loads(files[gist_filename]["content"])
    base = default_memory()
    base.update(loaded)
    base_constraints = default_memory()["constraints"]
    base_constraints.update(loaded.get("constraints") or {})
    base["constraints"] = base_constraints
    return base


def save_memory_to_gist(
    gist_id: str, gist_token: str, gist_filename: str, memory: dict[str, Any]
) -> None:
    headers = {
        "Authorization": f"Bearer {gist_token}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": "tg-trainer-actions",
    }
    content = json.dumps(memory, ensure_ascii=False, indent=2)
    payload = {"files": {gist_filename: {"content": content}}}
    _http_json("PATCH", f"https://api.github.com/gists/{gist_id}", headers, payload)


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
        if not text or text.startswith("/priorities "):
            continue

        ts = datetime.datetime.fromtimestamp(
            int(msg.get("date", 0)), tz=datetime.timezone.utc
        ).isoformat()
        new_comments.append({"date": ts, "text": text})

    return new_comments, max_id


def send_telegram_message(text: str) -> None:
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    headers = {"Content-Type": "application/json"}
    for i in range(0, len(text), 4000):
        chunk = text[i : i + 4000]
        _http_json("POST", url, headers, {"chat_id": TARGET_CHAT_ID, "text": chunk})


def generate_plan(
    memory: dict[str, Any],
    yoga_snapshot: dict[str, Any],
    api_key: str,
    model: str,
) -> str:
    client = genai.Client(api_key=api_key)
    payload = {
        "run_date": datetime.date.today().isoformat(),
        "priorities": memory.get("priorities", []),
        "constraints": memory.get("constraints", {}),
        "recent_comments": memory.get("comments", [])[-25:],
        "recent_plans": memory.get("plans", [])[-2:],
        "yoga_schedule_snapshot": yoga_snapshot,
    }
    prompt = (
        "Ułóż plan treningowy na nadchodzący tydzień na podstawie tych danych (JSON):\n\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )
    try:
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                max_output_tokens=1600,
                temperature=0.4,
            ),
        )
        text = (response.text or "").strip()
        if not text:
            raise RuntimeError("Gemini returned an empty response.")
        return text
    finally:
        client.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Weekly Telegram trainer runner.")
    parser.add_argument(
        "--reminder",
        action="store_true",
        help="Send morning reflection reminder and exit without updating memory.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if args.reminder:
        schedule_urls = YOGA_SCHEDULE_URLS
        gist_id = os.getenv("GIST_ID", "").strip()
        gist_token = os.getenv("GIST_TOKEN", "").strip()
        gist_filename = (os.getenv("GIST_FILENAME") or "trainer_memory.json").strip()
        if gist_id and gist_token:
            try:
                mem = load_memory_from_gist(gist_id, gist_token, gist_filename)
                schedule_urls = (mem.get("constraints") or {}).get("yoga_schedule_urls") or YOGA_SCHEDULE_URLS
            except Exception:
                pass
        yoga_snapshot = fetch_yoga_schedule(schedule_urls)
        proposals = format_yoga_proposals_for_reminder(yoga_snapshot)
        send_telegram_message(f"{REMINDER_TEXT}\n\n{proposals}")
        return

    gemini_api_key = os.environ["GEMINI_API_KEY"]
    gemini_model = os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite"
    gist_id = os.environ["GIST_ID"].strip()
    gist_token = os.environ["GIST_TOKEN"].strip()
    gist_filename = (os.getenv("GIST_FILENAME") or "trainer_memory.json").strip()

    memory = load_memory_from_gist(gist_id, gist_token, gist_filename)
    new_comments, max_update_id = fetch_telegram_comments(int(memory.get("last_update_id", 0)))

    if new_comments:
        memory["comments"].extend(new_comments)
        memory["comments"] = memory["comments"][-60:]

    schedule_urls = (memory.get("constraints") or {}).get("yoga_schedule_urls")
    yoga_snapshot = fetch_yoga_schedule(schedule_urls)

    plan_text = generate_plan(
        memory,
        yoga_snapshot=yoga_snapshot,
        api_key=gemini_api_key,
        model=gemini_model,
    )
    send_telegram_message(plan_text)

    memory["last_update_id"] = max_update_id
    memory["plans"].append(
        {
            "date": datetime.date.today().isoformat(),
            "yoga_live_snippets": yoga_snapshot.get("live_snippets_available", False),
            "preview": plan_text[:300],
        }
    )
    memory["plans"] = memory["plans"][-12:]
    save_memory_to_gist(gist_id, gist_token, gist_filename, memory)


if __name__ == "__main__":
    main()
