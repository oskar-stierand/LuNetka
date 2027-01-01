// The setup wizard collects plain answers; buildConfig() turns them into a
// version-2 config (see backend/schema.py). Pure functions — tested with
// `npm test` (node --test).
import { key, uniqueId } from './ids.js';
import { canMesh } from './links.js';

export const INTERNET_KINDS = ['fiber', 'cable', 'dsl', 'mobile', 'satellite', 'other'];
export const DEVICE_TYPES = ['nas', 'server', 'pi', 'desktop', 'laptop', 'phone', 'tv', 'streamer', 'speaker', 'printer', 'appliance', 'vm', 'container', 'hub', 'ap', 'switch', 'router', 'other'];
// run all the time unless the device says otherwise (ALWAYS_ON_TYPES in backend/schema.py)
export const ALWAYS_ON_TYPES = ['modem5g', 'router', 'switch', 'ap', 'hub', 'nas', 'server', 'pi', 'vm', 'container', 'pangolin'];
// their address changes (DHCP) unless the device says otherwise (DYNAMIC_IP_TYPES in backend/schema.py)
export const DYNAMIC_IP_TYPES = ['phone', 'laptop'];
// they leave the network unless the device says otherwise (LEAVING_TYPES in backend/schema.py)
export const LEAVING_TYPES = ['phone', 'laptop'];

export function newDevice(via = 'router') {
  return { key: key(), name: '', type: 'server', address: '', via, link: via === 'ap' ? 'wifi' : 'cable' };
}

export function newSite(name = '') {
  return {
    key: key(),
    name,
    internet: { kind: 'fiber', provider: '', speed: '' },
    router: { name: '', address: '' },
    switch: { enabled: false, name: '', address: '' },
    ap: { enabled: false, name: '', address: '' }, // + mesh, link ('wifi' | 'cable') of a mesh node
    devices: [],
  };
}

export function newAnswers({ language = 'en', siteName = '' } = {}) {
  return {
    title: '',
    language,
    sites: [newSite(siteName)],
    tailscale: { enabled: false, devices: [] },
  };
}

const clean = (s) => String(s ?? '').trim();
const joinMeta = (...parts) => parts.map(clean).filter(Boolean).join(' · ') || undefined;
const drop = (o) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined && v !== ''));

/**
 * @param answers  wizard state (newAnswers shape)
 * @param labels   translated defaults: {network, internet, router, switch, ap, tailscale,
 *                 internetKind: {fiber: 'Fiber', ...}}
 */
export function buildConfig(answers, labels) {
  const siteIds = new Set();
  const nodeIds = new Set();
  const nodes = [];
  const sites = [];
  const pingIf = (address) => (clean(address) ? { type: 'ping' } : undefined);
  // from a scan: the device answered UniFi discovery, so it gets the UniFi check
  const checkOf = (x) => (x.unifi && clean(x.address) ? { type: 'unifi' } : pingIf(x.address));
  // paired with a tailnet device in the Tailscale step (only kept when Tailscale is on)
  const ts = (x) => (answers.tailscale.enabled && clean(x.tailscale)) || undefined;

  for (const s of answers.sites) {
    const siteName = clean(s.name) || labels.site;
    const site = uniqueId(siteName, siteIds, 'site');
    sites.push({ id: site, name: siteName });

    const net = uniqueId(`${site}-internet`, nodeIds);
    nodes.push(drop({
      id: net, type: 'internet', name: labels.internet, site,
      meta: joinMeta(labels.internetKind[s.internet.kind], s.internet.provider, s.internet.speed),
    }));

    const router = uniqueId(`${site}-router`, nodeIds);
    nodes.push(drop({
      id: router, type: 'router', name: clean(s.router.name) || labels.router, parent: net,
      link: drop({ kind: 'internet', label: clean(s.internet.speed) || undefined }),
      address: clean(s.router.address) || undefined, hub: true, monitor: pingIf(s.router.address),
      tailscale: ts(s.router),
    }));

    let sw = null;
    if (s.switch.enabled) {
      sw = uniqueId(`${site}-switch`, nodeIds);
      nodes.push(drop({
        id: sw, type: 'switch', name: clean(s.switch.name) || labels.switch, parent: router,
        link: { kind: 'cable' }, address: clean(s.switch.address) || undefined,
        hub: true, monitor: checkOf(s.switch), tailscale: ts(s.switch),
      }));
    }

    let ap = null;
    if (s.ap.enabled) {
      ap = uniqueId(`${site}-ap`, nodeIds);
      nodes.push(drop({
        id: ap, type: 'ap', name: clean(s.ap.name) || labels.ap,
        parent: s.ap.mesh && s.ap.link !== 'cable' ? router : sw || router, // a switch has no Wi-Fi
        link: s.ap.mesh ? { kind: s.ap.link === 'cable' ? 'cable' : 'wifi', mesh: true } : { kind: 'cable' }, address: clean(s.ap.address) || undefined, monitor: checkOf(s.ap),
        tailscale: ts(s.ap),
      }));
    }

    const parentFor = { router, switch: sw || router, ap: ap || sw || router };
    for (const d of s.devices) {
      // a row with an address and no name is still a device: it is called by its address
      const name = clean(d.name) || clean(d.address);
      if (!name) continue; // empty rows are ignored
      const mesh = !!d.mesh && canMesh(d.type, { kind: d.link });
      nodes.push(drop({
        id: uniqueId(name, nodeIds, 'device'), type: d.type || 'other', name,
        parent: (mesh && d.link === 'wifi' && d.via === 'switch' ? null : parentFor[d.via]) || router,
        link: { kind: d.link === 'wifi' ? 'wifi' : 'cable', ...(mesh ? { mesh: true } : {}) },
        address: clean(d.address) || undefined,
        // from a scan: a TCP port for devices that do not answer ping, or no check at all
        monitor: d.noCheck ? undefined : d.port && clean(d.address) ? { type: 'ping', port: d.port } : checkOf(d),
        tailscale: ts(d),
      }));
    }
  }

  if (answers.tailscale.enabled) {
    const site = uniqueId('tailscale', siteIds);
    sites.push({ id: site, name: labels.tailscale, position: 'bottom' });
    const tailnet = uniqueId('tailnet', nodeIds);
    nodes.push({ id: tailnet, type: 'tailscale', name: labels.tailscale, site });
    for (const d of answers.tailscale.devices) {
      const address = clean(d.address);
      const name = clean(d.name) || address;
      if (!address) continue;
      nodes.push({
        id: uniqueId(name, nodeIds, 'device'), type: d.type || 'other', name, parent: tailnet,
        link: { kind: 'tailscale', label: address }, address, monitor: { type: 'tailscale' },
      });
    }
  }

  return {
    version: 2,
    title: clean(answers.title) || labels.network,
    language: answers.language,
    refresh_seconds: 30,
    sites,
    nodes,
    links: [],
  };
}

/** Problems that block moving on from a step: list of i18n keys (empty = ok). */
export function stepProblems(step, answers, extra = {}) {
  const p = [];
  if (step === 'password') {
    if ((extra.password || '').length < (extra.min || 8)) p.push('wizard.password.too_short');
    else if (extra.password !== extra.confirm) p.push('wizard.password.mismatch');
  }
  if (step === 'sites' && !answers.sites.some((s) => clean(s.name))) p.push('wizard.sites.need_one');
  return p;
}
