# Postup: LuNetka do katalogu TrueNAS

Krok za krokem od forku po zalistování v katalogu
[truenas/apps](https://github.com/truenas/apps) (větev `community`). Texty
issue a PR jsou v [APP-REQUEST.md](APP-REQUEST.md), technické podrobnosti
v [README.md](README.md). **Hotovo: LuNetka je v katalogu od 22. 12. 2026**
(<https://apps.truenas.com/catalog/lunetka/>).

Kdo co dělá: **[ty]** jsou kroky na webu GitHubu nebo s tvým účtem,
**[Claude]** jsou příkazy, které může udělat Claude (v tomto repu nebo ve
forku). Nic se na GitHub neposílá bez tvého výslovného pokynu.

## 0. Co už je hotové

- Aplikace v `deploy/truenas-catalog/lunetka/` ve tvaru
  `ix-dev/community/lunetka/`, knihovna 2.3.24.
- Image `ghcr.io/oskar-stierand/lunetka:0.9.9` (amd64 + arm64) je
  připnutý digestem v `ix_values.yaml`.
- Server neběží jako root: přepíná se na 568 a ponechává si jen `NET_RAW`.
- Test na vlastním TrueNASu 25.10.9 ([TEST-NA-TRUENASU.md](TEST-NA-TRUENASU.md)).
- Ikona, tři screenshoty a texty issue a PR.
- Port **30688**. Port 30684 si 21. 12. 2026 vzala aplikace `cleanuparr`.

## 1. Fork [ty] ✅ 21. 12. 2026

Na <https://github.com/truenas/apps> klikni na **Fork**:

- **Owner:** tvůj účet **`oskar-stierand`**;
- **Repository name:** nech `apps`;
- **Description:** nech původní;
- „Copy the `master` branch only“ nech zaškrtnuté.

Pod tím musí stát „Contribute back to **truenas/apps**“. Když tam je
`oskar-stierand/LuNetka`, forkuješ špatné repo.

## 2. Aplikace ve forku [Claude] ✅ větev `add-lunetka`

```bash
git clone https://github.com/oskar-stierand/apps.git ~/src/truenas-apps
cd ~/src/truenas-apps
git switch -c add-lunetka
cp -R /Users/oskarstierand/LuNeta/deploy/truenas-catalog/lunetka ix-dev/community/
```

## 3. Kontroly ve forku [Claude, se svolením] ✅ všechny prošly

Ke kontrolám je potřeba Docker (Colima) a `uv`. Spouštějí skripty
z `truenas/apps`. Auto mode to bez tvého svolení blokuje, protože jde
o stažený kód.

```bash
uv sync --extra test --no-install-project
uv run .github/scripts/port_validation.py
uv run .github/scripts/ci.py --app lunetka --train community --test-file basic-values.yaml
uv run .github/scripts/ci.py --app lunetka --train community --test-file host-network-values.yaml
uv run .github/scripts/check_metadata.py --train community --app lunetka
```

- `port_validation.py` musí projít a 30688 nesmí být v seznamu duplicit.
  Když si ho mezitím někdo vezme, vezmi první port z „Next 5 available
  ports“ a změň ho v `questions.yaml`, `host-network-values.yaml`
  a v textech.
- `ci.py` doplní `lib_version_hash`. Knihovna 2.3.24 má v upstreamu nový
  hash, takže se změní. Přegeneruje také `item.yaml`, `capabilities`
  a varování v README a spustí aplikaci, dokud není zdravá.
- Změněné `app.yaml`, `item.yaml` a `README.md` zkopírovat zpět do
  `deploy/truenas-catalog/lunetka/` a commitnout v repu LuNetky.
- Na Macu s Apple silicon běží renderer přes emulaci, které chybí
  `openat2`. Viz [README.md](README.md#checking-it-locally): 19. 12. to
  obešel lokální obalový image.
- Do `cspell.config.yaml` doplnit `lunetka`, `netka`, `oskar`
  a `stierand`, pokud tam ještě nejsou.

```bash
git add ix-dev/community/lunetka cspell.config.yaml
git commit -m "Add LuNetka to the community train"
git push -u origin add-lunetka
```

## 4. Issue „App Request“ ✅ [#7050](https://github.com/truenas/apps/issues/7050)

Na <https://github.com/truenas/apps/issues/new/choose> vyber **App Request**
a vyplň pole podle [APP-REQUEST.md](APP-REQUEST.md) (část 1). Zapiš si číslo
issue.

## 5. Pull request ✅ [#7051](https://github.com/truenas/apps/pull/7051) sloučený 22. 12. 2026

- Z větve `oskar-stierand/apps:add-lunetka` do `truenas/apps:master`,
  nejdřív jako **Draft**. Tak to doporučuje jejich `CONTRIBUTIONS.md`.
- Nech zaškrtnuté **Allow edits by maintainers** (u osobního forku je
  výchozí), aby recenzenti mohli drobnosti opravit rovnou.
- Název a popis jsou v [APP-REQUEST.md](APP-REQUEST.md) (část 2). Doplň
  číslo issue místo `<ISSUE>`.
- Pokud se měnil `cspell.config.yaml`, odškrtni „Only modified files under
  /ix-dev/“ a v *Special Notes* napiš proč.
- Až CI projde, zaškrtni „All automated CI checks pass“ a klikni na
  **Ready for review**.

## 6. Recenze [ty + Claude] ✅ bez připomínek

Správce stavros-k upravil aplikaci dvěma commity přímo ve větvi: verze 0.9.12
(verze aplikace v katalogu 1.0.0), `changelog_url` na Releases a volba
**Enable Tailscale Socket** místo zaškrtávátka uvnitř *Tailscale Socket
Storage*. Přenesené zpět do `lunetka/`.

- PR do `community` se v prosinci 2026 slučovaly za 0 až 3 dny.
- Recenzenti buď napíšou, co změnit, nebo drobnosti opraví rovnou ve
  větvi `add-lunetka`. Každou změnu ve forku, i jejich, pak přenést zpět
  do `deploy/truenas-catalog/lunetka/`; nejdřív `git pull` ve forku.
- Pravděpodobné otázky a odpovědi (už jsou v *Special Notes*):
  - start jako root: jen kvůli pingu, protože `ping_group_range` je `1 0`;
    server pak běží jako 568;
  - síť hostitele: kvůli hledání zařízení a UPnP;
  - označení LLM.
- Ikonu a screenshoty nahraje recenzent na CDN. Adresy v `app.yaml` už
  odpovídají jejich vzoru.

## 7. Po sloučení [ty + Claude]

- Aplikace se v katalogu objeví po automatickém commitu „Update catalog
  changes“. V TrueNASu: **Apps → Discover Apps → LuNetka**.
- Další verze přebírá Renovate sám, žádné PR kvůli verzi.
- V repu LuNetky ✅: README a web mají instalaci z katalogu na prvním místě,
  Custom App YAML zůstává jako alternativa; roadmapa je odškrtnutá.
- Tvůj NAS může přejít z Custom App `luneta` na katalogovou aplikaci.
  Postup:
  1. Zastavit `luneta`.
  2. Nainstalovat LuNetku z katalogu. Jako úložiště `data` zvolit
     **Host Path** `/mnt/ssd-data/apps/lunetka`, kde jsou dnešní data.
     Soubory už patří 568, takže se nic nepřevádí.
  3. Zaškrtnout **Enable Tailscale Socket** a zadat cestu (`/mnt/ssd-data/apps/tailscale-socket`).
  4. Ověřit mapu na `http://<nas>:30688/`.
  5. Teprve potom smazat `luneta`. Data na Host Path zůstanou.

  Pozor: katalogová aplikace poslouchá na 30688, ne na 8467. Port jde
  změnit ve formuláři, jinak je potřeba upravit odkazy a záložky.
