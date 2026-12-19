# LuNetka: notes for AI assistants

Read `CHANGELOG.md` first. Its "Project overview" section explains what LuNetka
is, the map of the code and the principles. The entries below the overview
explain why things are the way they are. `docs/ROADMAP.md` holds the plan (phases).

## Rules

- **Every commit updates `CHANGELOG.md`.** Add an entry at the top with the date
  and time (`date '+%Y-%m-%d %H:%M'`, Europe/Prague), what changed, **why**
  (the reason, decisions and alternatives), what was verified and any known
  limitations. Put the commit hash in the next entry, or write `(this commit)`.
  Include the changelog in the same commit as the change.
- Commit and push only when the user asks.
- The backend sends codes, never UI text. Every new `reason` or `Issue` code needs
  a translation in `frontend/src/locales/en.json` and `cs.json`
  (`tests/test_i18n.py` and `npm run check:i18n` check this).
- Before committing, run: `.venv/bin/pytest`; and in `frontend/`: `npm test`,
  `npm run check:i18n`, `npm run build`.
- The user speaks Czech; code, commits and the changelog are in English.
