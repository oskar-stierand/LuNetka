"""Alerts: notice when a monitored device goes down, comes back or restarts, and tell the user.

How a state change is detected (`Tracker`, pure and synchronous, so it is easy to test):
  * Only devices with a monitor count, minus `alerts.exclude`. Static devices never alert.
  * A device is "down" only after `alerts.failures` failed checks in a row (default 3);
    one good check resets the counter, so a single lost ping is not an alert.
  * `unknown` results (integration not configured, Tailscale CLI missing, poll error)
    carry no information: they neither count as a failure nor reset the counter.
  * The first time a device is seen (LuNetka has just started, the device is new or its
    monitor/address changed in a config save) its current state is the baseline and no
    message is sent. A device that is already down then stays silent until it recovers
    (and the recovery is silent too, as its outage was never announced).
  * A recovery message (`alerts.recovery`) is sent for every announced outage. An outage
    that began while no channel was set was not announced, so its end is silent too.
  * A reboot (`alerts.reboot`, default on): a `unifi` check whose uptime dropped, found
    by backend/reboots.py and marked as `status[id]["reboot"]`. A device that was down
    long enough to be announced and comes back with a low uptime is a recovery, not a
    reboot (reboots.py does not mark it), so one outage is never reported twice.

Integrations: a check that asks Home Assistant (or TrueNAS with a wrong key) is
`unknown` when the integration itself fails, so the devices behind it are silently not
watched. That is reported once per integration (`integration_down`), not per device:
  * After `alerts.failures` cycles in which none of its checks got an answer; one answer
    ends it (`integration_up`, when `alerts.recovery`). A change of the reason (first no
    answer, then a refused key) is reported again.
  * There is no silent baseline: an integration that does not work when LuNetka starts is
    reported too, else a token that expired while LuNetka was off would never be noticed.
  * Quiet when the fault is on this side (`away`, see presence.services_away) and while
    the device it runs on is itself reported as down (`hosts`): one outage, one message.
  * An entity that Home Assistant no longer has (`entity_not_found`) is reported for its
    device (`unwatched`), with the same count and a silent baseline like "down".

All other changes found in one poll cycle are sent as at most four messages per channel
(one "down", one "back", one "restarted", one "not watched"), so a switch going down with ten devices behind it is one
push, not ten.

Message text: the backend otherwise sends only codes, but a push notification has to be
text. `TEXTS` below renders it in `alerts.language` (default: the map's default language).
The templates live here rather than in the frontend locale files because the backend
image does not ship the frontend sources, and these few strings must work with no
browser open. `tests/test_alerts.py` checks every language has every template.

Channels (credentials from secrets.yaml → `Secrets.alerts`):
  ntfy            POST JSON to the server root (topic, title, message, tags, priority);
                  optional access token as Bearer.
  telegram        Bot API sendMessage (bot token + chat id).
  home_assistant  POST /api/services/notify/<service> with the Integrations URL/token.
  webhook         POST JSON {event, title, message, nodes: [...]} to any URL
                  (event "down" | "up" | "reboot" | "unwatched" | "integration_down" |
                  "integration_up" | "test" | "weekly_summary"; the integration events list
                  the devices behind it and carry `integration: {id, reason, duration_s}`; a reboot's
                  nodes carry `rebooted_at` and `previous_uptime_s`; a weekly summary has
                  no nodes but `summary: {id, start, end, facts}`, see backend/weekly.py).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import urlsplit, urlunsplit

import httpx

from .pollers import result
from .schema import ALERT_CHANNELS, Config, Node
from .store import Secrets, Store

log = logging.getLogger("lunetka.alerts")

DRAIN_SECONDS = 5.0   # how long a stop of the server waits for messages being sent

# ------------------------------------------------------------------ texts
# {name} device, {site} its location, {count} number of devices, {names} a list of
# names, {duration} how long it was down (or, for a reboot, had been running),
# {title} the network's name.
TEXTS: dict[str, dict[str, str]] = {
    "en": {"down": "{name} is down", "down_many": "{count} devices are down",
           "up": "{name} is back online", "up_many": "{count} devices are back online",
           "reboot": "{name} restarted", "reboot_many": "{count} devices restarted",
           "integration_unreachable": "{name} is not responding",
           "integration_unauthorized": "{name} rejected the credentials",
           "integration_up": "{name} is responding again",
           "not_watched": "Devices not being watched: {count} ({names})",
           "unwatched": "{name} is not being watched",
           "unwatched_many": "{count} devices are not being watched",
           "entity_missing": "Home Assistant has no entity {entity}",
           "was_up": "Had been running for {duration}",
           "was_down": "Down for {duration}", "test_title": "LuNetka test",
           "test_body": "Alerts from {title} work.",
           "summary_title": "Weekly summary: {title}", "summary_body": "Availability {availability} % (week before {prev} %) · outages: {outages} (week before {prev_outages})",
           "summary_worst": "Most outages: {names}", "summary_none": "No outages this week."},
    "cs": {"down": "{name} nefunguje", "down_many": "Nefunguje {count} zařízení",
           "up": "{name} zase funguje", "up_many": "Zase funguje {count} zařízení",
           "reboot": "{name} – restart", "reboot_many": "Restart {count} zařízení",
           "integration_unreachable": "{name} neodpovídá",
           "integration_unauthorized": "{name} odmítl přístupové údaje",
           "integration_up": "{name} zase odpovídá",
           "not_watched": "Nehlídaná zařízení: {count} ({names})",
           "unwatched": "{name} se nehlídá",
           "unwatched_many": "{count} zařízení se nehlídá",
           "entity_missing": "Home Assistant nemá entitu {entity}",
           "was_up": "Doba běhu před restartem: {duration}",
           "was_down": "Výpadek trval {duration}", "test_title": "LuNetka – test",
           "test_body": "Upozornění ze sítě {title} fungují.",
           "summary_title": "Týdenní shrnutí: {title}", "summary_body": "Dostupnost {availability} % (týden předtím {prev} %) · výpadky: {outages} (týden předtím {prev_outages})",
           "summary_worst": "Nejvíc výpadků: {names}", "summary_none": "Tento týden žádné výpadky."},
    "de": {"down": "{name} ist ausgefallen", "down_many": "{count} Geräte sind ausgefallen",
           "up": "{name} ist wieder online", "up_many": "{count} Geräte sind wieder online",
           "reboot": "{name} wurde neu gestartet", "reboot_many": "{count} Geräte wurden neu gestartet",
           "integration_unreachable": "{name} antwortet nicht",
           "integration_unauthorized": "{name} hat die Zugangsdaten abgelehnt",
           "integration_up": "{name} antwortet wieder",
           "not_watched": "Nicht überwachte Geräte: {count} ({names})",
           "unwatched": "{name} wird nicht überwacht",
           "unwatched_many": "{count} Geräte werden nicht überwacht",
           "entity_missing": "Home Assistant hat keine Entität {entity}",
           "was_up": "Laufzeit davor: {duration}",
           "was_down": "Ausfall dauerte {duration}", "test_title": "LuNetka-Test",
           "test_body": "Benachrichtigungen von {title} funktionieren.",
           "summary_title": "Wochenbericht: {title}", "summary_body": "Verfügbarkeit {availability} % (Vorwoche {prev} %) · Ausfälle: {outages} (Vorwoche {prev_outages})",
           "summary_worst": "Die meisten Ausfälle: {names}", "summary_none": "Diese Woche keine Ausfälle."},
    "es": {"down": "{name} no responde", "down_many": "{count} dispositivos no responden",
           "up": "{name} vuelve a estar en línea", "up_many": "{count} dispositivos vuelven a estar en línea",
           "reboot": "{name} se ha reiniciado", "reboot_many": "{count} dispositivos se han reiniciado",
           "integration_unreachable": "{name} no responde",
           "integration_unauthorized": "{name} rechazó las credenciales",
           "integration_up": "{name} vuelve a responder",
           "not_watched": "Dispositivos sin vigilar: {count} ({names})",
           "unwatched": "{name} no se está vigilando",
           "unwatched_many": "{count} dispositivos no se están vigilando",
           "entity_missing": "Home Assistant no tiene la entidad {entity}",
           "was_up": "Tiempo en marcha antes: {duration}",
           "was_down": "Caído durante {duration}", "test_title": "Prueba de LuNetka",
           "test_body": "Las alertas de {title} funcionan.",
           "summary_title": "Resumen semanal: {title}", "summary_body": "Disponibilidad {availability} % (semana anterior {prev} %) · caídas: {outages} (semana anterior {prev_outages})",
           "summary_worst": "Más caídas: {names}", "summary_none": "Sin caídas esta semana."},
    "fr": {"down": "{name} est hors service", "down_many": "{count} appareils sont hors service",
           "up": "{name} est de nouveau en ligne", "up_many": "{count} appareils sont de nouveau en ligne",
           "reboot": "{name} a redémarré", "reboot_many": "{count} appareils ont redémarré",
           "integration_unreachable": "{name} ne répond pas",
           "integration_unauthorized": "{name} a refusé les identifiants",
           "integration_up": "{name} répond de nouveau",
           "not_watched": "Appareils non surveillés : {count} ({names})",
           "unwatched": "{name} n’est plus surveillé",
           "unwatched_many": "{count} appareils ne sont plus surveillés",
           "entity_missing": "Home Assistant n’a pas d’entité {entity}",
           "was_up": "Durée de fonctionnement avant : {duration}",
           "was_down": "Panne de {duration}", "test_title": "Test LuNetka",
           "test_body": "Les alertes de {title} fonctionnent.",
           "summary_title": "Résumé de la semaine : {title}", "summary_body": "Disponibilité {availability} % (semaine précédente {prev} %) · pannes : {outages} (semaine précédente {prev_outages})",
           "summary_worst": "Le plus de pannes : {names}", "summary_none": "Aucune panne cette semaine."},
    "it": {"down": "{name} non risponde", "down_many": "{count} dispositivi non rispondono",
           "up": "{name} è di nuovo online", "up_many": "{count} dispositivi sono di nuovo online",
           "reboot": "Riavvio di {name}", "reboot_many": "{count} dispositivi si sono riavviati",
           "integration_unreachable": "{name} non risponde",
           "integration_unauthorized": "{name} ha rifiutato le credenziali",
           "integration_up": "{name} risponde di nuovo",
           "not_watched": "Dispositivi non sorvegliati: {count} ({names})",
           "unwatched": "{name} non è sorvegliato",
           "unwatched_many": "{count} dispositivi non sono sorvegliati",
           "entity_missing": "Home Assistant non ha l’entità {entity}",
           "was_up": "In funzione da {duration} prima del riavvio",
           "was_down": "Fuori servizio per {duration}", "test_title": "Test di LuNetka",
           "test_body": "Gli avvisi di {title} funzionano.",
           "summary_title": "Riepilogo settimanale: {title}", "summary_body": "Disponibilità {availability} % (settimana prima {prev} %) · interruzioni: {outages} (settimana prima {prev_outages})",
           "summary_worst": "Più interruzioni: {names}", "summary_none": "Nessuna interruzione questa settimana."},
    "hu": {"down": "{name} nem elérhető", "down_many": "{count} eszköz nem elérhető",
           "up": "{name} újra elérhető", "up_many": "{count} eszköz újra elérhető",
           "reboot": "{name} újraindult", "reboot_many": "{count} eszköz újraindult",
           "integration_unreachable": "{name} nem válaszol",
           "integration_unauthorized": "{name} elutasította a hozzáférési adatokat",
           "integration_up": "{name} újra válaszol",
           "not_watched": "Nem figyelt eszközök: {count} ({names})",
           "unwatched": "{name} figyelése szünetel",
           "unwatched_many": "{count} eszköz figyelése szünetel",
           "entity_missing": "A Home Assistantban nincs {entity} entitás",
           "was_up": "Üzemidő előtte: {duration}",
           "was_down": "Kiesés időtartama: {duration}", "test_title": "LuNetka teszt",
           "test_body": "A(z) {title} értesítései működnek.",
           "summary_title": "Heti összefoglaló: {title}", "summary_body": "Rendelkezésre állás {availability} % (előző héten {prev} %) · kiesések: {outages} (előző héten {prev_outages})",
           "summary_worst": "A legtöbb kiesés: {names}", "summary_none": "Ezen a héten nem volt kiesés."},
    "nb": {"down": "{name} er nede", "down_many": "{count} enheter er nede",
           "up": "{name} er oppe igjen", "up_many": "{count} enheter er oppe igjen",
           "reboot": "{name} har startet på nytt", "reboot_many": "{count} enheter har startet på nytt",
           "integration_unreachable": "{name} svarer ikke",
           "integration_unauthorized": "{name} avviste påloggingen",
           "integration_up": "{name} svarer igjen",
           "not_watched": "Enheter som ikke overvåkes: {count} ({names})",
           "unwatched": "{name} overvåkes ikke",
           "unwatched_many": "{count} enheter overvåkes ikke",
           "entity_missing": "Home Assistant har ingen entitet {entity}",
           "was_up": "Oppetid før: {duration}",
           "was_down": "Nede i {duration}", "test_title": "LuNetka-test",
           "test_body": "Varsler fra {title} virker.",
           "summary_title": "Ukesammendrag: {title}", "summary_body": "Tilgjengelighet {availability} % (uken før {prev} %) · utfall: {outages} (uken før {prev_outages})",
           "summary_worst": "Flest utfall: {names}", "summary_none": "Ingen utfall denne uken."},
    "pl": {"down": "{name} nie działa", "down_many": "Nie działa urządzeń: {count}",
           "up": "{name} znów działa", "up_many": "Znów działa urządzeń: {count}",
           "reboot": "Restart: {name}", "reboot_many": "Ponownie uruchomione urządzenia: {count}",
           "integration_unreachable": "{name} nie odpowiada",
           "integration_unauthorized": "{name}: dane dostępowe odrzucone",
           "integration_up": "{name} znów odpowiada",
           "not_watched": "Niemonitorowane urządzenia: {count} ({names})",
           "unwatched": "{name}: brak monitorowania",
           "unwatched_many": "Niemonitorowane urządzenia: {count}",
           "entity_missing": "Home Assistant nie ma encji {entity}",
           "was_up": "Czas działania przedtem: {duration}",
           "was_down": "Awaria trwała {duration}", "test_title": "LuNetka – test",
           "test_body": "Powiadomienia z sieci {title} działają.",
           "summary_title": "Podsumowanie tygodnia: {title}", "summary_body": "Dostępność {availability} % (tydzień wcześniej {prev} %) · awarie: {outages} (tydzień wcześniej {prev_outages})",
           "summary_worst": "Najwięcej awarii: {names}", "summary_none": "W tym tygodniu bez awarii."},
    "fi": {"down": "{name} ei vastaa", "down_many": "{count} laitetta ei vastaa",
           "up": "{name} on taas verkossa", "up_many": "{count} laitetta on taas verkossa",
           "reboot": "{name} käynnistyi uudelleen", "reboot_many": "{count} laitetta käynnistyi uudelleen",
           "integration_unreachable": "{name} ei vastaa",
           "integration_unauthorized": "{name} hylkäsi tunnistetiedot",
           "integration_up": "{name} vastaa taas",
           "not_watched": "Laitteet ilman valvontaa: {count} ({names})",
           "unwatched": "{name} ei ole valvonnassa",
           "unwatched_many": "{count} laitetta ei ole valvonnassa",
           "entity_missing": "Home Assistantissa ei ole entiteettiä {entity}",
           "was_up": "Käyntiaika ennen: {duration}",
           "was_down": "Katko kesti {duration}", "test_title": "LuNetka-testi",
           "test_body": "Verkon {title} hälytykset toimivat.",
           "summary_title": "Viikkokooste: {title}", "summary_body": "Saatavuus {availability} % (edellinen viikko {prev} %) · katkot: {outages} (edellinen viikko {prev_outages})",
           "summary_worst": "Eniten katkoja: {names}", "summary_none": "Ei katkoja tällä viikolla."},
    "ja": {"down": "{name} が停止しています", "down_many": "{count} 台のデバイスが停止しています",
           "up": "{name} が復旧しました", "up_many": "{count} 台のデバイスが復旧しました",
           "reboot": "{name} が再起動しました", "reboot_many": "{count} 台のデバイスが再起動しました",
           "integration_unreachable": "{name} が応答しません",
           "integration_unauthorized": "{name} が認証情報を拒否しました",
           "integration_up": "{name} が再び応答しています",
           "not_watched": "監視できていないデバイス: {count} 台（{names}）",
           "unwatched": "{name} を監視できていません",
           "unwatched_many": "{count} 台のデバイスを監視できていません",
           "entity_missing": "Home Assistant にエンティティ {entity} がありません",
           "was_up": "再起動前の稼働時間: {duration}",
           "was_down": "停止時間: {duration}", "test_title": "LuNetka テスト",
           "test_body": "{title} からの通知は正常です。",
           "summary_title": "週間サマリー: {title}", "summary_body": "稼働率 {availability} %（前週 {prev} %）· 停止: {outages} 回（前週 {prev_outages} 回）",
           "summary_worst": "停止が多い機器: {names}", "summary_none": "今週は停止がありませんでした。"},
    "zh": {"down": "{name} 已离线", "down_many": "{count} 台设备已离线",
           "up": "{name} 已恢复在线", "up_many": "{count} 台设备已恢复在线",
           "reboot": "{name} 已重启", "reboot_many": "{count} 台设备已重启",
           "integration_unreachable": "{name} 没有响应",
           "integration_unauthorized": "{name} 拒绝了访问凭据",
           "integration_up": "{name} 已恢复响应",
           "not_watched": "未受监控的设备：{count} 台（{names}）",
           "unwatched": "{name} 未受监控",
           "unwatched_many": "{count} 台设备未受监控",
           "entity_missing": "Home Assistant 中没有实体 {entity}",
           "was_up": "重启前已运行：{duration}",
           "was_down": "离线时长：{duration}", "test_title": "LuNetka 测试",
           "test_body": "来自 {title} 的通知工作正常。",
           "summary_title": "每周摘要：{title}", "summary_body": "可用率 {availability} %（上周 {prev} %）· 中断：{outages} 次（上周 {prev_outages} 次）",
           "summary_worst": "中断最多：{names}", "summary_none": "本周没有中断。"},
    "nl": {"down": "{name} is uitgevallen",
           "down_many": "{count} apparaten zijn uitgevallen",
           "up": "{name} is weer online",
           "up_many": "{count} apparaten zijn weer online",
           "reboot": "{name} is herstart",
           "reboot_many": "{count} apparaten zijn herstart",
           "integration_unreachable": "{name} reageert niet",
           "integration_unauthorized": "{name} heeft de inloggegevens geweigerd",
           "integration_up": "{name} reageert weer",
           "not_watched": "Niet-bewaakte apparaten: {count} ({names})",
           "unwatched": "{name} wordt niet bewaakt",
           "unwatched_many": "{count} apparaten worden niet bewaakt",
           "entity_missing": "Home Assistant heeft geen entiteit {entity}",
           "was_up": "Draaide {duration}",
           "was_down": "{duration} uitgevallen",
           "test_title": "Test van LuNetka",
           "test_body": "Meldingen van {title} werken.",
           "summary_title": "Wekelijkse samenvatting: {title}",
           "summary_body": "Beschikbaarheid {availability} % (week ervoor {prev} %) · storingen: {outages} (week ervoor {prev_outages})",
           "summary_worst": "Meeste storingen: {names}",
           "summary_none": "Geen storingen deze week."},
    "pt": {"down": "{name} está fora do ar",
           "down_many": "{count} dispositivos estão fora do ar",
           "up": "{name} está online de novo",
           "up_many": "{count} dispositivos estão online de novo",
           "reboot": "{name} reiniciou",
           "reboot_many": "{count} dispositivos reiniciaram",
           "integration_unreachable": "{name} não está respondendo",
           "integration_unauthorized": "{name} rejeitou as credenciais",
           "integration_up": "{name} voltou a responder",
           "not_watched": "Dispositivos sem monitoramento: {count} ({names})",
           "unwatched": "{name} está sem monitoramento",
           "unwatched_many": "{count} dispositivos estão sem monitoramento",
           "entity_missing": "O Home Assistant não tem a entidade {entity}",
           "was_up": "Tempo em execução antes de reiniciar: {duration}",
           "was_down": "Fora do ar por {duration}",
           "test_title": "Teste de LuNetka",
           "test_body": "Os alertas de {title} funcionam.",
           "summary_title": "Resumo semanal: {title}",
           "summary_body": "Disponibilidade {availability} % (semana anterior {prev} %) · quedas: {outages} (semana anterior {prev_outages})",
           "summary_worst": "Mais quedas: {names}",
           "summary_none": "Nenhuma queda nesta semana."},
    "ko": {"down": "{name} 다운됨",
           "down_many": "기기 {count}개 다운됨",
           "up": "{name} 다시 온라인",
           "up_many": "기기 {count}개 다시 온라인",
           "reboot": "{name} 재시작됨",
           "reboot_many": "기기 {count}개 재시작됨",
           "integration_unreachable": "{name} 응답 없음",
           "integration_unauthorized": "{name}에서 인증 정보를 거부함",
           "integration_up": "{name} 다시 응답함",
           "not_watched": "모니터링되지 않는 기기: {count}개 ({names})",
           "unwatched": "{name} 모니터링되지 않음",
           "unwatched_many": "기기 {count}개 모니터링되지 않음",
           "entity_missing": "Home Assistant에 엔티티 {entity} 없음",
           "was_up": "재시작 전 가동 시간: {duration}",
           "was_down": "다운 시간: {duration}",
           "test_title": "LuNetka 테스트",
           "test_body": "{title}의 알림이 정상적으로 작동합니다.",
           "summary_title": "주간 요약: {title}",
           "summary_body": "가용성 {availability} % (전주 {prev} %) · 장애: {outages}회 (전주 {prev_outages}회)",
           "summary_worst": "장애가 가장 많은 기기: {names}",
           "summary_none": "이번 주에는 장애가 없었습니다."},
    "zh-TW": {"down": "{name} 離線了",
              "down_many": "{count} 台裝置離線了",
              "up": "{name} 恢復上線",
              "up_many": "{count} 台裝置恢復上線",
              "reboot": "{name} 重新啟動了",
              "reboot_many": "{count} 台裝置重新啟動了",
              "integration_unreachable": "{name} 沒有回應",
              "integration_unauthorized": "{name} 拒絕了登入資訊",
              "integration_up": "{name} 恢復回應",
              "not_watched": "未受監控的裝置：{count} 台（{names}）",
              "unwatched": "{name} 未受監控",
              "unwatched_many": "{count} 台裝置未受監控",
              "entity_missing": "Home Assistant 中沒有實體 {entity}",
              "was_up": "重新啟動前已運作 {duration}",
              "was_down": "離線了 {duration}",
              "test_title": "LuNetka 測試",
              "test_body": "來自 {title} 的通知運作正常。",
              "summary_title": "每週摘要：{title}",
              "summary_body": "可用率 {availability} %（前一週 {prev} %）· 斷線：{outages} 次（前一週 {prev_outages} 次）",
              "summary_worst": "斷線最多：{names}",
              "summary_none": "這一週沒有斷線。"},
}


NODE_KINDS = ("down", "up", "reboot", "unwatched")
INTEGRATION_KINDS = ("integration_down", "integration_up")
INTEGRATION_NAMES = {"home_assistant": "Home Assistant", "truenas": "TrueNAS", "pangolin": "Pangolin"}  # product names, never translated
INTEGRATION_FAILED = ("integration_unreachable", "integration_unauthorized")
NAMES_MAX = 10  # device names listed in an integration's message


def format_duration(seconds: float) -> str:
    """Compact, language-neutral duration: 45 s, 12 min, 3 h 5 min, 2 d 4 h."""
    s = max(0, int(round(seconds)))
    if s < 60:
        return f"{s} s"
    m = s // 60
    if m < 60:
        return f"{m} min"
    h, m = divmod(m, 60)
    if h < 24:
        return f"{h} h {m} min" if m else f"{h} h"
    d, h = divmod(h, 24)
    return f"{d} d {h} h" if h else f"{d} d"


@dataclass
class Event:
    kind: str                 # "down" | "up" | "reboot" | "unwatched" | "integration_down" | "integration_up"
    node: str | None          # node id; None for an integration
    name: str
    site: str | None
    status: dict
    duration_s: float | None = None   # for "up": how long it was down
    previous_uptime_s: float | None = None  # for "reboot": how long it had been running
    rebooted_at: float | None = None        # for "reboot": when it booted (Unix seconds)
    integration: str | None = None          # for "integration_*": home_assistant | truenas | pangolin
    devices: list["Event"] = field(default_factory=list)  # for "integration_*": the devices behind it


@dataclass
class Message:
    event: str                # an Event kind | "test" | "weekly_summary"
    title: str
    body: str
    language: str
    network: str
    events: list[Event] = field(default_factory=list)
    extra: dict = field(default_factory=dict)   # more webhook fields (the weekly summary's facts)

    def webhook_payload(self) -> dict:
        return {**self.extra,
            "source": "lunetka", "event": self.event, "title": self.title, "message": self.body,
            "language": self.language, "network": self.network, "time": int(time.time()),
            "nodes": [{"id": e.node, "name": e.name, "site": e.site, "state": e.status.get("state"),
                       "reason": e.status.get("reason"), "params": e.status.get("params") or {},
                       "duration_s": e.duration_s,
                       **({"rebooted_at": e.rebooted_at, "previous_uptime_s": e.previous_uptime_s}
                          if e.kind == "reboot" else {})} for e in self.events],
        }


def message_language(cfg: Config) -> str:
    lang = cfg.alerts.language or cfg.language
    return lang if lang in TEXTS else "en"


def render(cfg: Config, kind: str, events: list[Event]) -> Message:
    """One message for all `kind` events of a poll cycle."""
    lang = message_language(cfg)
    tx = TEXTS[lang]
    sites = {s.id: s.name for s in cfg.sites}
    if kind in INTEGRATION_KINDS:  # one integration per message
        e = events[0]
        reason = e.status.get("reason")
        title = tx["integration_up" if kind == "integration_up" else reason].format(name=e.name)
        if kind == "integration_up":
            body = tx["was_down"].format(duration=format_duration(e.duration_s or 0))
        else:
            names = ", ".join(d.name for d in e.devices[:NAMES_MAX]) + (", …" if len(e.devices) > NAMES_MAX else "")
            body = tx["not_watched"].format(count=len(e.devices), names=names)
        return Message(kind, title, body, lang, cfg.title, e.devices, {"integration": {
            "id": e.integration, "reason": reason, "duration_s": e.duration_s}})
    if len(events) == 1:
        e = events[0]
        title = tx[kind].format(name=e.name)
        parts = [sites.get(e.site or "", "")]
        if kind == "up" and e.duration_s is not None:
            parts.append(tx["was_down"].format(duration=format_duration(e.duration_s)))
        if kind == "reboot" and e.previous_uptime_s is not None:
            parts.append(tx["was_up"].format(duration=format_duration(e.previous_uptime_s)))
        if kind == "unwatched":
            parts.append(tx["entity_missing"].format(entity=(e.status.get("params") or {}).get("entity", "")))
        body = " · ".join(p for p in parts if p) or e.name
    else:
        title = tx[f"{kind}_many"].format(count=len(events))
        body = ", ".join(e.name for e in events)
    return Message(kind, title, body, lang, cfg.title, events)


def render_test(cfg: Config) -> Message:
    lang = message_language(cfg)
    tx = TEXTS[lang]
    return Message("test", tx["test_title"], tx["test_body"].format(title=cfg.title), lang, cfg.title)


# ------------------------------------------------------------------ state machine
def _signature(n: Node) -> str:
    """What decides a device's state; when it changes, the history no longer applies."""
    return json.dumps([n.monitor.model_dump(mode="json") if n.monitor else None,
                       n.address, n.tailscale], sort_keys=True)


