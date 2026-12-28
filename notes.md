# Telegram Trainer Bot (GitHub Actions + Gemini API)

Krótki bot-trener uruchamiany raz w tygodniu w GitHub Actions (niedziela). Pobiera Twoje komentarze z Telegrama przez `getUpdates`, dopisuje je do pamięci w **GitHub Gist**, generuje realistyczny plan na nadchodzący tydzień przez **Google Gemini API** (z uwzględnieniem priorytetów, grafiku i „hamulca mentalnego” przy wysokim stresie) i wysyła wynik przez `sendMessage`.

## Jak działa pamięć w GitHub Gist

1. Utwórz **Secret gist** z plikiem `trainer_memory.json` i zawartością `{}`.
2. Skopiuj `GIST_ID` (ciąg znaków z adresu Gista).
3. Wygeneruj Personal Access Token (classic) z zakresem **tylko `gist`** i zapisz jako `GIST_TOKEN`.
   - **Ważne:** ustaw ważność tokena na **90 dni** i pamiętaj o jego odnowieniu przed wygaśnięciem (inaczej zapis do Gist przestanie działać).
4. Dodaj sekrety w repozytorium (`Settings -> Secrets and variables -> Actions`):
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
   - `GEMINI_API_KEY`
   - `GIST_ID`
   - `GIST_TOKEN`
   - opcjonalnie: `GEMINI_MODEL` (domyślnie `gemini-2.5-flash`)

## Ręczny test lokalny

1. Wyślij na Telegramie 1–2 krótkie wiadomości do bota (np. opis grafiku i poziomu stresu).
2. Ustaw zmienne środowiskowe (nie commituj pliku `.env`):
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
   - `GEMINI_API_KEY`
   - `GIST_ID`
   - `GIST_TOKEN`
   - opcjonalnie `GIST_FILENAME=trainer_memory.json`
3. Uruchom skrypt:
   - Linux / macOS:
     ```bash
     set -a; source .env; set +a
     python weekly_runner.py
     ```
   - Windows (PowerShell):
     ```powershell
     Get-Content .env | ForEach-Object {
       if ($_ -match '^([^#=]+)=(.*)$') {
         [Environment]::SetEnvironmentVariable($matches[1].Trim(),$matches[2].Trim(), 'Process')
       }
     }
     python weekly_runner.py
     ```
4. Po teście sprawdź wiadomość w Telegramie oraz zawartość `trainer_memory.json` w Gist (ewentualnie wyczyść testowe wpisy z `comments`).

## Ręczny test w GitHub Actions

1. Wejdź w zakładkę **Actions** -> **Weekly Training Plan**.
2. Kliknij **Run workflow** (`workflow_dispatch`).
3. Sprawdź logi kroku `python weekly_runner.py` oraz potwierdzenie wysyłki na Telegramie.

