# Test katalogové aplikace na vlastním TrueNASu

TrueNAS (24.10 a novější) neumí přidat vlastní katalog, takže aplikaci
z katalogu před schválením nejde nainstalovat „z katalogu“. Dá se ale
spustit přesně tak, jak by ji spustil katalog: soubor
[`truenas-test-app.yaml`](truenas-test-app.yaml) je výstup katalogového
rendereru (uživatel 568, jen `NET_RAW`, `no-new-privileges`, síť hostitele,
port 30684) a vloží se jako Custom App vedle stávající instalace. Ta zůstane
netknutá.

Test má smysl až po sloučení změny „image bez roota“ do `main`, protože
zkušební YAML používá `:edge` (jinak by u zařízení, kam nejde ping, místo
„ping na tomto hostiteli není povolený“ bylo „nedostupné“).

## 0. Stávající instalace po sloučení do `main`

Pokud stávající aplikace používá `:edge` nebo `:latest` s
`pull_policy: always`, při příštím restartu dostane nový image. Ten při
startu jednou předá složku s daty uživateli 568 (`apps`) a dál běží bez
roota. V logu aplikace je pak řádek
`LuNetka: changing the owner of /data to 568:568`. Zkontrolujte, že mapa,
historie, přihlášení a stavy přes Tailscale fungují jako předtím. Kdyby ne:
do `environment:` přidat `LUNETKA_RUN_AS_ROOT: "1"` a dát vědět.

## 1. Příprava

1. *Datasets* → `apps` → *Add Dataset*: název `lunetka-test`, preset
   **Apps**, *Save*. Musí být prázdný a nový, nikdy ne dataset běžící
   aplikace.
2. Zjistit, jestli hostitel povoluje ping bez roota: *System* → *Shell*:

   ```bash
   sysctl net.ipv4.ping_group_range
   ```

   `0 2147483647` znamená, že ping z katalogové aplikace půjde. `1 0`
   znamená, že nepůjde (pak to prosím poznamenat, je to důležité pro PR).

## 2. Instalace

*Apps* → *Discover Apps* → **⋮** → *Install via YAML*. Název
**`lunetka-test`**, vložit obsah `truenas-test-app.yaml` a v řádcích
`CHANGE` nahradit `tank` názvem poolu (dvě cesty: data a socket
Tailscale). *Save*.

## 3. Co ověřit

- Aplikace je *Running* a po chvíli *Healthy*.
- `http://<nas>:30684/` ukáže průvodce. Projít ho se zkušebním heslem:
  - najít zařízení v síti (*Najít zařízení*);
  - zařízení s kontrolou ping jsou dostupná (ne „ping na tomto hostiteli
    není povolený“);
  - zařízení přes Tailscale mají stav (ne „neznámé“).
- V detailu zařízení se dá spustit sken portů. Pokud nějaké zařízení běží
  `iperf3 -s`, zkusit i měření rychlosti.
- *Apps* → `lunetka-test` → *Logs*: žádné chyby `Permission denied`.
- *Shell*: `ls -ln /mnt/<pool>/apps/lunetka-test` ukáže soubory s vlastníkem
  `568 568`.

## 4. Úklid

*Apps* → `lunetka-test` → *Delete*, potom smazat dataset
`apps/lunetka-test`. Stávající aplikace a její data se testu nedotknou.

Výsledek (co fungovalo, hodnota `ping_group_range`, verze TrueNASu) se
hodí do popisu pull requestu.
