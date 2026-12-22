# Nápady na vylepšení a nové funkce

Seznam z prohlídky celého kódu (22. 12. 2026). Chyby nalezené při prohlídce
jsou opravené (viz `CHANGELOG.md`); tady je to, co opravou na jeden řádek není:
rozhodnutí o chování, vylepšení a nové funkce. Seřazeno podle přidané hodnoty,
nejcennější nahoře. Pracnost: S = hodiny, M = den až dva, L = víc.

Plán fází zůstává v `docs/ROADMAP.md`; položky odsud se tam přesouvají, až se
na nich začne pracovat.

## A. Nejdřív rozhodnout (bezpečnost a spolehlivost hlídání)

Tohle nejsou nové funkce, ale místa, kde LuNetka dnes může mlčet nebo pustit
dál někoho, koho nemá. Každé potřebuje rozhodnutí o chování, proto nebylo
opraveno rovnou.

1. **Home Assistant: kdo je správce LuNetky** (S–M). Přes panel (Ingress) je
   správcem každý, koho Home Assistant pustí. `panel_admin: true` nejspíš jen
   skrývá položku v postranním panelu, takže běžný uživatel HA (člen rodiny)
   by přes přímou adresu panelu dostal plná práva bez hesla. Ověřit na
   skutečném HA; pokud to tak je, ptát se Supervisoru, zda je uživatel správce.
2. **Výpadek celé vzdálené lokality se nehlásí** (M). Když LuNetka není
   v síti lokality a neodpoví z ní nic, stav se přepíše z „nedostupné“ na
   „neznámé“ (`away_from_site`). To je správně pro notebook na cestách, ale
   na serveru 24/7 to znamená, že výpadek chaty za Tailscale routerem nebo
   výpadek celé sítě při Dockeru v režimu bridge nepřijde jako upozornění.
   Návrh: pamatovat si, z jakých sítí byla lokalita naposledy dosažena;
   „pryč“ jen tehdy, když se sítě tohoto počítače od té doby změnily.
3. **Chyba integrace není výpadek zařízení** (S, nové texty ve 12 jazycích).
   Odvolaný token Home Assistantu (401) nebo restart HA za proxy (502/503)
   dnes označí všechna zařízení hlídaná přes HA jako nedostupná a pošle
   upozornění. Stejně špatný klíč TrueNAS. Návrh: 401/403 a 5xx → „neznámé“
   s důvodem „integrace neodpovídá / odmítla přihlášení“.
4. **Veřejné demo s AI klíčem nemá limit útraty** (S). Na serveru
   `LUNETKA_DEMO=1` stačí k dotazu na asistenta hlavička, bez limitu na
   návštěvníka i celkově. Návrh: počet dotazů na návštěvníka za hodinu,
   denní strop, v demu vždy jen Haiku a nikdy uložený klíč.
5. **Dvě LuNetky nad stejnými daty na Macu** (S). Druhá kopie aplikace
   (spuštěná z `.dmg`, když ta z Aplikací běží) nastartuje druhý server na
   portu 8468 nad stejnou složkou: dvojí hlídání, dvojí upozornění, dva
   zapisovatelé. Návrh: zámek na složce s daty a soubor s PID starého serveru.
6. **Import dat na Macu bez návratu** (M). Když import selže v půlce, zůstane
   složka napůl naimportovaná a hlášení neřekne, kde je záloha. Návrh:
   importovat vedle a prohodit až po úspěchu; zálohy `backup-<datum>` umět
   obnovit z nabídky.
7. **Neuložené změny při odchodu z Nastavení** (S). Zavření karty a reload se
   teď zeptají; tlačítko Zpět, klik na logo a Odhlásit pořád ne. Rozepsaný
   formulář zařízení se nepočítá jako změna.

## B. Vysoká hodnota

8. **Kořenová příčina v upozorněních** (M). Když spadne switch a sedm
   zařízení za ním, poslat jedno „Switch je nedostupný (+7 za ním)“ místo
   osmi zpráv. Strom už je v `outages.py`.
9. **Fronta nedoručených upozornění** (S–M). Typický případ: spadne router,
   ntfy/Telegram není dosažitelný, zpráva „spadlo“ se ztratí a přijde jen
   „zase běží“. Uložit a poslat později s původním časem.
10. **Stav hlídání přežije restart** (M). Po restartu nebo aktualizaci se
    dnes ztratí „je dole od…“, takže nepřijde „zase běží“ a v deníku zůstane
    výpadek bez konce. Uložit stav do `history.sqlite`.