@dataclass
class _Track:
    sig: str
    fails: int = 0
    down: bool = False        # counted as down (N failures, or down at baseline)
    announced: bool = False   # a "down" message went out, so "back" will too
    since: float | None = None
    missing: int = 0          # checks in a row that found no such entity
    told: bool = False        # "unwatched" went out (or it was so at baseline)


@dataclass
class _Service:
    """One integration: how long none of its checks has got an answer."""
    reason: str | None = None     # of the running failure
    fails: int = 0                # cycles in a row with that reason
    since: float | None = None
    announced: str | None = None  # the reason that was reported


def _answered(st: dict) -> bool:
    """Did the integration itself answer this check? A device that is "down" because its
    integration is silent (a TrueNAS that is off) is not an answer. `raw_reason`: what the
    check said before absence.py made "not in the network" of it (a phone that is out)."""
    if st.get("raw_reason") == "entity_state" or st.get("reason") == "entity_not_found":
        return True
    return st.get("state") in ("online", "down") and st.get("reason") != "integration_unreachable"


class Tracker:
    """`log_all=True` is the network change log's tracker (backend/netlog.py): the same
    debounce (`alerts.failures`), but every monitored device and every kind of event,
    whatever `alerts.exclude`, `alerts.recovery` and `alerts.reboot` say."""

    def __init__(self, log_all: bool = False):
        self.tracks: dict[str, _Track] = {}
        self.services: dict[str, _Service] = {}
        self.log_all = log_all

    def update(self, cfg: Config, status: dict[str, dict], now: float | None = None,
               away: set[str] = frozenset(), hosts: dict[str, str] | None = None,
               sending: bool = True) -> list[Event]:
        """`away`: integrations out of reach from here; `hosts`: {integration: node id of
        the device it runs on} (backend/presence.py). `sending` False: the events go
        nowhere (no channel is set), so nothing counts as announced: an outage that began
        then is like one found at the start, and its end is not reported either."""
        now = time.time() if now is None else now
        a = cfg.alerts
        exclude = set() if self.log_all else set(a.exclude)
        recovery = self.log_all or a.recovery
        want_reboot = self.log_all or a.reboot
        events: list[Event] = []
        seen: set[str] = set()
        for n in cfg.nodes:
            if n.monitor is None or n.id in exclude or n.id not in status:
                continue
            seen.add(n.id)
            st = status[n.id]
            state = st.get("state")
            sig = _signature(n)
            tr = self.tracks.get(n.id)
            if tr is None or tr.sig != sig:
                # baseline: remember the state, say nothing
                down = state == "down"
                self.tracks[n.id] = _Track(sig, fails=a.failures if down else 0, down=down,
                                           since=now if down else None,
                                           told=st.get("reason") == "entity_not_found")
                continue
            if st.get("reason") == "entity_not_found":
                tr.missing += 1
                if tr.missing >= a.failures and not tr.told:
                    tr.told = True
                    events.append(Event("unwatched", n.id, n.name, cfg.site_of(n.id), st))
            elif state in ("online", "down"):
                tr.missing, tr.told = 0, False
            if state == "online":
                if tr.down and tr.announced and recovery:
                    events.append(Event("up", n.id, n.name, cfg.site_of(n.id), st,
                                        now - tr.since if tr.since is not None else None))
                tr.fails, tr.down, tr.announced, tr.since = 0, False, False, None
            elif state == "down":
                tr.fails += 1
                if tr.since is None:
                    tr.since = now
                if not tr.down and tr.fails >= a.failures:
                    tr.down, tr.announced = True, sending
                    events.append(Event("down", n.id, n.name, cfg.site_of(n.id), st))
            # "unknown" (or anything else): no information, keep the counters
            reboot = st.get("reboot")
            if reboot and want_reboot:  # reboots.py: uptime dropped without an announced outage
                events.append(Event("reboot", n.id, n.name, cfg.site_of(n.id), st,
                                    previous_uptime_s=reboot.get("previous_uptime"),
                                    rebooted_at=reboot.get("at")))
        for gone in set(self.tracks) - seen:
            del self.tracks[gone]
        for service in INTEGRATION_NAMES:
            event = self._service(service, cfg, status, now, exclude, recovery, away, hosts or {}, sending)
            if event:
                events.append(event)
        return events

    def _service(self, service: str, cfg: Config, status: dict[str, dict], now: float, exclude: set[str],
                 recovery: bool, away: set[str], hosts: dict[str, str], sending: bool = True) -> Event | None:
        nodes = [n for n in cfg.nodes if n.monitor and n.monitor.type == service
                 and n.id not in exclude and n.id in status]
        states = [status[n.id] for n in nodes]
        failed = [st for st in states if st.get("state") == "unknown" and st.get("reason") in INTEGRATION_FAILED]
        if not nodes or all(st.get("reason") == "integration_not_configured" for st in states):
            self.services.pop(service, None)
            return None
        sv = self.services.setdefault(service, _Service())

        def event(kind: str, reason: str | None) -> Event:
            st = {"state": "unknown" if kind == "integration_down" else "online", "reason": reason, "params": {}}
            return Event(kind, None, INTEGRATION_NAMES[service], None, st,
                         duration_s=now - sv.since if kind == "integration_up" and sv.since is not None else None,
                         integration=service,
                         devices=[Event(kind, n.id, n.name, cfg.site_of(n.id), status[n.id]) for n in nodes])

        if any(_answered(st) for st in states):
            out = event("integration_up", None) if sv.announced and recovery else None
            self.services[service] = _Service()
            return out
        if not failed:
            return None  # e.g. an error of the check itself: no information
        reason = next((r for r in reversed(INTEGRATION_FAILED) if any(st["reason"] == r for st in failed)))
        if reason == "integration_unreachable" and (service in away or self._reported(hosts.get(service), status)):
            sv.fails = 0
            if not sv.announced:
                sv.since = None
            return None
        if reason != sv.reason:
            sv.reason, sv.fails = reason, 0
        sv.fails += 1
        if sv.since is None:
            sv.since = now
        if sv.fails < cfg.alerts.failures or sv.announced == reason:
            return None
        if sending:
            sv.announced = reason
        return event("integration_down", reason)

    def _reported(self, node: str | None, status: dict[str, dict]) -> bool:
        """Is this device down, with a message about it sent or on its way?"""
        tr = self.tracks.get(node or "")
        return bool(tr and (status.get(node) or {}).get("state") == "down" and (tr.announced or not tr.down))


