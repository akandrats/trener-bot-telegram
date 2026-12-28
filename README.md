# Telegram Trainer Bot (GitHub Actions + Gemini API)

Cotygodniowy bot-trener z pamięcią w **GitHub Gist** i ochroną przed przeciążeniem mentalnym. Uruchamia się w **GitHub Actions** (niedziela rano: przypomnienie z propozycjami jogi, niedziela wieczorem: aktualizacja planu), a w razie potrzeby można go też odpalić lokalnie po zmianie na czacie.

## Założenia planu
* **Bieganie:** progres pod 5 km na marzec.
* **Joga:** 1–2×/tydz. w Joga Centrum (Biskupia 18 / Kazimierz, MultiSport) z uwzględnieniem dojazdu z Ruczaju.
* **Tenis:** środa 20:00–21:30 (bez dodatkowych sesji w środę).
* **Siłownia:** opcjonalnie max 1× w weekend.

## Pliki
* `weekly_runner.py` — obsługa `--reminder`, `getUpdates`, snapshot grafiku jogi, wywołanie Gemini i zapis do Gist.
* `.github/workflows/weekly_plan.yml` — harmonogram niedzielny + ręczne `workflow_dispatch`.
* `requirements.txt` — zależności Pythona.

## Sekrety (Settings → Secrets and variables → Actions)
`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `GEMINI_API_KEY`, `GIST_ID`, `GIST_TOKEN` (token klasyczny z zakresem `gist`, ważność 90 dni), opcjonalnie `GEMINI_MODEL` (np. `gemini-3.5-flash-lite`).

## Uruchomienie
* **Lokalnie (aktualizacja na bieżąco po wiadomości na Telegramie):**
  ```bash
  python3 weekly_runner.py