11. **Mac aplikace: dokončit aktualizace** (S, jednorázově od uživatele).
    Chybí vygenerovat klíč (`swift macos/updatesign.swift keygen --github`);
    do té doby se žádná stažená aplikace neaktualizuje a ani neví, že je
    novější verze.
12. **Okno údržby / ztišit zařízení** (M). „Neupozorňovat hodinu / do zítřka“
    z detailu zařízení; čas údržby se nepočítá do dostupnosti.
13. **Mapa se sama obnoví po změně konfigurace** (S–M). Nástěnný displej nebo
    druhý prohlížeč dnes neuvidí přidané zařízení, dokud se stránka nenačte
    znovu. Stačí číslo revize v `/api/status`.
14. **Hledání na mapě** (M). `/` nebo Ctrl+K, napsat název, mapa na zařízení
    najede a otevře detail.
15. **Platnost TLS certifikátu u HTTP kontrol** (M). „Certifikát NAS vyprší
    za 9 dní“ jako nález v rozboru a volitelné upozornění. Čtení certifikátu
    už je v průzkumu portů.
16. **Kontrola internetu samotné LuNetky** (S–M). Jedna levná vnější sonda za
    cyklus; při výpadku označit uzly „internet“ a upozornění odložit do fronty.
17. **Historie záloh konfigurace** (M). Posledních N verzí místo jednoho
    `.bak`, s „vrátit toto uložení“ přímo z deníku změn.
18. **Úplná záloha a obnova z rozhraní** (M). Jeden archiv: konfigurace,
    přihlašovací údaje (volitelně šifrované heslem), rychlosti linek, porty
    a konzistentní kopie historie. Dnes jde exportovat jen YAML.
19. **Za reverzní proxy** (S). Nastavení důvěryhodných proxy. Bez něj mají
    všichni návštěvníci stejnou IP: zámek přihlášení je společný (kdokoli
    může správce zamknout) a měření rychlosti se přiřadí špatnému zařízení.
20. **Co vidí veřejná mapa** (M). Volba „vše / jen stavy / nic bez
    přihlášení“. Dnes anonymní návštěvník dostane adresy, MAC, vlastní pole
    a blok upozornění.
21. **Asistent vidí historii** (M). Nástroje pro čtení: průběh dostupnosti,
    deník změn, poslední průzkum portů. Odpoví pak na „co se změnilo, než to
    spadlo“ bez nového rizika zápisu.
22. **Měsíční útrata za AI** (M). Součet v Integracích a volitelný strop,
    po kterém se asistent vypne.
23. **Vlastní diagnostika** (S). `/api/healthz` a rozbor hlásí: hlídací cyklus
    padá, historie se nezapisuje, soubor s údaji nejde přečíst. Dnes je to
    jen v logu.
24. **Zachytit chybu jedné části mapy** (S). Jeden špatný záznam nesmí shodit
    celou stránku; obalit mapu a panely hranicí s „zkusit znovu“.
25. **Nativní oznámení na Macu** (M). Zařízení spadlo / zase běží, klik
    otevře jeho detail.
26. **Mac: „Přesunout do Aplikací“ při prvním spuštění** (S). Ze složky
    Stažené nebo z `.dmg` nefunguje správně spouštění po přihlášení ani
    oprávnění k místní síti.

## C. Střední hodnota

27. **Upozornění na nové zařízení v síti** (S). Do deníku už jde, volitelně
    poslat i do kanálů.
28. **mDNS/Bonjour v hledání zařízení** (M). Výrazně lepší názvy a typy
    u Apple a IoT zařízení než z portů.
29. **Zhoršený stav** (M). Odezva nebo ztráta paketů nad obvyklou hodnotou
    zařízení: 2–3 pingy, hlásit ztrátu.
30. **Kontrola DNS** (S). Nový typ: přelož jméno přes daný resolver. Výpadek
    Pi-hole/AdGuardu je častá domácí porucha.
31. **Víc ze SNMP** (M). Uptime (restart u každého SNMP zařízení), chyby
    na portech jako nález „špatný kabel“, příkon PoE.
32. **SNMP GETBULK** (S–M). Čtení tabulek 10–50× méně pakety.
33. **Opakování / tiché hodiny / priorita** (S–M). „Pořád nedostupné“ po N
    hodinách, noční klid, důležitost zařízení.