# ------------------------------------------------------------------ channels
def _ntfy_target(url: str) -> tuple[str, str] | None:
    """https://ntfy.sh/my-topic → ("https://ntfy.sh", "my-topic")."""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    p = urlsplit(url)
    path = p.path.rstrip("/")
    if not p.netloc or "/" not in path or not path.rsplit("/", 1)[1]:
        return None
    base, topic = path.rsplit("/", 1)
    return urlunsplit((p.scheme, p.netloc, base or "/", "", "")), topic


def channel_ready(channel: str, cfg: Config, s: Secrets) -> bool:
    c = s.alerts.get(channel) or {}
    if channel == "ntfy":
        return bool(c.get("url") and _ntfy_target(c["url"]))
    if channel == "telegram":
        return bool(c.get("bot_token") and c.get("chat_id"))
    if channel == "home_assistant":
        return bool(s.ha_url and s.ha_token and cfg.alerts.ha_service)
    if channel == "webhook":
        return bool(c.get("url"))
    return False


async def _post(client: httpx.AsyncClient, url: str, **kw) -> dict:
    start = time.perf_counter()
    try:
        r = await client.post(url, timeout=10, **kw)
    except Exception:
        return result("down", "alert_unreachable")
    lat = round((time.perf_counter() - start) * 1000, 1)
    if r.status_code in (401, 403):
        return result("down", "alert_unauthorized", lat)
    if r.status_code >= 300:
        return result("down", "alert_rejected", lat, status=r.status_code)
    return result("online", "alert_sent", lat)


