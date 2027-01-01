# LuNetka — cíl a roadmapa

> Nápady z prohlídky kódu (22. 12. 2026), seřazené podle hodnoty: [`docs/NAPADY.md`](NAPADY.md).

## Cíl

Spustím kontejner a otevřu prohlížeč. **Průvodce mě provede nastavením sítě**:
uzly, jak jsou propojené a co a jak se má sledovat. YAML psát nemusím. Mapa
pak běží nonstop na NASu (jako TrueNAS aplikace) a hlásí výpadky.

Primárně pro vlastní síť (domov, chalupa, Tailscale), zveřejněná jako
open-source, s cílem nabídnout ji v katalogu TrueNAS.

Repo je veřejné, licence AGPL-3.0-or-later.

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

## Fáze 1: Nastavovací UI (MVP) ✅

- [x] **První spuštění:** když konfigurace chybí, otevře se průvodce
      (jazyk a název → heslo → lokality → pro každou lokalitu internet,
      router, switch / AP a důležitá zařízení → Tailscale → integrace →
      souhrn → uložit)
- [x] **Heslo správce** v prvním kroku průvodce (scrypt, `data/auth.yaml`),
      přihlášení přes HttpOnly cookie, ochrana proti CSRF (`X-LuNetka`
      hlavička + SameSite), omezení pokusů o přihlášení, změna hesla
      odhlásí ostatní prohlížeče. Mapa zůstává jen ke čtení pro všechny.
- [x] API pro úpravy konfigurace (`/api/admin/*`)
- [x] **Nastavení:** zařízení (formulář s typem, připojením, adresou, kontrolou
      podle typu a podrobnostmi), lokality, spoje navíc, obecné, integrace, heslo
- [x] **Tlačítko „Otestovat“** u zařízení i integrací
- [x] **Integrace:** Home Assistant a TrueNAS, tokeny jen na serveru,
      v UI maskované
- [x] Po uložení se změny projeví hned (okamžitá kontrola nové topologie)
- Přetahování uzlů mezi řádky už není potřeba: řádky stromu se skládají
  samy z „Připojeno k“. Místo živého náhledu mapy ukazuje průvodce souhrn
  jako strom.

## Fáze 2: Pomoc při zakládání ✅

- [x] **Import z Tailscale:** seznam zařízení v tailnetu se stavem, OS a odhadem
      typu; zaškrtnout a přidat (v průvodci i v Nastavení). Zařízení, která už
      na mapě jsou, jsou označená.
- [x] **Hledání v LAN** (převzato a přepsáno z `local-network-scanner`):
      ping sweep podsítě + ARP cache + UPnP/SSDP (jméno, výrobce, model) +
      reverzní DNS + pár portů pro odhad typu. Bez roota, bez dalších
      závislostí, nic neodchází mimo síť (žádné hledání výrobce podle MAC na
      internetu). Návrh podsítě podle routeru. V Docker bridge síti UI upozorní,
      že je potřeba `network_mode: host`.
- [x] **Import a export YAML** v Nastavení → Obecné: stažení konfigurace,
      nahrání souboru (i staršího formátu) s kontrolou a souhrnem před nahrazením
- Později: mDNS jména (`.local`); offline tabulka výrobců je ve fázi 10

## Fáze 3: TrueNAS app ✅

- [x] Image publikovaný na GHCR (`ghcr.io/oskar-stierand/lunetka`, amd64 +
      arm64): tag `vX.Y.Z` → `X.Y.Z`, `X.Y`, `latest`; main → `edge`
      (`.github/workflows/release.yml`, nejdřív testy). Repo i balíček
      jsou veřejné
- [x] Ověřený YAML pro **Custom App** na vlastním TrueNASu (25.10.8):
      `deploy/truenas-custom-app.yaml`, návod „Install on TrueNAS“ v README
- [x] Přístup k Tailscale: aplikace Tailscale sdílí socket přes „Tailscale
      Socket Storage“ → Host Path, LuNetka ho má na `/var/run/tailscale` a čte
      stav přes LocalAPI (bez CLI v image). Bez sdíleného socketu jsou
      zařízení přes Tailscale „unknown“, zbytek funguje
- [x] `/api/healthz` hlásí i stáří posledního měření a při zaseknutém měření
      (4 × interval, min. 120 s) vrací 503, takže kontejner je „unhealthy“
- [x] Minimální instalační parametry: port (`LUNETKA_PORT`, výchozí 8467),
      dataset pro `/data`, síť hostitele (výchozí, alternativa s mapováním
      portu v komentáři YAML); vše ostatní se nastaví v průvodci
- [x] Port nastavitelný přes `LUNETKA_PORT` (a `LUNETKA_HOST`), výchozí 8467
      místo přeplněného 8080
- [x] Funguje za reverzní proxy v podsložce (`https://proxy/lunetka/`) bez
      dalšího nastavení; návod pro Caddy, Nginx (Proxy Manager), Traefik a
      Tailscale Serve v README. TrueNAS aplikace podsložky samy neobsluhují,
      podsložka tam znamená proxy aplikaci nebo Tailscale Serve před aplikací LuNetka
- [x] Sekce „Aktualizace“ v README: na TrueNASu se nová verze stáhne
      restartem aplikace, jen když má YAML `pull_policy: always` (Docker
      jinak použije image z mezipaměti); jak ověřit verzi přes `/api/healthz`
- [x] Návod v README: Tailscale subnet router pro vzdálené lokality (např.
      add-on Tailscale v HA na chalupě nabídne 192.168.50.0/24, na TrueNASu
      `--accept-routes`), aby LuNetka viděla zařízení tam přímo (ping, sken
      sítě i portů) a ne jen přes entity HA

## Home Assistant aplikace (dříve add-on)

- [x] Aplikace připravená v `homeassistant/` (obsah větve `home-assistant`
      v repu LuNetky, 21. 12. 2026): stejný multi-arch
      image z GHCR, síť hostitele, `NET_RAW`, Ingress (panel v postranní
      liště) na portu 8467, `homeassistant_api`, volba „Přístup ze sítě“,
      dokumentace, ikona, logo, překlady voleb en + cs
- [x] Přihlášení v panelu přes účet Home Assistantu (Ingress, jen ze
      Supervisoru `172.30.32.2` s `X-Remote-User-Id`); první heslo pro
      síťovou adresu jen z panelu; Home Assistant API přes Supervisor bez
      tokenu; nápověda k obnově hesla ve 12 jazycích
- [x] Ověřeno lokálně (kontejner + falešný Supervisor): Ingress v iframe
      s prefixem, ping, entita přes token Supervisoru, volba přístupu;
      schéma a pravidla linteru
- [x] Vydání s touto změnou: 0.9.9 (21. 12. 2026), image `:0.9.9`
      na GHCR, takže aplikace jde nainstalovat
- [x] Větev `home-assistant` v repu LuNetky (21. 12. 2026), kterou si
      Home Assistant přidá jako `https://github.com/oskar-stierand/LuNetka#home-assistant`,
      s linterem v CI; generuje ji `tools/ha_branch_sync.sh` ze složky
      `homeassistant/`. Samostatné repo nebylo potřeba (Supervisor umí
      `URL#větev`). Do výchozího obchodu s aplikacemi se aplikace třetích
      stran dostat nemůže (5 pevných zdrojů), proto tlačítko My Home Assistant
      v README: přidá repo a otevře LuNetku v obchodě jedním klikem
- [x] Instalace na webu lunetka.com (12 jazyků, 21. 12. 2026), označená
      „experimentální“: tlačítko přes My Home Assistant, pole na vlastní
      adresu Home Assistantu (otevře `/_my_redirect/…` přímo v něm, adresa
      zůstane jen v prohlížeči) a ruční adresa repozitáře; Container/Core
      odkazuje na Docker. Na web nahrává uživatel
