# Contributing to LuNetka

Pull requests are welcome: new checks, integrations, translations, fixes.
For a larger feature, open an issue first, so that we can agree on the
approach before you put the work in.

## Before your first pull request: the CLA

LuNetka asks contributors to agree to a short
[Contributor License Agreement](CLA.md). You keep the copyright to your work;
the agreement lets the maintainer use it in LuNetka under AGPL-3.0-or-later
and, if that is ever needed, under other license terms as well. LuNetka with
your work in it always stays available under AGPL-3.0-or-later.

To agree, post this sentence as a comment in your pull request:

> I have read the LuNetka Contributor License Agreement and I agree to it.

Once is enough: it covers your later pull requests too. The comment is the
record, and [docs/cla-signatures.md](docs/cla-signatures.md) lists who agreed.
A pull request is merged only after its author has agreed.

## What a pull request needs

- **One feature or fix per pull request.** Small ones are reviewed sooner.
- **Tests pass.** In the repository root: `.venv/bin/pytest`. In `frontend/`:
  `npm test`, `npm run check:i18n` and `npm run build`.
- **Texts in all 16 languages.** The backend sends codes, never UI text; every
  new code needs a translation in each file of `frontend/src/locales/`.
  Machine translation is fine, say so in the pull request. The name "LuNetka"
  is never translated or declined.
- **A `CHANGELOG.md` entry** at the top: what changed, why (the decisions and
  the alternatives), what you verified and what the known limitations are.
- **No data from real networks:** no device names, IP or MAC addresses, host
  names or tokens of yours or anyone else's in code, tests, pictures or texts.
  Use the demo network (`backend/demo/`).
- **Few dependencies**, and credentials stay out of `config.yaml`.

`CLAUDE.md` and the "Project overview" at the top of `CHANGELOG.md` explain
the layout of the code and the principles behind it.

## AI tools

Using an AI assistant is fine. You are the author of what you submit: read it,
run it, and be ready to explain it in the review.
