// Open-port scan results (backend/portscan.py): pure helpers for the drawer.

/** App codes from the backend → product names (the same in every language). */
export const APP_NAMES = {
  home_assistant: 'Home Assistant', proxmox_backup: 'Proxmox Backup Server', proxmox: 'Proxmox VE',
  truenas: 'TrueNAS', synology: 'Synology DSM', qnap: 'QNAP', unraid: 'Unraid', openmediavault: 'openmediavault',
  plex: 'Plex', jellyfin: 'Jellyfin', emby: 'Emby', pihole: 'Pi-hole', adguard: 'AdGuard Home',
  portainer: 'Portainer', unifi: 'UniFi', omada: 'Omada', mikrotik: 'MikroTik RouterOS', opnsense: 'OPNsense',
  pfsense: 'pfSense', openwrt: 'OpenWrt', fritzbox: 'FRITZ!Box', asuswrt: 'ASUS router', grafana: 'Grafana',
  prometheus: 'Prometheus', node_red: 'Node-RED', esphome: 'ESPHome', zigbee2mqtt: 'Zigbee2MQTT',
  frigate: 'Frigate', octoprint: 'OctoPrint', nextcloud: 'Nextcloud', immich: 'Immich', vaultwarden: 'Vaultwarden',
  uptime_kuma: 'Uptime Kuma', nginx_proxy_manager: 'Nginx Proxy Manager', traefik: 'Traefik', cockpit: 'Cockpit',
  webmin: 'Webmin', syncthing: 'Syncthing', qbittorrent: 'qBittorrent', transmission: 'Transmission',
  tplink: 'TP-Link', sonarr: 'Sonarr', radarr: 'Radarr', prowlarr: 'Prowlarr', lidarr: 'Lidarr', cups: 'CUPS', lunetka: 'LuNetka',
  tailscale: 'Tailscale', go2rtc: 'go2rtc',
};

export const appName = (code) => (code ? APP_NAMES[code] || code : '');

const hostPart = (host) => (String(host).includes(':') ? `[${host}]` : host);

/** Link to a web UI found on the port, or null. `host`: the node's address
 *  (a name like nas.local fits the certificate better than the IP). */
export function portUrl(host, p) {
  // a server error or "not found" (UPnP on 1900) is not a UI to open
  if (!host || !p?.http || p.http.status >= 500 || p.http.status === 404) return null;
  const scheme = p.http.scheme || 'http';
  const dflt = (scheme === 'http' && p.port === 80) || (scheme === 'https' && p.port === 443);
  return `${scheme}://${hostPart(host)}${dflt ? '' : `:${p.port}`}/`;
}

/** A check that watches this service: HTTP for web UIs, a TCP port check otherwise.
 *  A login page (401/403) still means the service is up; a self-signed
 *  certificate would always fail verification. */
export function monitorFor(host, p) {
  const url = portUrl(host, p);
  if (url) {
    const status = p.http.status || 200;
    return {
      type: 'http', url, timeout: 5, max_status: status >= 400 && status < 500 ? 500 : 400,
      verify_tls: !(p.tls && (p.tls.self_signed || !(p.tls.days_left > 0))),
    };
  }
  return { type: 'ping', target: '', port: p.port, timeout: 2 };
}

/** Short lines describing what listens on the port. */
export function portLines(p) {
  const h = p.http || {};
  const lines = [];
  if (h.title) lines.push(h.title);
  if (h.realm && h.realm !== h.title) lines.push(h.realm);
  if (h.server) lines.push(h.server);
  if (p.banner) lines.push(p.banner);
  if (h.status && (h.status >= 300 || !h.title)) lines.push(`HTTP ${h.status}${h.location ? ` → ${h.location}` : ''}`);
  return lines;
}

/** 'expired' | 'soon' (under 30 days) | null */
export function certWarning(tls) {
  if (!tls || tls.days_left == null) return null;
  if (tls.days_left < 0) return 'expired';
  return tls.days_left < 30 ? 'soon' : null;
}

/** Progress 0–100 of a running scan (both phases together: scan 90 %, identify 10 %). */
export function progress(job) {
  if (!job || job.state !== 'running' || !job.total) return 0;
  const part = job.done / job.total;
  return Math.round(job.phase === 'identify' ? 90 + part * 10 : part * 90);
}