async def send(channel: str, msg: Message, cfg: Config, s: Secrets, client: httpx.AsyncClient) -> dict:
    """Deliver one message to one channel; returns a status-like result (codes only)."""
    if not channel_ready(channel, cfg, s):
        return result("unknown", "alert_not_configured")
    c = s.alerts.get(channel) or {}
    if channel == "ntfy":
        base, topic = _ntfy_target(c["url"])  # type: ignore[misc]
        payload: dict[str, Any] = {"topic": topic, "title": msg.title, "message": msg.body,
                                   "tags": {"down": ["red_circle"], "up": ["green_circle"],
                                            "reboot": ["arrows_counterclockwise"],
                                            "unwatched": ["warning"], "integration_down": ["red_circle"],
                                            "integration_up": ["green_circle"],
                                            "weekly_summary": ["bar_chart"]}.get(msg.event, ["bell"]),
                                   "priority": 4 if msg.event in ("down", "integration_down") else 3}
        headers = {"Authorization": f"Bearer {c['token']}"} if c.get("token") else {}
        return await _post(client, base, json=payload, headers=headers)
    if channel == "telegram":
        return await _post(client, f"https://api.telegram.org/bot{c['bot_token']}/sendMessage",
                           json={"chat_id": c["chat_id"], "text": f"{msg.title}\n{msg.body}"})
    if channel == "home_assistant":
        service = cfg.alerts.ha_service.removeprefix("notify.")  # type: ignore[union-attr]
        return await _post(client, f"{s.ha_url.rstrip('/')}/api/services/notify/{service}",  # type: ignore[union-attr]
                           json={"title": msg.title, "message": msg.body},
                           headers={"Authorization": f"Bearer {s.ha_token}"})
    return await _post(client, c["url"], json=msg.webhook_payload())  # webhook


