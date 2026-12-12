# LuNeta — cíl a roadmapa

## Cíl

Spustím kontejner a otevřu prohlížeč. **Průvodce mě provede nastavením sítě**:
uzly, jak jsou propojené a co a jak se má sledovat. YAML psát nemusím. Mapa
pak běží nonstop na NASu (jako TrueNAS aplikace) a hlásí výpadky.

Primárně pro vlastní síť (domov, chalupa, Tailscale), ale udržované tak, aby
šlo později zveřejnit jako open-source a nabídnout v katalogu TrueNAS.

Repo je zatím soukromé.

## Zásadní rozhodnutí

- **Konfigurace zůstává YAML** (`/data/config.yaml`), jen ji zapisuje UI.
  Je čitelná, jde zálohovat i ručně upravit a import a export je zadarmo.
  Databáze (SQLite) přijde až pro historii.
- **Frontend rozdělit na víc souborů** s malým frameworkem (Svelte nebo Vue),
  build přímo v Dockerfile (multi-stage). Jeden ruční `index.html` editor
  s formuláři a přetahováním neunese.
- **Tokeny se nikdy nevracejí do prohlížeče celé** a nepatří do `config.yaml`.

---

## Fáze 0: Základy pro editaci ✅

- [x] Jeden společný popis konfigurace (Pydantic, formát v2) pro backend i UI,
      kontrola při načtení i uložení s přeložitelnými kódy chyb (odkaz na
      neexistující uzel, duplicitní id, smyčka, chybějící adresa, …)
- [x] Strom se skládá sám z `parent` + `link`; starý formát (v1 s `levels`)
      se při načtení automaticky převede
- [x] Zapisovatelný datový adresář `/data` (`config.yaml`, `secrets.yaml`
      s právy 600, atomický zápis se zálohou). Bez konfigurace se ukáže
      úvodní obrazovka místo prázdné mapy.
- [x] Pollery vracejí kódy (`unreachable`, `tailscale_relay`, …), texty
      překládá frontend
- [x] Frontend ve Svelte (Vite, build v Dockerfile), přepínač jazyka
      angličtina / čeština; výchozí jazyk z konfigurace, jinak z prohlížeče
- [x] Testy (pytest) pro model, převod, úložiště, pollery, API a pokrytí
      překladů; GitHub Actions: testy, kontrola překladů, build frontendu a image
- [x] Drobné opravy: `lifespan` místo `@app.on_event`; `verify_tls` u
      jednotlivých kontrol místo globálního `verify=False`; ping na macOS
      (jednotky `-W`)

## Fáze 1: Nastavovací UI (MVP)

- [ ] **První spuštění:** když konfigurace chybí, místo mapy se otevře průvodce
- [ ] **Heslo správce** se nastaví v prvním kroku průvodce, editace a
      nastavení jsou jen po přihlášení, mapa může zůstat jen ke čtení
- [ ] API pro úpravy konfigurace (uzly, skupiny/stromy, propojení, nastavení)
- [ ] **Uzly:** formulář s typem, jménem a IP, výběr způsobu sledování
      (ping / http / tailscale / home_assistant / truenas) s poli podle něj
- [ ] **Tlačítko „Otestovat“** spustí měření hned a ukáže výsledek
- [ ] **Propojení:** typ linky (kabel / WiFi / internet / Tailscale) a rychlost
- [ ] **Stromy:** uzly mezi řádky přetahovat myší, vedle živý náhled mapy
- [ ] **Integrace:** stránka pro adresu a token Home Assistantu a TrueNASu,
      ukládání do `/data`, v UI jen maskovaně
- [ ] Po uložení se změny projeví hned, bez restartu kontejneru

## Fáze 2: Pomoc při zakládání

- [ ] Import z Tailscale: seznam zařízení v tailnetu, zaškrtnout a přidat
- [ ] Prohledání LAN (ping sweep podsítě) s návrhy nalezených zařízení
- [ ] Import a export YAML (stávající `config.example.yaml` jde rovnou načíst)

## Fáze 3: TrueNAS app

- [ ] Image publikovaný na GHCR (verzované tagy)
- [ ] Ověřený YAML pro **Custom App** na vlastním TrueNASu (25.10)
- [ ] Vyřešený přístup k Tailscale: na TrueNASu běží jako samostatná aplikace,
      ověřit, jak se LuNeta dostane k socketu `tailscaled` (síť hostitele,
      připojení socketu)
- [ ] `/api/healthz` hlásí i stáří posledního měření (odhalí zaseknuté měření)
- [ ] Minimální instalační parametry: port, úložiště pro `/data`, přepínač
      „síť hostitele“; vše ostatní se nastaví v průvodci

## Fáze 4: Upozornění

- [ ] Hlídání změny stavu s tolerancí (výpadek až po N neúspěšných měřeních
      po sobě)
- [ ] Kanály: ntfy, Telegram, notifikace Home Assistantu, obecný webhook
- [ ] Nastavení upozornění v UI

## Fáze 5: Historie

- [ ] Ukládání stavu a latence do SQLite v `/data`
- [ ] Sparklines a procento dostupnosti v detailu uzlu
- [ ] Mapa i na mobilu (dnes napevno `min-width: 1560px` a dva sloupce nahoře)
- [ ] Volitelně `/metrics` pro Prometheus, SNMP poller pro porty switche

## Fáze 6: Zveřejnění

- [ ] Nahradit `config.example.yaml` vymyšlenou ukázkovou sítí a vyčistit
      osobní údaje (Tailscale IP, jména) z historie gitu
- [ ] Screenshoty, dokumentace, číslovaná vydání
- [ ] Přepnout repo zpět na veřejné
- [ ] Pull request do community větve katalogu
      [truenas/apps](https://github.com/truenas/apps) (před podáním ověřit
      aktuální požadavky na schválení)