34. **Detekce kmitání** (M). Víc než N změn za hodinu → jedno „X je
    nestabilní“ a ticho do uklidnění.
35. **Pravidelný průzkum portů** (S–M). Týdně běžné porty, změny do deníku.
36. **Wake-on-LAN** (S). Tlačítko v detailu zařízení se známou MAC.
37. **Wi-Fi klienti z UniFi** (M). Signál, pásmo, přechody mezi AP.
38. **Události místo dotazování** (M). Server-sent events pro stav a deník:
    mapa se změní hned, méně zátěže od otevřených karet.
39. **Výkon při stovkách zařízení** (M). Historie ukládá řádek na zařízení
    a cyklus (při 5 s a 200 zařízeních desítky milionů řádků), rozbor nad ní
    počítá při každém otevření. Ukládat jen změny stavu nebo výsledek držet
    v paměti; ve frontendu `siteOf` a rozmístění mapy.
40. **Filtr stavu** (S). „Jen nedostupná a neznámá“ na mapě i v seznamu.
41. **Kiosk** (S). `#/?kiosk=1`: bez tlačítek a legendy, mapa na celou
    plochu, pro tablet na zdi.
42. **Světlý vzhled** (M). Podle systému.
43. **Odkaz na zařízení v adrese** (S). `#/?node=<id>` zůstane, Zpět zavře
    detail, jde uložit do záložek.
44. **Zpět a hromadné úpravy v Nastavení** (M). „Zařízení odebráno – vrátit“,
    výběr více řádků.
45. **Průvodce přežije reload** (S).
46. **Souběh dvou uložení** (M). Dvě karty nebo asistent a Nastavení se dnes
    tiše přepíšou.
47. **Tokeny jen pro čtení** (M). Pro senzory v HA, skripty a widgety.
48. **Export CSV/JSON** (S). Historie, deník, seznam zařízení.
49. **Týdenní shrnutí** (S–M). Den a hodina v Nastavení; Markdown převést
    pro Telegram/ntfy; při přechodné chybě AI zkusit později; měsíční
    shrnutí.
50. **Asistent** (S–M). Poslední odpověď i po vyčerpání kol nástrojů;
    rozhovory a návrhy přežijí restart; karta návrhu ukáže všechna pole
    přidaného zařízení (dnes nejsou vidět URL kontroly, SNMP, MAC).
51. **Odhlášení ruší relaci na serveru** (M). Zkopírovaná cookie dnes platí
    až 30 dní, dokud se nepoužije „odhlásit ostatní“.
52. **Mac** (S každé). Odložit restart po aktualizaci, dokud je okno
    v použití; návrat k předchozímu balíčku, když nový padá; zastavit stránku
    při zavřeném okně; poznámky k verzi; „Exportovat diagnostiku“; QR kód
    adresy v síti; varování při povolení místní sítě bez hesla.
53. **Vydávání** (S–M). Jeden skript, který zvedne verzi všude (dnes ručně
    na šesti místech, katalog TrueNAS je na 0.9.9); zkouška hotového image
    v CI (odpovídá, běží jako 568, ping); zamknuté verze závislostí; akce
    v CI připnuté na SHA; `.dmg` pro web sestavovat v CI.
54. **Aplikace pro HA** (S). `watchdog` na `/api/healthz`; „Přístup ze sítě“
    zavřít, když nejde přečíst nastavení (dnes se otevře).

## D. Nižší hodnota

55. Nativní ICMP bez spouštění `ping` (M).
56. Interval pro jednotlivé kontroly (M).
57. Změna MAC na stejné IP do deníku (S).
58. Zámek přihlášení a kód pro reset odolné proti souběžným pokusům (S).
59. Měření rychlosti: jeden běžící test na klienta, čas brát ze serveru (S).
60. Web: verze, datum a SHA-256 u tlačítka ke stažení, generované ze
    sestavení; „Co je nového“; prázdné karty podpory (S).
61. Mac: zkratky ⌘, a ⌘L, volba portu, sestavení pro Intel (S–M).
62. Notarizace Developer ID (L, potřebuje účet Apple): zmizí „Přesto
    otevřít“.
63. Původ image (SBOM, attestations), základní image podle digestu (S).
64. Zmenšení `history.sqlite` u stávajících instalací (S): nové soubory se
    už zmenšují samy, starým by pomohl jednorázový `VACUUM`.
