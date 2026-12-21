# Moving the repository to the `LuNetka` organization (not planned)

**Decision of 2026-12-21: the repository stays at
`github.com/oskar-stierand/LuNetka`** and the image at
`ghcr.io/oskar-stierand/lunetka`. The organization
[`LuNetka`](https://github.com/LuNetka) stays empty, only reserved. Why: the
stars would move with the repository, but the image would not (the old
package keeps its download count under the personal account, a new one
starts at zero) and every existing install would have to switch to a new
image name, while the TrueNAS catalog does not need an organization.

This page keeps what was worked out, in case a move makes sense later (more
maintainers, the project no longer tied to one person). Wait for the answer
to the GitHub Support request about the old commits first, if it is still
open then.

## What GitHub redirects and what it does not

| | After the transfer |
|---|---|
| Web pages, `git clone/fetch/push`, raw files, release downloads (`github.com/oskar-stierand/LuNetka/releases/...`) | redirected to the new place, **as long as no new repository named `oskar-stierand/LuNetka` is ever created** |
| Issues, PRs, wiki, stars, watchers, forks, Actions secrets, webhooks | move with the repository (GitHub Pages would not be redirected; not used here) |
| The Docker image `ghcr.io/oskar-stierand/lunetka` | **not redirected.** The release workflow publishes to `ghcr.io/<owner>/lunetka`, so new versions go to `ghcr.io/lunetka/lunetka`. Old installs keep pulling the old name: hence the copy below. The old package stays with the personal account (with its download count; the new package starts at zero), and GitHub removes its link to the repository, so the repository's Actions lose access to it |
| `macos-dev` tag and release, update URLs baked into installed Mac apps | follow the release-download redirect (check after the move) |

## Keeping the old image name alive

The release workflow publishes to `ghcr.io/<owner>/lunetka`. After a move,
add a step to `.github/workflows/release.yml` (after the build) that copies
every published tag to the old name, for as long as old installs need it:

```yaml
      - name: Copy to the old image name
        env:
          TAGS: ${{ steps.meta.outputs.tags }}
          IMAGE: ${{ steps.name.outputs.image }}
          SRC_CREDS: ${{ github.actor }}:${{ secrets.GITHUB_TOKEN }}
          DEST_CREDS: oskar-stierand:${{ secrets.GHCR_LEGACY_TOKEN }}
        run: |
          for ref in $TAGS; do
            skopeo copy --all --preserve-digests --retry-times 3 \
              --src-creds "$SRC_CREDS" --dest-creds "$DEST_CREDS" \
              "docker://$ref" "docker://ghcr.io/oskar-stierand/lunetka:${ref#"$IMAGE:"}"
          done
```

`skopeo` takes its own credentials for each side (a second `docker login` to
ghcr.io would replace the first); `--all --preserve-digests` keeps both
platforms and the same digests. `GHCR_LEGACY_TOKEN` is a classic token of
`oskar-stierand` with `write:packages`, because after the move the
repository's `GITHUB_TOKEN` loses access to the old package.

## Checklist

**Before**

1. GitHub Support has answered the old-commits request.
2. Create a classic personal access token of `oskar-stierand` with only
   `write:packages` (and `read:packages`), expiry ~6 months. Keep it for step 7.
3. Decide how long to publish under the old name (suggestion: until 3 months
   after the move or the release after the catalog app is merged, whichever is
   later).

**Transfer**

4. Repository → *Settings* → *Danger Zone* → *Transfer* → `LuNetka`, keep the
   name `LuNetka`.
5. Never create a new repository `oskar-stierand/LuNetka` afterwards: it would
   break every redirect (git remotes, links, Mac app updates).

**Right after**

6. Locally: `git remote set-url origin https://github.com/LuNetka/LuNetka.git`
   (every clone and worktree).
7. *Settings → Secrets and variables → Actions*: add `GHCR_LEGACY_TOKEN` (the
   token from step 2) and the copy step above. Check that `LUNETKA_UPDATE_KEY`
   came along, if it was set.
8. *Actions → Release image → Run workflow* on `main`: builds `:edge`, pushes
   it to `ghcr.io/lunetka/lunetka` and copies it to the old name.
9. The new package `ghcr.io/lunetka/lunetka`: *Package settings* → visibility
   **Public** (new packages start private), connect it to the repository
   `LuNetka/LuNetka`, *Manage Actions access* → the repository with *Write*.
   Check an anonymous pull: `docker pull ghcr.io/lunetka/lunetka:edge`.
10. Check that the old name still updates:
    `docker buildx imagetools inspect ghcr.io/oskar-stierand/lunetka:edge`
    shows the same digest as the new one.
11. Check the Mac update redirect:
    `curl -sIL https://github.com/oskar-stierand/LuNetka/releases/latest/download/update.json | grep -i '^location'`.
12. Release a version (tag `vX.Y.Z`) so `:latest` and a numbered tag exist
    under both names.

**Change the hard-coded owner** (one commit, with a CHANGELOG entry). List of
2026-12-21; refresh it with

```bash
git grep -n -i 'oskar-stierand' -- ':!CHANGELOG.md' ':!website/'
```

| File | What |
|---|---|
| `README.md` | image name (Quick start, Demo), two `raw.githubusercontent.com` URLs |
| `docker-compose.yml` | `image:` |
| `deploy/truenas-custom-app.yaml` | `image:` (users copy this YAML: they keep the old name, which keeps working thanks to the copy) |
| `deploy/truenas-catalog/lunetka/ix_values.yaml` | `images.image.repository`; pin `tag: "<version>@sha256:<digest>"` |
| `deploy/truenas-catalog/lunetka/app.yaml` | `changelog_url`, `home`, `sources` |
| `deploy/truenas-catalog/lunetka/README.md` | the link in the first line |
| `deploy/truenas-catalog/truenas-test-app.yaml` | `image:` |
| `deploy/truenas-catalog/README.md` | the "today / after the move" sentence |
| `macos/build.sh` | `UPDATE_REPO` default (new builds ask the new place directly) |
| `tools/website/page.html` | 10 GitHub links (header, hero, install, footer) |
| `tools/website/strings/*.json` (12) | `demo_try` (image name) and `footer_license` (LICENSE link) |
| `website/**/index.html` | generated: run `tools/website/build.py` and `check.py`, then upload over FTP |
| `docs/ROADMAP.md` | the image name in phase 4 (history: may stay) |

`CHANGELOG.md` keeps the old names: it is history.

**Afterwards**

13. GitHub: the organization's profile (description, `lunetka.com`, logo),
    the repository's *About* link, the social preview.
14. When the transition period of step 3 ends: delete the
    `GHCR_LEGACY_TOKEN` secret and the token, remove the copy step from
    `release.yml`, and say in the README that the old image
    name is no longer updated.
