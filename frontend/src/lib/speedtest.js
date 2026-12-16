// "Změřit spojení": a few seconds of download and upload between this browser
// and the LuNetka server (backend/speedtest.py). The server caps everything;
// this file only decides how long to run and how big the upload is.

export const DOWN_SECONDS = 4;
export const UP_SECONDS = 3;
const PROBE_BYTES = 2_000_000;

export const mbit = (bytes, seconds) => (seconds > 0 ? Math.round((bytes * 8) / seconds / 1e5) / 10 : null);

/** Upload size for about `seconds` at the probed speed, within [min, max]. */
export function uploadSize(probeMbit, seconds, min, max) {
  const bytes = ((probeMbit || 0) * 1e6 * seconds) / 8;
  return Math.round(Math.min(max, Math.max(min, bytes)));
}

let block = null;
function payload(bytes) {
  if (!block) {
    block = new Uint8Array(64 * 1024);
    crypto.getRandomValues(block); // incompressible
  }
  const parts = [];
  for (let left = bytes; left > 0; left -= block.length) parts.push(left >= block.length ? block : block.subarray(0, left));
  return new Blob(parts);
}

class SpeedTestFailed extends Error {
  constructor(code, retryAfter = 0) {
    super(code);
    this.code = code;
    this.retryAfter = retryAfter;
  }
}

async function post(path, body, headers = {}) {
  const r = await fetch(path, { method: 'POST', cache: 'no-store', headers: { 'X-LuNetka': '1', ...headers }, body });
  let data = null;
  try {
    data = await r.json();
  } catch {
    /* no body */
  }
  if (!r.ok) throw new SpeedTestFailed(data?.error || 'speedtest_failed', data?.retry_after || 0);
  return data;
}

/** Run the whole test. onprogress({phase: 'down'|'up', mbit}). Returns the
 *  server's answer: {node, local, stored, down_mbit, up_mbit}. */
export async function runSpeedTest(onprogress = () => {}) {
  const start = await post('api/speedtest', null);
  const base = `api/speedtest/${encodeURIComponent(start.token)}`;

  // download: one stream, timed from its first byte, stopped after DOWN_SECONDS
  const ctl = new AbortController();
  let bytes = 0;
  let t0 = null;
  let t1 = null;
  const r = await fetch(`${base}/down?bytes=${start.down_max}`, { cache: 'no-store', signal: ctl.signal });
  if (!r.ok || !r.body) throw new SpeedTestFailed('speedtest_failed');
  const reader = r.body.getReader();
  const stop = setTimeout(() => ctl.abort(), (DOWN_SECONDS + 1) * 1000);
  try {
    for (;;) {
      const { done, value } = await reader.read();
      const now = performance.now();
      if (done) break;
      if (t0 === null) t0 = now; // the first chunk only starts the clock
      else bytes += value.length;
      t1 = now;
      const secs = (t1 - t0) / 1000;
      if (secs > 0.25) onprogress({ phase: 'down', mbit: mbit(bytes, secs) });
      if (secs >= DOWN_SECONDS) {
        ctl.abort();
        break;
      }
    }
  } catch (e) {
    if (e.name !== 'AbortError') throw e;
  } finally {
    clearTimeout(stop);
  }
  const downSeconds = t0 !== null ? (t1 - t0) / 1000 : 0;
  onprogress({ phase: 'up', mbit: null });

  // upload: a small probe, then about UP_SECONDS worth (timed by the server);
  // a probe too fast to time is followed by a much bigger one
  let up = null;
  let sent = 0;
  let size = PROBE_BYTES;
  for (let i = 0; i < 4 && size > 0; i++) {
    const res = await post(`${base}/up`, payload(size), { 'Content-Type': 'application/octet-stream' });
    sent += size;
    if (res.up_mbit) {
      up = res.up_mbit;
      onprogress({ phase: 'up', mbit: up });
    }
    if (res.seconds >= UP_SECONDS / 2) break;
    const left = start.up_max - sent;
    size = Math.min(left, res.up_mbit ? uploadSize(res.up_mbit, UP_SECONDS, PROBE_BYTES, left) : size * 16);
  }

  return post(`${base}/done`, JSON.stringify({ down_bytes: bytes, down_seconds: downSeconds }),
    { 'Content-Type': 'application/json' });
}

export async function whoami() {
  const r = await fetch('api/speedtest/whoami', { cache: 'no-store' });
  return r.ok ? r.json() : null;
}

export { SpeedTestFailed };
