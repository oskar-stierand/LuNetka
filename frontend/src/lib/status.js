import { t, has, locale } from './i18n.svelte.js';
import { lastSeen } from './absence.js';

/** Human text for a status from /api/status, in the current language. */
export function statusText(s) {
  if (!s) return t('reason.pending');
  const params = { ...(s.params || {}) };
  if (params.integration) params.integration = t(`integration.${params.integration}`);
  if (params.monitor) params.monitor = t(`monitor.${params.monitor}`);
  let text = has(`reason.${s.reason}`) ? t(`reason.${s.reason}`, params) : s.reason || '';
  const seen = lastSeen(s, locale());
  if (seen) text += ` · ${t('absence.last', { time: seen })}`;
  if (s.latency_ms != null) text += ` · ${s.latency_ms} ms`;
  return text;
}

/** Text for a config issue ({code, path, params}). */
export function issueText(issue) {
  const params = { ...(issue.params || {}) };
  if (params.monitor) params.monitor = t(`monitor.${params.monitor}`);
  return has(`issue.${issue.code}`) ? t(`issue.${issue.code}`, params) : issue.code;
}
