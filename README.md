# פוזיציה · pozitsia.co.il

Hebrew news site that shows each story from several Israeli outlets, left, center and right:
a neutral summary, how each side frames it, what all sources agree on, and the point of dispute.

Runs on a Mac with a local model (Ollama + gemma3:12b). No cloud AI tokens are used.

## How it works
1. **06:30 every day** (`scripts/run_daily.sh`, scheduled by launchd): fetch RSS from the outlets in
   `config/sources.json`, group articles by event, pick 3-5 stories covered by 3+ outlets,
   and let the local model write the summaries. Drafts go to `data/drafts/`.
2. **Approval** at http://localhost:8765: edit any text, uncheck what should not go out,
   click "פרסום". Approved items move to `data/stories/`, the site is rebuilt into `docs/`,
   and the change is pushed to GitHub. GitHub Pages serves `docs/`.
3. **Sundays** also draft a weekly "תמונת מצב" comparing research institutes.

The bias bar is counted from each outlet's leaning in `config/sources.json`, not guessed by the model.
Pages from the original July 2026 site are kept unchanged in `legacy/`.

## Commands
```bash
python3 -m pozitsia.fetch --check   # which feeds work
python3 -m pozitsia.daily           # run the morning job now
python3 -m pozitsia.analysis        # weekly analysis draft
python3 -m pozitsia.review          # approval screen on localhost:8765
python3 -m pozitsia.build           # rebuild docs/ from data/
python3 -m pozitsia.report 2026-12  # monthly "who covered what" report -> reports/2026-12.html
bash scripts/setup_mac.sh           # one-time: schedule 06:30 + keep approval screen running
```
Standard-library Python only (3.9+). Settings: `config/settings.json`.