- [ ] Volitelně: zápis do neoficiálního katalogu
      [Gluxur/ha-community-apps](https://github.com/Gluxur/ha-community-apps)
      a příspěvek na fóru Home Assistantu („Share your Projects“)
- [x] První test na skutečném Home Assistant OS (Chmelnice, 21. 12. 2026):
      instalace tlačítkem My Home Assistant (repo přidané, id
      `83230b16_lunetka` sedí), image 0.9.9, hodnocení zabezpečení 5,
      panel v postranní liště s přihlášením účtem Home Assistantu, průvodce,
      nahrání zálohy sítě, ping; podle uživatele vše funguje
- [x] Hlídací adresa a vlastní profil AppArmor (29. 12. 2026), podle návodů
      pro vývojáře aplikací (`contributors.home-assistant.io/apps/`):
      hlídání přes `HEALTHCHECK` image na `/api/healthz` (řádek `watchdog`
      v konfiguraci linter aplikací odmítá jako zastaralý, proto zase pryč) a
      `apparmor.txt` (čtení image, spouštění programů z něj, zápis jen do
      `/data` a `/tmp`; hodnocení zabezpečení 5 → 6). Profil vyzkoušen
      na Ubuntu s AppArmorem (Colima) s imagem 0.9.18: start, heslo, sken,
      sken portů, kontroly, historie, vypnutí, žádná zablokovaná akce
- [x] Profil AppArmor na skutečném Home Assistant OS (Chmelnice, 0.9.19,
      29. 12. 2026): start, sken sítě, sken portů a kontroly běží. Nalezená
      chyba: Home Assistant spouští kontejner s init procesem (tini), který
      bez oprávnění `kill` nepředá signál k zastavení, takže aplikace při
      každém zastavení končila kódem 1. Opraveno (`capability kill`),
      ověřeno v Colimě s `--init`; iperf3 pod profilem nevyzkoušen
- [x] Zkoušky v Home Assistantu (29. 12. 2026, uživatel): upozornění přes
      notifikační službu, entity přes Supervisor, vypnutý „Přístup ze sítě“
      (přímá adresa vrací 403, panel funguje), aktualizace 0.9.18 → 0.9.19
- [x] Obnova ze zálohy a druhá architektura vyzkoušeny uživatelem
      (29. 12. 2026); štítek „experimentální“ odebrán z aplikace
      (`stage`), z jejího README i z webu (12 jazyků)
- [ ] Tailscale v Home Assistantu: aplikace Tailscale nesdílí socket, takže
      stav tailnetu nejde přečíst. Hotovo: kontrola typu Tailscale pak
      zkouší ping na adresu `100.x` zařízení (online / offline; funguje,
      když je `userspace_networking` vypnutý, což je výchozí stav). Stejně
      se zjišťuje i čára Tailscale u zařízení v místě (pole „Tailscale“
      nebo adresa `100.x`); jedna adresa se v jednom kole ptá jen jednou. Zbývá:
      údaj „přímo / relay“, seznam zařízení v průvodci a zařízení zadaná
      jen jménem. Na domácí zařízení z chalupy: TrueNAS nabídne
      `192.168.0.0/24` (Advertise Routes), schválit v administraci
      Tailscale, v aplikaci Tailscale v HA zapnout `accept_routes` (výchozí
      vypnuto); zatím nenastaveno. Později možná zdroj „Tailscale API“
      (OAuth klient jen pro čtení) pro stav zařízení v tailnetu bez socketu
- [x] Záhlaví mapy pro každou šířku (21. 12. 2026): měří, co se vejde (žádné pevné
      hranice): tlačítka s textem → jen ikony → hlavní ikony (AI, zvonek)
      a menu ☰ se zbytkem a jazykem; název sítě na druhém řádku, až když se
      vedle nevejde. Legenda se sbalí do jednoho řádku a klikem rozbalí
      (na telefonu začíná sbalená, volba se pamatuje)

## Fáze 4: Upozornění ✅

- [x] Hlídání změny stavu s tolerancí (výpadek až po N neúspěšných měřeních
      po sobě)
- [x] Kanály: ntfy, Telegram, notifikace Home Assistantu, obecný webhook
- [x] Nastavení upozornění v UI
- [x] **Kontrola UniFi bez hesla** (`unifi`): stejný dotaz UniFi discovery
      (UDP 10001) jako při hledání zařízení; online + latence, v detailu model,
      firmware, doba běhu a poslední restart. Když doba běhu klesne, zařízení
      se restartovalo: upozornění „restart“ (dá se vypnout) a záznam v historii.
      Výpadek dost dlouhý na hlášení „nefunguje“ je obnova, ne restart
      (ověřeno na nanoHD na chalupě přes Tailscale)
- [ ] Později: UniFi discovery v2 (`02 08 00 00`) pro zařízení, která
      neodpovídají na v1
- [ ] Později: UniFi Controller / Network API (klienti, provoz, stav portů;
      potřebuje přihlášení do controlleru)

## Fáze 5: Historie ✅

- [x] Ukládání stavu a latence do SQLite v `/data`
- [x] Sparklines a procento dostupnosti v detailu uzlu
- [x] Mapa i na mobilu (dnes napevno `min-width: 1560px` a dva sloupce nahoře)
- [x] Volitelně `/metrics` pro Prometheus (vypnuté, dokud se nezapne v Nastavení
      → Obecné, volitelný bearer token); SNMP poller pro porty switche je
      hotový ve fázi 8

## Fáze 6: AI asistent ✅

Volitelný asistent nad daty, která LuNetka už má (konfigurace, živé stavy,
Tailscale, výsledky hledání, entity HA). Vypnutý, dokud ho uživatel sám
nezapne a nezadá klíč k API.

- [x] Asistent jen pro čtení: panel s chatem vlevo (zrcadlo detailu zařízení
      vpravo, na počítači mohou být otevřené oba), tlačítko „Zeptej se AI“
      v detailu zařízení. Nástroje: `get_config`, `get_status`,
      `get_tailscale_peers`, `ping(node)`. Odpovídá v jazyce UI, text
      přichází postupně. Na telefonu celá obrazovka a vždy jen jeden panel
      (z detailu se dá vrátit „← zařízení“). Jen pro přihlášeného správce.
- [x] Návrhy změn konfigurace: AI nic neukládá, změnu připraví jako neuložené
      změny v Nastavení a uživatel ji potvrdí. Také návrh typů a zapojení
      z výsledků hledání a srozumitelné vysvětlení chyb konfigurace. Hotovo:
      nástroj `propose_changes` se strukturovanými operacemi
      (`backend/proposals.py`, ověřené schématem, rozdíl spočítaný z konfigurací),
      karta v chatu s „Otevřít v Nastavení“ / „Zahodit“, `get_search_results`,
      chyby konfigurace jako kódy v `get_config`. Upozornění a integrace AI měnit
      nemůže.
- [x] Rozbor sítě na vyžádání: jediná místa selhání, zařízení na Wi-Fi, která
      patří na kabel, Tailscale přes relay (NAT, blokovaný UDP), nehlídaná
      zařízení. Hotovo: pevná pravidla v `backend/review.py` (navíc časté
      výpadky z historie, pomalé spojení proti popisku, přeplněné porty,
      nedosažitelná lokalita), tlačítko „Rozbor“ na mapě pro správce, odkazy
      na zařízení, „Vysvětlit pomocí AI“ (nástroj `get_review`). AI problémy
      nehledá, jen vysvětluje.
- [x] Sledování v čase (až po fázích 4 a 5): týdenní shrnutí a vysvětlení
      opakovaných výpadků. Problémy hledají pravidla, AI je jen vysvětluje.
      Hotovo: pravidla v `backend/outages.py` (≥3 vlastní výpadky za 7 dní,
      výpadky ve stejnou denní dobu, zařízení za společným rodičem, který
      běžel, opakované restarty). Výsledky jsou v detailu zařízení, v Rozboru,
      v logu změn („opakuje se N×“) a v nástroji `get_outages`. Týdenní
      shrnutí (`backend/weekly.py`, stránka `#/summary`) se dělá v pondělí
      v 7:00 a na vyžádání, uchovává se posledních 12. Fakta počítá LuNetka;
      text napíše Claude Haiku 5.5 (jedno volání týdně), bez klíče zůstanou
      jen fakta. Volitelně se posílá kanály upozornění (výchozí vypnuto).
      Rychlosti spojů ve shrnutí nejsou, jejich historie se neukládá.

Rozhodnutí:

- Backend (`backend/assistant.py`) s Anthropic Python SDK. Smyčku volání
  nástrojů řídí LuNetka sama, aby šlo u každé změny čekat na potvrzení.
- Model si uživatel vybere v Integracích: **výchozí je vždy Claude Haiku 5.5**
  (nejlevnější), na výběr i Sonnet 5.5 a Opus 5.5. Haiku 5.5 i pro pravidelná
  shrnutí. Konfiguraci posílat jako cachovaný prefix.
- Klíč k API v Integracích, jen na serveru, stejně jako token HA. Platí ten,
  čí klíč je zadaný (vlastní účet v Claude Console, předplacený kredit).
  Předplatné claude.ai se nepočítá. Po zveřejnění si každý zadá svůj klíč,
  autor aplikace LuNetka nic neplatí.
- Soukromí: v UI jasně říct, co se odesílá (topologie, IP, jména zařízení).
- Prompt injection: jména z hledání (SSDP, hostname) si nastaví kdokoli
  v síti. Předávat je modelu jako data, žádné libovolné příkazy, jen pevné
  nástroje, každou změnu potvrzuje člověk.
- Odpovědi AI jsou volný text, tedy vědomá výjimka z pravidla „backend posílá
  kódy“.

## Fáze 7: Aplikace pro macOS

Instalace bez GitHubu, terminálu a Dockeru: stáhnu `.dmg`, přetáhnu aplikaci LuNetka
do Aplikací a spustím ji. Docker image a TrueNAS aplikace zůstávají.
Plán a výsledky ověření: [macos-app.md](macos-app.md).

Rozhodnuto 20. 12. 2026: nativní aplikace ve Swiftu (AppKit, bez Xcode), mapa
ve vlastním okně (do prohlížeče jdou jen odkazy), přibalený Python 3.12,
jen Apple silicon, macOS 13 a novější, nezávislá na tom, co je na Macu
nainstalované. Po zavření okna běží dál v menu baru jako Tailscale.

- [x] První nepodepsaná verze (20. 12. 2026): `macos/`, `macos/build.sh` →
      `LuNetka.app` (119 MB) a `.dmg` (33 MB). Build sám kontroluje, že nic
      nepotřebuje novější macOS ani Homebrew.
- [x] Okno s mapou (WKWebView): stahování a nahrávání zálohy, dialogy,
      externí odkazy do prohlížeče, nativní „Spouští se…“ a chybová obrazovka
- [x] Ikona v menu baru: stav sítě na první pohled (červená tečka, když
      něco nejede), „Otevřít mapu“, „Povolit z místní sítě“, „Spouštět po
      přihlášení“, import dat, data ve Finderu, protokol, ukončení
- [x] Backend uvnitř aplikace: přibalený Python s aplikací LuNetka, port 8467
      (obsazený → další volný), hlídání pádu, žádné osiřelé procesy
- [x] Data v `~/Library/Application Support/LuNetka`, import stávající
      složky `data/` (stará data do zálohy)
- [x] Ping bez roota, Tailscale přes Tailscale.app (oprava: CLI potřebuje
      `SHLVL`), přibalený iperf3
- [x] Volba, jestli mapa poslouchá jen na tomto Macu, nebo i v místní síti
- [x] Texty aplikace v angličtině a češtině
- [x] Ověřeno s uživatelem (20. 12. 2026 ráno): přístup k místní síti
      povolený, průvodce a mapa v okně, menu v menu baru s červenou tečkou
      a česky, spouštění po přihlášení zapnuté
- [x] Oprava nalezená při tom: LuNetka nepoznala, že je Tailscale na Macu
      vypnutý (ukazovala ho jako běžící); teď „Tailscale není připojený tam,
      kde běží LuNetka“
- [x] Import dat přes menu, stažení a nahrání zálohy v okně, externí odkazy
      do prohlížeče a zavření okna (ikona z Docku zmizí, LuNetka zůstane
      v menu baru) ověřené s uživatelem (20. 12. 2026)
- [x] Instalace z `.dmg` do Aplikací a spouštění po přihlášení ověřené
      s uživatelem (20. 12. 2026)
- [ ] Ověřit s uživatelem: potvrzovací dialogy v okně, start po přihlášení
      neotevře okno
- [ ] Ověřit na starším macOS (13–26)
- [ ] Nápověda v menu, když je přístup k místní síti zakázaný
- [ ] Texty aplikace v dalších 10 jazycích webu
- [ ] **Automatické aktualizace** (schválené a postavené 20. 12. 2026,
      macos-app.md, „Updates“):
      - [x] Rychlá aktualizace LuNetky samotné (backend + web, asi 0,9 MB):
            podepsaný balíček (Ed25519) z GitHub Releases, instalace vedle dat,
            restart jen backendu, při chybě návrat na předchozí verzi. Aplikace
            se nemění, takže zůstane povolení místní sítě i spouštění po
            přihlášení. Ověřeno na testovací kopii s lokálním serverem.
      - [x] Otisk běhového prostředí (Python + zamčené knihovny
            `macos/requirements.lock`): balíček, který potřebuje novější
            aplikaci, se nespustí a menu nabídne nové `.dmg`
      - [x] Kanály: stabilní (tagy `v*`) a vývojový (každý push do `main`),
            volba v menu, kontrola po startu, po probuzení a pravidelně
      - [x] GitHub Actions na macOS (`macos.yml`): build, balíček, podpis,
            vydání; soukromý klíč jen v tajemstvích GitHubu a ve správci hesel
      - [x] Workflow `macos.yml` na GitHubu sestaví aplikaci (první běh
            20. 12. 2026 prošel; bez klíče nic nevydává)
      - [ ] **Pokračovat tady:** uživatel v `/Users/oskarstierand/LuNeta`
            spustí `swift macos/updatesign.swift keygen --github`; soukromý
            klíč do správce hesel. Pak:
            1. commit a push `macos/update-public-key`;
            2. první vydání `macos-dev`;
            3. jednorázová instalace té verze z `.dmg`;
            4. první skutečná aktualizace dalším pushem.
      - [ ] Ověřit s uživatelem: řádky menu a dialogy, stažení nové aplikace
            (`.dmg`), povolení místní sítě a spouštění po přihlášení po
            aktualizaci
      - [ ] Později: výměna celé aplikace sama sebou (stálý vlastní podpisový
            certifikát), nebo Sparkle s Developer ID
- [ ] Distribuce: podepsané a notarizované `.dmg` (vyžaduje Apple Developer
      Program, 99 USD ročně), případně Homebrew cask.

## Fáze 8: Rychlost spojů ✅

Rychlost u propojek nemusím psát ručně. LuNetka ji zjistí sama a ukáže dvě
věci: **kapacitu spoje** (domluvenou rychlost, jako ji ukazují Windows
u síťovky) a **naměřenou propustnost**. Popisek pak může vypadat jako
„1 Gbit · naměřeno 940 Mbit“. Ručně zadaná hodnota má vždy přednost,
automatika jen doplní, co chybí.

- [x] **Spoj serveru LuNetka:** domluvená rychlost síťovky počítače, na kterém LuNetka
      běží (macOS: `ifconfig` / `system_profiler` pro Wi-Fi vč. signálu;
      Linux: `/sys/class/net`, `iw`). V Dockeru se virtuální rozhraní
      nepoužije (jeho rychlost není skutečná).
- [x] **Internetová přípojka přes UPnP IGD:** rychlost WAN a čítače bajtů
      routeru → aktuální provoz. Ověřeno na Archer AX10: odpovídá a čítače
      fungují, ale rychlost WAN hlásí výchozích 8/4 Mbit (MiniUPnPd), takže se
      jako kapacita nepoužije. Od 29. 12. 2026 se čte každý router z konfigurace,
      který odpoví (i ve vzdálené lokalitě přes směrovanou síť), a provoz je vidět
      na kartě routeru a u názvu lokality. Zbývá ověřit na skutečné vzdálené lokalitě.
- [x] **„Změřit spojení“ v prohlížeči:** pár sekund stahování a odesílání mezi
      prohlížečem a serverem LuNetka, výsledek se uloží k zařízení podle adresy
      prohlížeče (měří celou cestu, tedy nejpomalejší spoj)
- [x] **Odhad z pingu** (orientační, pro porovnání): z doby odezvy pingu
      různé velikosti, jen u zařízení hlídaných pingem, jednou za 30 minut.
      Nikdy nepřebije domluvenou ani naměřenou rychlost. Nad ~400 Mbit a přes
      Wi-Fi obvykle nic neukáže.
- [x] TrueNAS: rychlost síťovky NASu přes API (jen když jsou zadané přístupové
      údaje; bridge / VLAN / LAGG se dohledají přes členy). Na skutečném
      TrueNASu zatím neověřeno, klíč v aplikaci LuNetka není.
- [x] Spravovatelné switche přes SNMP v2c: rychlost a provoz portů (u zařízení
      se zadá port switche, komunita v Integracích). Vlastní SNMP klient bez
      závislostí, ověřený proti net-snmp a falešnému switchi; skutečný
      spravovatelný switch v síti zatím není.
- [x] Volitelně iperf3 k zařízením, na kterých běží server (tlačítko v detailu
      zařízení pro přihlášené; iperf3 je v Docker image)
- [x] Animace toku podle skutečného provozu (kde jsou čítače: UPnP routeru,
      porty switche)

## Fáze 10: Chytrý první start (musí být hotová před vydáním v katalogu TrueNAS) ✅

Poznámky z první instalace na vlastním TrueNASu: přidávat zařízení jedno po
druhém je zdlouhavé, a když už mám zálohu, nechci průvodce vůbec procházet.

- [x] **Tři cesty na začátku průvodce** (po jazyku a heslu):
      1. **Najít zařízení v síti** (doporučeno): proskenuje síť a navrhne mapu
      2. **Nahrát zálohu** konfigurace (YAML z Nastavení → Obecné), se
         souhrnem a kontrolou jako v Nastavení, a hotovo
      3. **Přidat ručně**: jednoduchý průvodce krok za krokem (internet →
         router → co je k němu připojené)
- [x] **Výrobce podle MAC adresy** offline (vestavěná tabulka IEEE OUI, nic
      neodchází do internetu): zpřesní odhad typu (TP-Link/Ubiquiti →
      router/AP, Synology/QNAP → NAS, Raspberry Pi → Pi, Samsung/LG → TV…)
      a pozná náhodné „soukromé“ MAC adresy telefonů a notebooků (→ Wi-Fi)
- [x] **Návrh topologie ze skenu:** brána = router (internet nad ním), vše
      ostatní připojené k routeru, telefony a notebooky přes Wi-Fi, switche
      a AP jako rozbočovače. Zobrazí se jako strom; zařízení jde odškrtnout,
      přejmenovat, změnit typ a „připojeno k“. Hotovou mapu pak doladím sám
- [x] **Nové umístění stejně:** „+ Přidat umístění“ nabídne sken té sítě
      (běží-li tam LuNetka, nebo přes Tailscale subnet router) a návrh stromu
- [x] Další krok průvodce po skenu: „Máte Tailscale?“ se spárováním zařízení
      z tailnetu s nalezenými zařízeními přímo v průvodci (podle adresy v LAN,
      ze které se zařízení do Tailscale připojuje, názvu hostitele nebo jména);
      zbylá zařízení z tailnetu jde přidat zvlášť
- [x] Varování při skenu sítě, kam LuNetka nevidí: sken běží na serveru
      LuNetka (NAS), ne v prohlížeči. Když podsíť není místní ani dosažitelná
      přes trasu (např. pracovní síť notebooku), říct to předem, místo
      prázdného výsledku bez vysvětlení
- [x] Ověřit sken a návrh na skutečné síti (z TrueNASu, image `:edge`;
      první pokus odhalil chyby, opravené v 0.4.0)
- [x] **Ubiquiti zařízení se představí sama:** sken pošle každému živému
      zařízení dotaz UniFi discovery (UDP 10001, přímo na jeho adresu, žádný
      broadcast) a z odpovědi vezme jméno, MAC, model a typ (UAP → Wi-Fi AP,
      USW → switch, UDM/UXG/USG → router). Funguje i přes Tailscale subnet
      router, kde ARP nedá MAC (ověřeno na nanoHD na chalupě)
- [x] **Tapo / Kasa zařízení stejně:** dotaz TP-Link discovery (UDP 20002,
      přímo na adresu) vrátí model, MAC a druh zařízení, takže se z holé IP
      stane „Tapo P110 .4“ (typ Jiné, hub chytré domácnosti jako hub).
      Ověřeno na třech zásuvkách P110 / P110M na chalupě; jméno z aplikace
      Tapo vyžaduje přihlášení, takže se nenačítá

## Fáze 11: Otevřené porty ✅

V detailu zařízení zjistit, které porty má otevřené a co na nich běží
(jen pro přihlášeného správce).

- [x] **Sken portů z detailu zařízení:** „Prohledat běžné porty“ (~100
      nejčastějších, pár sekund) nebo „Všechny porty“ (1–65535), s průběhem
      a tlačítkem Zastavit. Vlastní asyncio TCP connect sken bez nmapu,
      omezený počet spojení, jen jeden sken naráz, jen adresy z vlastní sítě
      a tailnetu.
- [x] **Co na portu běží:** název služby, úvodní hláška (verze SSH, FTP…),
      u webů hlavička Server, titulek stránky (i po přesměrování na stejném
      serveru), přesměrování a přihlašovací „realm“, TLS certifikát (pro koho,
      kdo vydal, do kdy, podepsaný sám sebou) a rozpoznání známých aplikací
      (Home Assistant, TrueNAS, Proxmox, Synology, Plex, Jellyfin, Pi-hole,
      AdGuard, Portainer, UniFi, routery…). Webová rozhraní jsou odkazy.
- [x] **Paměť a změny:** poslední sken každého zařízení v
      `<DATA_DIR>/ports.json`; nový sken označí nové porty a vypíše zavřené.
- [x] **„Hlídat“:** otevře úpravu zařízení s předvyplněnou kontrolou služby
      (HTTP u webu, TCP port u ostatního); uloží se až po uložení.
- [ ] Později: pravidelný sken vybraných zařízení a upozornění na nově
      otevřený port.
- [ ] Později možná: UDP služby (DNS, mDNS, SNMP), rozpoznání aplikace podle
      favicony, převzetí aplikace z portu, který jen přesměrovává na jiný.

## Fáze 12: Porty routerů a switchů ✅

- [x] **Počet portů** u routeru, switche a Wi-Fi AP (`ports: {lan, wan}`, WAN
      jen u routeru), pole v Nastavení s nápovědou. Na kartě v mapě se porty
      nakreslí jako zásuvky: obsazené / volné, WAN (u switche a AP port 1 pro
      uplink) zvlášť na horní hraně, anténa pro zařízení na Wi-Fi. Čáry od
      zařízení na kabelu končí v „jejich“ zásuvce, čáry z Wi-Fi v anténě;
      víc kabelů než portů = červené „+N“. V detailu zařízení obsazeno / volno.
- [x] **Číslo portu:** zařízení na kabelu lze přiřadit ke konkrétnímu portu
      routeru, switche nebo AP (`link: {socket: 5}`, v Nastavení výběr „Port na
      …“, prázdné = automaticky). Ostatní zásuvky se plní popořadě; uplink
      switche / AP vezme nejnižší volný port. Čára končí v očíslované zásuvce,
      v detailu „port N na …“ a u rodiče seznam, co je v kterém portu.
- [ ] Později: převzít obsazení portů přes SNMP (který port má linku / jaké MAC).
- [x] **SFP porty a optika** (28. 12. 2026, podnět od uživatele): počet SFP portů vedle
      RJ45 (`ports: {lan: 8, sfp: 2}`, SFP mají čísla za RJ45 a vlastní tvar
      zásuvky), optický kabel (`link: {medium: fiber}`) jako dvojitá čára jiné
      barvy a volba „Port na tomto zařízení“ (`link.uplink_socket`), kterým
      vlastním portem je zařízení připojené nahoru.
- [x] **Čáry mezi lokalitami obcházejí karty** (28. 12. 2026): dřív vedly rovně za
      kartami a vypadaly, že končí u zařízení, které jen míjejí.
- [x] **Role DHCP serveru** (28. 12. 2026, podnět od uživatele): zaškrtávátko u
      zařízení (`dhcp: true`), štítek na kartě a v detailu tlačítko, které prohledá
      jeho síť.
- [x] **Zapojování v mapě** (28. 12. 2026, podnět od uživatele): režim, ve kterém se
      kabely prověsí a jdou přepojit tažením nebo klepnutím (port, karta, anténa,
      jiná lokalita), s vrácením. Fyzika kabelů je převzatá z projektu BORG XS-20.
- [x] **Port u každého zařízení na kabelu** (28. 12. 2026): zásuvka RJ45 nebo SFP místo
      kuličky, v mapě i při zapojování; počet portů i u NAS. Kabel ze „Spojů navíc“
      se kreslí do volného portu (rozbor sítě ho zatím nepočítá).
- [ ] Později možná: PoE, optický nebo SFP port WAN u routeru.

## Fáze 13: Lokality a detail zařízení ✅

- [x] **Rozbor sítě jako boční panel vlevo**, na místě AI asistenta (jeden
      levý panel: rozbor, nebo asistent; „Vysvětlit pomocí AI“ přepne na
      asistenta a šipka zpět vrátí rozbor). Na počítači spolu s detailem
      zařízení vpravo, na telefonu přes celou obrazovku, vždy jen jeden panel.
- [x] **MAC adresa v detailu zařízení** s výrobcem (offline tabulka OUI):
      volitelné pole `mac` v konfiguraci (vyplní ho hledání zařízení: ARP,
      UniFi, TP-Link; nebo ručně ve formuláři), jinak z ARP cache při kontrole
      (jen v paměti). Neznámá MAC = řádek se nezobrazí.
- [x] **Přejmenování přímo v detailu** (jen přihlášený správce): klik na
      název nebo tužku, Enter / opuštění pole uloží, Esc zruší, prázdný název
      neprojde, stav ukládání / uloženo / chyba.
- [x] **Nastavení → Zařízení jako karty lokalit:** počty zařízení podle stavu,
      internet (poskytovatel, rychlost), síť, jak ji LuNetka vidí, porty,
      poslední kontrola; „Najít zařízení zde“ s podsítí lokality, „Přidat
      zařízení“, rozbalení na strom zařízení, hledání napříč lokalitami.
      Název, umístění a smazání lokality jsou v kartě (⚙); záložka Lokality
      zmizela.
- [x] **Přibližování a posouvání mapy:** kolečko myši přibližuje u kurzoru,
      na touchpadu dva prsty posouvají a sevření přibližuje, tažením (i za
      kartu) se mapa posune, na telefonu jeden prst posouvá a dva přibližují.
      Ovládání +, −, 100 % a „Přizpůsobit obrazovce“, klávesy + − 0. Začíná
      celá mapa na obrazovce (je-li větší), pohled si prohlížeč pamatuje
      a po větší změně rozložení (nová lokalita, o čtvrtinu víc zařízení)
      mapu znovu přizpůsobí. Rozložení zůstává automatické.
- [x] **Stránka Zařízení (`#/devices`)**, hotovo 20. 12. 2026 (`59c4f07`,
      sloučeno `7a75a22`): všechna sledovaná zařízení pod sebou podle
      lokalit, u každého živý stav, graf historie (odezva + pruh stavů),
      dostupnost za zvolené období (24 h / 7 d / 30 d, jedno pro celou
      stránku) a odezva teď; hledání podle názvu, adresy a MAC. Název otevře
      mapu s detailem zařízení (`#/?node=<id>`, funguje i jako odkaz zvenku).
      Veřejná jako mapa, i v ukázce. V Mac aplikaci menu „Devices“ (⌘D)
      a nedostupná zařízení pod stavovým řádkem (`ddddb48`)
- [ ] Později možná: volné rozmístění karet tažením (uložené pozice).
- [ ] Později: shrnutí karet i na mapě (třeba v záhlaví lokality).
- [ ] Později: MAC adresa i pro zařízení přidaná průvodcem (teď jen z hledání
      v Nastavení a z ARP).

## Fáze 14: Hledání zařízení podle skutečných dat ✅

- [x] **Seznamy klientů místo odhadů** (jen čtení, nic se na zařízeních
      nemění):
      - **SNMP** u zařízení s `snmp: true`: tabulka MAC → port spravovaného
        switche (Q-BRIDGE / BRIDGE-MIB), sousedé LLDP, ARP tabulka routeru;
      - **UniFi Controller** (Integrace): API klíč dá AP nebo switch každého
        klienta, lokální účet jen pro čtení navíc port switche;
      - **Home Assistant**: `device_tracker` z routerových integrací (MAC, IP,
        jméno, ne port).
      Načítají se na pozadí každých 15 minut a čerstvě při každém hledání.
- [x] **Návrh rodiče s jistotou a důvodem:** jisté (MAC sama na portu
      switche, UniFi AP / port, soused LLDP), pravděpodobné (za AP na portu,
      za nespravovaným switchem, ARP tabulka routeru), slabý odhad (stejná
      síť jako router, brána prohledané sítě), jen tip (Wi-Fi zařízení
      a jediný AP v síti).
- [x] **Výsledky seskupené pod navrženým rodičem** (Nastavení i průvodce):
      u každého zařízení název, typ, rodič, důvod a port / zásuvka; tlačítko
      Potvrdit, „Potvrdit vše“ ve skupině, „Přidat potvrzená“. Nic není
      předem potvrzené a přidané se ukládá až tlačítkem Uložit.
- [x] Záložka **„Ze seznamů klientů“** v Najít zařízení: zařízení, která
      seznamy znají, bez hledání, s počtem nových.
- [ ] **TP-Link router (DHCP tabulka)** pro Archer AX10 / MR400: přihlášení
      je šifrované (RSA + AES). Hotová knihovna `tplinkrouterc6u` je pod
      GPLv3: s licencí MIT to nešlo, od přechodu na AGPL-3.0 (19. 12. 2026) je
      kompatibilní (AGPLv3 § 13 výslovně dovoluje spojení s GPLv3), takže
      blok padá; zbývá ověřit na skutečném routeru. Mezitím: integrace
      TP-Link Router v Home Assistantu dá klienty přes Home Assistant.
- [x] Nová zařízení ze seznamů klientů na zvonečku (19. 12. 2026): MAC
      adresa, kterou LuNetka ještě neviděla a není na mapě, je záznam
      „Nové zařízení v síti“ (s navrženým rodičem); první načtení zdroje je
      základ bez záznamů, víc než 10 najednou je jeden souhrnný záznam, MAC
      neviděná půl roku se zapomene. Klik otevře hledání zařízení na záložce
      „Ze seznamů klientů“. Zatím jen ve zvonečku, ne v kanálech upozornění.
- [ ] Později: SNMP v3 a GETBULK pro velké tabulky switchů.

## Fáze 9: Zveřejnění

- [x] Nový název **LuNetka**, zdrobnělina původního názvu, který je hojně
      používaný a jeho domény jsou obsazené. Logo a vzhled zůstávají
      (půlměsíc se sítí). Mezikrok „Hlaska“ (0.8.x) byl vrácen (0.9.0)
- [x] Organizace [`LuNetka`](https://github.com/LuNetka) na GitHubu
      založená (19. 12. 2026), zatím prázdná, jen aby jméno nikdo nezabral
- [x] **Repo zůstává pod autorem** (`oskar-stierand/LuNetka`), rozhodnuto
      21. 12. 2026. Přesun do organizace se nedělá: hvězdičky by se
      přenesly, ale image na GHCR ne (starý balíček i s počtem stažení by
      zůstal u osobního účtu, nový by začínal od nuly) a stávající instalace
      by musely přejít na novou adresu. Katalog TrueNAS organizaci
      nevyžaduje. Organizace `LuNetka` zůstává jen rezervovaná. Kdyby se
      přesun hodil později (víc správců), postup a seznam míst se starým
      vlastníkem jsou v [`docs/move-to-organization.md`](move-to-organization.md)
- [x] Doména `lunetka.com` zaregistrovaná (19. 12. 2026, Webglobe), DNS
      přepnuté na Endoru
- [x] Ověřit ochranné známky (rešerše 21. 12. 2026, jen podle názvu, ne
      podle obrázku; **není to právní posouzení**, jistotu dá jen rešerše
      advokáta nebo ÚPV):
      - **„LUNETKA“: žádná zapsaná ani přihlášená známka** v
        [TMview](https://www.tmdn.org/tmview/#/tmview/results?page=1&pageSize=30&criteria=C&basicSearch=lunetka)
        (pokrývá ÚPV, EUIPO, WIPO a ~75 dalších úřadů) ani ve
        [WIPO Global Brand Database](https://branddb.wipo.int/en/similarname).
        Přímé hledání v [databázi ÚPV](https://isdv.upv.gov.cz/webapp/!resdb.oza.frm)
        nešlo spolehlivě ověřit automaticky (vrátilo 0 i tam, kde TMview
        známku má); české známky jsou ale v TMview. EUIPO eSearch zvlášť
        neprohledán, unijní známky (EM) jsou v TMview.
      - Podobné: LUNETKY (Nestlé, CZ 93582 a WO 634747, třída 30) **zaniklé**;
        LUNETA / LUNETTA v CZ/EU jen v nesouvisejících třídách (6, 11, 19,
        29, 32, 33); ve třídách 9/42 LUNETA v USA (US 86912316, Luneta LLC,
        9 a 35) a ve Velké Británii (UK00003520726, 14 a 42). Česky
        „-netka“ ve třídách 9/42: MONETKA (CZ 568760, MONETA Money Bank)
        a Avonetka (CZ 562142); obojí je jiné slovo.
      - Weby a firmy s názvem LuNetka vyhledávání nenašlo. `lunetka.cz`
        (registrovaná 27. 2. 2025 přes FORPSI, vlastník anonymní, platí do
        27. 2. 2027) ukazuje jen parkovací stránku FORPSI, bez obsahu.
      - Pokud by šlo o vlastní známku: přihláška u ÚPV (ČR) nebo EUIPO (EU)
        ve třídách 9 a 42
- [x] **Web projektu [`lunetka.com`](https://lunetka.com)** (`website/`,
      původně angličtina a čeština, teď 12 jazyků, viz níže): statická
      stránka bez sledování a bez načítání čehokoli z internetu,
      screenshoty a animace toku, instalace (Docker, TrueNAS, ze zdrojového
      kódu, Mac ke stažení),
      bezpečnost a podpora. Běží na Endoře od 20. 12. 2026: DNS s IPv4
      i IPv6 (i pro `www`), certifikát Let's Encrypt Wildcard
      (`lunetka.com` + `*.lunetka.com`, prodlužuje se sám), vynucené
      přesměrování `http://` → `https://`. Odkaz na web je i u repa na GitHubu
- [x] **Web ve 12 jazycích** (20. 12. 2026): stejné jazyky jako aplikace,
      angličtina v kořeni, ostatní ve vlastní složce (`/cs/`, `/de/`…),
      přepínač jazyků bez JavaScriptu, `hreflang` a canonical. Stránky se
      generují z jedné šablony a překladů (`tools/website/`), kontrolu dělá
      `tools/website/check.py` (i v pytestu). Screenshoty a animace toku
      z vlastní sítě autora se simulovanými daty, pro každý jazyk zvlášť,
      skriptem `tools/website/shots.mjs`; klik na screenshot ho zvětší.
      Mac aplikace ke stažení (`download/LuNetka.dmg`, zatím nepodepsaná)
- [x] **Unraid Community Applications:** šablona a profil správce v
      `deploy/unraid/` (síť hostitele, bez privilegií, PUID 99 / PGID 100,
      volitelný socket Tailscale); veřejný repozitář
      `oskar-stierand/unraid-templates` plní `tools/unraid_repo_sync.sh`.
      Podáno přes `ca.unraid.net/submit` 29. 12. 2026: Validate a Scan bez
      výhrad, podání automaticky schváleno. LuNetka je v katalogu od jeho
      sestavení 30. 12. 2026 v 5:14; na skutečném Unraidu šablona neběžela
- [ ] Doplnit na web odkazy na podporu (GitHub Sponsors, Ko-fi, Bitcoin,
      Lightning) v `tools/website/page.html` + `strings/*.json` (12 jazyků)
      a pak `tools/website/build.py` a `check.py`. **Blokuje:** skutečné
      účty a adresy autora (Sponsors profil, Ko-fi jméno, BTC adresa,
      Lightning adresa); dokud nejsou, nic se nevymýšlí
- [x] **Ukázková síť (demo):** vymyšlená síť (domov, chata za Tailscale
      subnet routerem, skupina Tailscale) se simulovanými živými daty
      a historií. V aplikaci tlačítko „Prohlédnout ukázku“ v průvodci
      a v Nastavení → Obecné (vlastní data zůstanou netknutá, banner
      „Opustit ukázku“), pro veřejné demo `LUNETKA_DEMO=1` (jen čtení, bez
      přihlášení). Stejná síť slouží i jako ukázkový config (`backend/demo/config.yaml`)
- [x] Vyčistit osobní údaje (Tailscale IP, jména, místa, MAC) z **historie
      gitu** (19. 12. 2026): testovací data nahrazená vymyšlenou sítí
      (`1b2f2c3`), celá historie i tagy přepsané přes `git filter-repo`
      (`344df04`), e-mail autora je adresa GitHub noreply
- [ ] Požádat GitHub Support o odstranění starých commitů (zůstávají
      dosažitelné podle starého SHA a přes uzavřený pull request #1).
      Žádost odeslaná 19. 12. 2026, čeká se na odpověď
- [ ] Screenshoty, dokumentace, číslovaná vydání
      - [x] Screenshoty: README (`docs/map-ports.webp`), web (12 jazyků,
            `shots.mjs`), katalog TrueNAS (`deploy/truenas-catalog/assets/`)
      - [x] Dokumentace: README odpovídá aplikaci (stránka Zařízení,
            zapomenuté heslo, Mac aplikace); souhrn v sekci Roadmap
            aktualizovaný 21. 12. 2026
      - [x] GitHub Releases (21. 12. 2026): každý tag `v*.*.*` dostane
            vydání s poznámkami z CHANGELOGu (`tools/release_notes.py`: shrnutí
            z položky „Version X“ + názvy všech položek od minulého tagu),
            job `github-release` v `release.yml` po publikaci image; Mac
            workflow přiloží `.dmg` ke stejnému vydání
      - [x] První vydání na GitHubu je 0.9.9 (21. 12. 2026). Starší tagy
            jdou doplnit ručně, když bude potřeba
            (`python3 tools/release_notes.py v0.9.8 > notes.md` a
            `gh release create v0.9.8 --verify-tag --notes-file notes.md`)
- [x] Přepnout repo zpět na veřejné
- [x] Ikona aplikace v TrueNASu: logo LuNetky na tmavém zaobleném čtverci
      (`deploy/truenas-catalog/assets/icon.svg` + PNG 512 px), aby byly
      světlé uzly vidět i na světlé stránce, a tři screenshoty z ukázkové
      sítě. Custom App z YAML ikonu mít nemůže (pevná šablona „custom-app“,
      TrueNAS nečte OCI labely), takže přijde s katalogovou aplikací; odkazy
      na CDN TrueNASu doplní recenzent
- [x] Image běží bez roota (19. 12. 2026): server jako uid/gid 568
      (`apps`), vstupní skript předá stará data uživateli 568 a ponechá jen
      `NET_RAW`; stávající Docker Compose a Custom App beze změny. Ping,
      kterému hostitel nepovolí ICMP, hlásí „ping na tomto hostiteli není
      povolený“ místo „nedostupné“
- [x] Katalogová aplikace připravená v `deploy/truenas-catalog/lunetka/`
      (struktura `ix-dev/community/` z `truenas/apps`, knihovna 2.3.24):
      síť hostitele zapnutá, port 30688, ixVolume, volitelný socket
      Tailscale. Startuje jako root jen s `NET_RAW`, `SETUID` a `SETGID`
      a hned se přepne na 568, protože TrueNAS nepovoluje ping bez roota
      (`ping_group_range` = `1 0`). Lokálně prošla CI katalogu (`ci.py`, obě testovací
      konfigurace, `check_metadata.py`, `port_validation.py`)
- [x] Test na vlastním TrueNASu podle
      `deploy/truenas-catalog/TEST-NA-TRUENASU.md` (19. 12., TrueNAS
      25.10.9): stávající Custom App po přechodu na image bez roota běží
      (data předána 568); zkušební katalogová aplikace pinguje i při
      `ping_group_range` = `1 0`, najde zařízení, čte UPnP a Tailscale,
      zapisuje jako 568
- [x] Vydání 0.9.21 (31. 12. 2026): denní kontrola nové verze v serverové části (počítá i běžící
      instalace), verze viditelná v UI, měření spojení jako okno nad mapou, šablona pro Unraid
- [x] Vydání 0.9.22 (1. 1. 2027): tři příspěvky z forku (mesh sítě, virtuální stroje a kontejnery,
      Pangolin), CLA pro přispěvatele, přehled neuložených změn v Nastavení
- [x] Vydání 0.9.20 (29. 12. 2026): oprava zastavování aplikace Home Assistantu pod AppArmorem,
      test rychlosti v panelu Home Assistantu, aplikace bez štítku „experimentální“
- [x] Vydání 0.9.19 (29. 12. 2026): grafy v seznamu zařízení jedním požadavkem na obrazovku,
      aplikace Home Assistantu s hlídací adresou a vlastním profilem AppArmor
- [x] Vydání 0.9.18 (29. 12. 2026): kontrola hlavičky Host, provoz u routerů a lokalit, čára Tailscale
      i pingem, vlastní karta AI asistenta, tabulka nalezených zařízení, malá nápověda
- [x] Vydání 0.9.17 (28. 12. 2026): opravy z druhé prohlídky kódu, jeden pruh s uložením
      v Nastavení, přehlednější hledání a kratší průvodce bez tlačítka „Použít na mapě“
- [x] Vydání 0.9.16 (28. 12. 2026): port u každého zařízení na kabelu, počet portů
      u NAS
- [x] Vydání 0.9.15 (28. 12. 2026): zapojování kabelů přímo v mapě, legenda
      na začátku sbalená
- [x] Vydání 0.9.14 (28. 12. 2026): SFP porty a optika, čáry kolem karet, role DHCP
      serveru
- [x] Vydání 0.9.13 (24. 12. 2026): „Není v síti“ u telefonů a notebooků, změny
      IP adres podle MAC, lepší názvy a typy nalezených zařízení
- [x] Vydání 0.9.12 (22. 12. 2026): opravy z prohlídky celého kódu (viz
      `docs/NAPADY.md` pro to, co zbývá rozhodnout)
- [x] Vydání 0.9.11 (21. 12. 2026): větší šipka legendy; Mac aplikace 0.9.11
      na webu
- [x] Vydání 0.9.10 (21. 12. 2026): záhlaví mapy pro každou šířku s menu ☰,
      sbalitelná legenda; aplikace pro Home Assistant 0.9.10
- [x] Vydání 0.9.9 (21. 12. 2026): stránka Zařízení, zapomenuté heslo,
      aplikace pro Home Assistant, první vydání na GitHubu
- [x] Vydání 0.9.8 (image bez roota, první pod AGPL)
- [x] Katalogová aplikace připnutá na 0.9.9 s digestem (`ix_values.yaml`,
      `app_version`, koncept App Request), 21. 12. 2026
- [x] **LuNetka je v katalogu TrueNAS** (22. 12. 2026, větev `community`):
      <https://apps.truenas.com/catalog/lunetka/>. Issue
      [#7050](https://github.com/truenas/apps/issues/7050) a PR
      [#7051](https://github.com/truenas/apps/pull/7051) z 21. 12. 2026,
      sloučené druhý den bez připomínek. Správce při tom sám zvedl verzi na
      0.9.12 a upravil volbu pro socket Tailscale; změny jsou přenesené do
      `deploy/truenas-catalog/lunetka/`. Další verze má přebírat Renovate
- [x] Katalog sám přebírá nová vydání (ověřeno 29. 12. 2026 v `truenas/apps`,
      `ix-dev/community/lunetka`): roboti katalogu zvedli verzi 24. 12. (po 0.9.13)
      a 28. 12. na 0.9.16, asi 20 minut po tagu. Dávky běží několikrát denně, takže
      vydání těsně po sobě (0.9.14, 0.9.15) katalog přeskočí a vezme poslední
- [ ] Zkusit instalaci přímo z katalogu na skutečném TrueNASu a rozhodnout,
      jestli vlastní NAS přejde z Custom App `luneta` (postup v
      `deploy/truenas-catalog/POSTUP-ZALISTOVANI.md`, část 7)

## Nice to have (nápady bez termínu)

- [ ] **LuNetka na Raspberry Pi jako hotový obraz pro SD kartu.** Pro lidi bez
      NASu nebo serveru: nahrát obraz na kartu, zapnout Raspberry a LuNetka
      rovnou běží na `http://lunetka.local:8467`. Pod tím Raspberry Pi OS
      (64bit) s předinstalovaným Dockerem a LuNetkou v host síti (sestavení
      třeba přes `pi-gen`). Před tím ověřit image arm64 na skutečném Pi 4/5:
      staví se automaticky, ale na hardwaru ještě neběžel. Otevřené otázky:
      aktualizace systému a zabezpečení (kdo je udržuje), první nastavení
      Wi-Fi a hesla, opotřebení SD karty (zápisy historie). Zatím stačí návod
      v README: Raspberry Pi OS + Docker + `docker compose up -d`.
- [x] **Přístup správce: zapomenuté heslo a přihlášení.** Hotovo 20. 12. 2026.
      „Zapomenuté heslo?“ na přihlášení: jednorázový kód (15 minut, jednou)
      jen do logu serveru a do `data/password-reset-code.txt`, návod podle
      instalace (TrueNAS / Docker / Mac / ručně), bez e-mailu a cloudu.
      Přihlášení: zobrazit heslo, Caps Lock, odpočet při zablokování,
      „Zapamatovat přihlášení“. Nastavení → Přístup: změna hesla, platnost
      přihlášení, „Odhlásit všechny ostatní prohlížeče“. Upozornění na
      bezpečné uložení hesla všude, kde se nastavuje.
      - [ ] Později, zatím neschválené: poslední přihlášení (čas, IP) a
            neúspěšné pokusy, zápis do zvonečku a upozornění přes ntfy /
            Telegram; příkaz `lunetka-reset-password` pro `docker exec`;
            TOTP (spíš přehnané pro domácí síť).
      - [x] Mac aplikace: „Kód pro obnovu hesla…“ v menu na liště ukáže kód
            (s tlačítky Kopírovat a Otevřít přihlášení), 20. 12. 2026.
- [x] **Log změn v síti a notifikační centrum (zvoneček).** Hotovo
      19. 12. 2026 podle návrhu níže (zbývá jen bod „Později“). LuNetka si vede
      chronologický log toho, co se v síti změnilo:
      - přidané nebo odebrané zařízení či lokalita;
      - zapnutí a vypnutí zařízení (přechody stavu online ↔ offline);
      - otevřené a zavřené porty na sledovaných zařízeních (navazuje na
        „Později: pravidelný sken“ ve fázi 11);
      - úpravy topologie (změna rodiče, typu spojení, zásuvky).

      Každý nový záznam se ohlásí na **zvonečku v záhlaví** (počet
      nepřečtených). Klik na zvoneček otevře chronologicky seřazený seznam
      změn v **pravém panelu** (stejně jako detail zařízení), nejnovější
      nahoře, s odkazy na zařízení. Detail zařízení a log sdílejí pravou
      stranu: klik na zařízení v logu otevře jeho detail (s cestou zpět
      na log).

      **Dohodnutý návrh (19. 12. 2026):**
      - **Úložiště:** tabulka `changes` v `history.sqlite` (vedle historie
        stavů), 90 dní a nejvýš 10 000 záznamů. Záznam = čas, druh (kód),
        zařízení / lokalita, zdroj a parametry; backend posílá jen kódy.
      - **Zapnutí a vypnutí:** stejná logika jako upozornění (výpadek až po
        N neúspěšných měřeních, návrat, restart), takže se nic nepočítá
        dvakrát. Zapisuje se u všech hlídaných zařízení, i vyloučených
        z upozornění a bez nastavených kanálů. „Neznámo“ a nedosažitelná
        lokalita se nezapisují. Opakované výpadky jednoho zařízení
        (blikání) UI sloučí do jednoho řádku.
      - **Porty:** v 1. verzi nové a zavřené porty z ručních skenů (první
        sken zařízení je jen základ a nic nezapíše). Pravidelný sken s volbou
        „Hlídat porty“ u zařízení je 2. krok.
      - **Konfigurace:** porovnání před a po uložení: zařízení a lokalita
        přidané, odebrané, přejmenované; změna rodiče, typu spojení,
        zásuvky, typu zařízení a kontroly. U každého záznamu zdroj:
        Nastavení, AI návrh, průvodce, import zálohy, přejmenování v detailu.
        Šířka lokality na mapě a nalezená, ale nepřidaná zařízení se
        nezapisují.
      - **Kdo log vidí:** jen přihlášený správce. Ukázka (demo) má vlastní
        vymyšlený log, viditelný všem.
      - **Přečteno:** na prohlížeč (`localStorage`, „naposledy viděno“).
        Nový prohlížeč začíná bez nepřečtených. Zavření panelu nebo
        „Označit vše jako přečtené“ zvoneček vynuluje.
      - **Kanály upozornění** zůstávají beze změny (log nic neposílá).
      - **UI:** zvoneček s počtem nepřečtených; pravý panel sdílený
        s detailem („← Log změn“ z detailu zpět); filtry druh a lokalita;
        nadpisy dnů a relativní čas; živé aktualizace při každém načtení
        stavu; na telefonu celá obrazovka; celý log i jako samostatná
        stránka `#/log` (třeba pro monitoring na zdi).
      - **Později:** pravidelný sken portů a upozornění na nově otevřený
        port, vrácení změny konfigurace ze záznamu.
- [ ] **AI asistent „na zkoušku“ bez vlastního klíče (až po zveřejnění).**
      Největší překážka AI je dnes nutnost založit si účet v Claude Console
      a dobít kredit. Základní verze by proto dostala malý denní limit (např.
      25 dotazů) přes službu autora; komu nestačí, vloží vlastní klíč jako
      dnes (pak jde LuNetka přímo na Claude API a služba se nepoužije).
      - **Klíč nikdy v aplikaci:** image i kód jsou veřejné, přibalený klíč
        by si kdokoli vytáhl a limit v kódu u uživatele by šel vypnout. Proto
        prostředník (proxy), třeba `ai.lunetka.com` na Cloudflare Workers:
        drží klíč, ověří instalaci, počítá limity a teprve pak volá Claude.
      - **Ochrana proti zneužití:** limit na instalaci i na IP, nejlépe
        registrace e-mailem a hlavně **celkový denní strop** nákladů, po
        kterém se služba na ten den vypne.
      - **Náklady:** s Haiku 5.5 odhadem ~0,005 USD za dotaz, tedy 25 dotazů
        denně ≈ 3–4 USD měsíčně na velmi aktivního uživatele (většina se
        ptá mnohem méně). Krýt by to mohly API kredity, které patří k plánu
        Max (100 USD měsíčně; předplatné samo nejde, jen API kredity).
      - **Soukromí:** dotazy (topologie, IP, jména zařízení) by šly přes
        server autora, takže autor je zpracovatel podle GDPR: zásady ochrany
        soukromí, nic neukládat, v UI jasně říct, že dotaz jde přes službu
        LuNetka. Podmínky Anthropicu produkt nad API pro jiné lidi dovolují,
        autor ale odpovídá za způsob použití.
      - **Odhad práce:** 2–3 sessions (služba s limity a stropem, volba
        „zkušební AI / vlastní klíč“ v Integracích, zásady soukromí). Dává
        smysl, až bude vidět, kolik lidí LuNetku používá.
