// The AI chat "peeks" out when the pointer rests at the left edge of the window
// (desktop with a mouse only). A peeking chat closes again when the pointer leaves
// it unused; once the user clicks or types in it, it is pinned and stays open until
// they close it or click into the map. A chat opened with the header button is not
// a peek: it keeps its old behaviour (open until closed).
//
// mode: null (no peek: closed, or opened the normal way) | 'peek' | 'pinned'
// event → { mode, action }; action: null | 'open' | 'close'

export const PEEK_OPEN_MS = 250; // rest at the edge this long before the chat slides out
export const PEEK_CLOSE_MS = 500; // grace after leaving an unused peek

/** slotFree: nothing else in the left slot (no chat, no review) */
export function peekNext(mode, event, slotFree = true) {
  switch (event) {
    case 'edge': // the pointer rested at the edge for PEEK_OPEN_MS
      return slotFree ? { mode: 'peek', action: 'open' } : { mode, action: null };
    case 'interact': // pointer down or a key inside the chat
      return { mode: mode === 'peek' ? 'pinned' : mode, action: null };
    case 'leave': // the pointer left the chat for PEEK_CLOSE_MS
      return mode === 'peek' ? { mode: null, action: 'close' } : { mode, action: null };
    case 'map': // a click into the map
      return mode ? { mode: null, action: 'close' } : { mode, action: null };
    case 'closed': // closed any other way (×, Escape, another panel)
      return { mode: null, action: null };
    default:
      return { mode, action: null };
  }
}

/** a pointer that can hover: no peeking on touch screens */
export function canHover(win = globalThis.window) {
  return !!win?.matchMedia?.('(hover: hover) and (pointer: fine)').matches;
}
