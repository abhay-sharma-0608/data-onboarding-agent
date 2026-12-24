# Data Onboarding Agent

Upload a messy sales spreadsheet and match its columns to a clean order table.

1. **Rules** match the clear columns by name and check that the values fit. This is free and uses no AI.
2. **Gemini or Ollama** can suggest matches for the unclear columns only.
3. **You approve** every AI suggestion, then download the mapping.
4. **Check the data** for bad phone numbers, duplicates and missing values. This uses no AI and changes nothing.
5. **Import** the rows into a database: a local SQLite file, or Turso online. Rows with errors or duplicates are left out unless you tick them,
   and rows missing a required value can't be imported.
6. **Undo** any import with one click. Only the rows from that import are removed.

Dates are stored as written, because 05/04/2025 can mean April or May. Quantities and prices are turned into numbers
only when that is certain.

**Online:** there is no sign-in, so each browser gets its own private import list, kept in a free Turso database. Imports older
than a day are erased the next time anyone opens their list or imports a file. One import can have up to 5,000 rows, and each
visitor gets 10 imports a day. Uploaded files themselves are never stored. The online copy matches columns with rules only; run
the app on your own computer to use Gemini or Ollama. Without a database (`TURSO_DATABASE_URL`), the online copy stores nothing.

## Run it

You need [uv](https://docs.astral.sh/uv/) and Node.js 20.9 or newer. Use two terminals.

```
cd backend
uv run uvicorn app.main:app --port 8000
```

```
cd frontend
npm install
npm run dev
```

Open http://localhost:3000 and choose **Try sample data**.

## Turn on AI (optional)

Copy `backend/.env.example` to `backend/.env`, then restart the backend after any change.

**Gemini (hosted):** create a key in [Google AI Studio](https://aistudio.google.com/apikey) and set `GEMINI_API_KEY`.
Leave billing off to stay on the free tier. Google may use free-tier data to improve its products. The app masks
digits and email addresses, but **names and addresses are still sent**, so use only sample or public data.

**Ollama (on your computer):** install [Ollama](https://ollama.com), then run `ollama pull qwen2.5:3b`.

If the AI fails or hits its limit, the app says so and shows the rule-based matches.

## Check it

```
cd backend
uv run pytest
uv run python -m benchmark.run --provider rules
```

`benchmark/cases.json` holds 5 small hand-written files (42 columns). It is a smoke test, not a published result:
the same author wrote the rules and the cases. Use real public files before quoting an accuracy figure.

## Where things are

- `backend/app/schema.py`: the target fields and their known column names
- `backend/app/rules.py`: free matching and value checks
- `backend/app/providers.py`: Gemini, Ollama and masking
- `backend/app/mapper.py`: how rules and AI are combined
- `backend/app/checks.py`: bad phones, duplicates and missing values
- `backend/app/storage.py`: the database, import and undo. Locally, data is kept in `backend/orders.sqlite`
- `backend/app/turso.py`, `visitors.py`: the online database, and keeping each visitor's imports private
- `frontend/app/page.tsx`: the steps, with one file for each screen beside it

## Real-file accuracy test (in progress)

`data/` holds short extracts (about 30 rows) of public files. `data/SOURCES.csv` credits each publisher and gives the
licence, source page and changes made. The test uses 37 files, but files 31 to 37 are left out of this repository because
their original licence isn't confirmed. The answer sheet is left out too, because it quotes them.

Claude, an AI, drafted the answers before the app was run on these files. No person has checked
them yet, so any score against them is provisional.

Provisional result for rules alone (2026-12-24, 37 files, 19 "unsure" columns left out): 80 of 140 real fields matched (57%),
348 of 428 columns correct overall (81%). Answering "none" every time would get 67%. Rules + Gemini is not scored yet: the
free tier allowed 20 requests a day, and the test needs about one per file, so it takes about two days.

Once every answer is filled in, score rules alone against rules + Gemini:

```
cd backend
uv run python -m benchmark.score path/to/answers.xlsx
```

The script refuses to run on an unfinished sheet, so the app's guesses can't influence the answers. If the free limit
runs out it gives no score; run it again later and it carries on. Every column and mistake is saved to `results.csv`.