def _client(verify_tls: bool) -> httpx.AsyncClient:
    return httpx.AsyncClient(verify=verify_tls)


class Alerts:
    """Runtime glue: feed it every poll cycle (`observe`); it sends in the background."""

    def __init__(self, store: Store, client_factory: Callable[[bool], httpx.AsyncClient] = _client):
        self.store = store
        self.tracker = Tracker()
        self.client_factory = client_factory
        self.last: dict[str, dict] = {}       # channel → result of the latest delivery
        self._tasks: set[asyncio.Task] = set()

    async def observe(self, cfg: Config, status: dict[str, dict], away: set[str] = frozenset(),
                      hosts: dict[str, str] | None = None) -> None:
        try:
            # with no channel the events are dropped: the tracker must not remember them as told
            events = self.tracker.update(cfg, status, away=away, hosts=hosts, sending=bool(cfg.alerts.channels))
            if not events or not cfg.alerts.channels:
                return
            msgs = [render(cfg, kind, [e for e in events if e.kind == kind]) for kind in NODE_KINDS
                    if any(e.kind == kind for e in events)]
            msgs += [render(cfg, e.kind, [e]) for e in events if e.kind in INTEGRATION_KINDS]
            task = asyncio.create_task(self._deliver(cfg, msgs))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        except Exception:  # alerts must never break the poll loop
            log.exception("alert evaluation failed")

    async def deliver(self, cfg: Config, msgs: list[Message]) -> dict[str, dict]:
        """Send now and wait (the weekly summary): {channel: result of the last message}."""
        await self._deliver(cfg, msgs)
        return {ch: self.last.get(ch) for ch in cfg.alerts.channels}

    async def _deliver(self, cfg: Config, msgs: list[Message]) -> None:
        secrets = self.store.load_secrets()
        async with self.client_factory(cfg.alerts.verify_tls) as client:
            for msg in msgs:
                results = await asyncio.gather(*(send(ch, msg, cfg, secrets, client) for ch in cfg.alerts.channels),
                                               return_exceptions=True)
                for ch, res in zip(cfg.alerts.channels, results):
                    if isinstance(res, BaseException):
                        res = result("down", "alert_unreachable")
                    self.last[ch] = res
                    if res["state"] != "online":
                        log.warning("alert via %s failed: %s %s", ch, res["reason"], res["params"])

    async def drain(self) -> None:
        """Wait for messages still being sent (tests, shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def test(self, cfg: Config, channel: str, secrets: Secrets) -> dict:
        """The Settings "Send test" button: one test message to one channel, right now."""
        if channel not in ALERT_CHANNELS:
            return result("unknown", "alert_not_configured")
        async with self.client_factory(cfg.alerts.verify_tls) as client:
            return await send(channel, render_test(cfg), cfg, secrets, client)
