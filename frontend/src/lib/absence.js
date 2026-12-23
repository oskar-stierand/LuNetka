// Devices that left the network (backend/absence.py): state "unknown" with the reason
// absent / absent_long. Logged in, status[id].absent is {last, asked}: when it was last
// seen, and (asked) that the question "keep it on the map?" waits for an answer.
// Pure helpers, tested with `npm test`.

export const isAbsent = (s) => s?.reason === 'absent' || s?.reason === 'absent_long';

/** The state as the UI shows it: "absent" (grey) is not an unknown state (amber). */
export const stateOf = (s) => (isAbsent(s) ? 'absent' : s?.state);

/** Is the question waiting? (a time, or null) */
export const askedAbout = (s) => (isAbsent(s) && s.absent?.asked) || null;

/** Can this change log entry be answered: only the question that waits now. */
export const pendingAbsence = (entry, status) => {
  const asked = entry?.kind === 'absent_long' ? askedAbout(status?.[entry.node]) : null;
  return !!asked && asked === entry.params?.asked;
};

/** When it was last seen: "today at 8:12" as the time only, else with the date; '' = not known. */
export function lastSeen(s, locale = 'en', now = Date.now()) {
  const last = s?.absent?.last;
  if (!last) return '';
  const d = new Date(last * 1000);
  const today = d.toDateString() === new Date(now).toDateString();
  const year = d.getFullYear() !== new Date(now).getFullYear() ? { year: 'numeric' } : {};
  return new Intl.DateTimeFormat(locale, { ...(today ? {} : { day: 'numeric', month: 'numeric', ...year }),
    hour: 'numeric', minute: '2-digit' }).format(d);
}
