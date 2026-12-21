// The map header's layout from measured widths (Header.svelte measures, this decides).
//
// The header shows the brand, the network name and the actions. Instead of fixed
// breakpoints it takes the richest layout that fits, in this order:
//   1. every action with its text, the name on the same row
//   2. every action as an icon only (the text in the tooltip and aria-label)
//   3. the primary actions as icons plus a ☰ menu with the rest (and the language)
// The name stays on the first row while at least TITLE_MIN of it fits next to the
// brand and the actions (it shortens with … beyond that); otherwise it moves to a
// second row and the richest of the three that fits beside the brand is taken.
// Last resort on the narrowest screens: the brand's claim goes.

export const TITLE_MIN = 160; // px of the network name worth keeping on the first row
export const MODES = ['full', 'icons', 'menu'];

/**
 * @param {object} m measured widths in px
 * @param {number} m.avail   the header's inner width
 * @param {number} m.gap     the gap between the brand, the name and the actions
 * @param {number} m.brand   the brand with its claim
 * @param {number} m.title   the network name's natural width (0 = no name)
 * @param {{full:number, icons:number, menu:number}} m.right  the actions in each mode
 * @returns {{mode:'full'|'icons'|'menu', titleBelow:boolean, claim:boolean}}
 */
export function headerLayout({ avail, gap, brand, title, right }) {
  const tmin = Math.min(title, TITLE_MIN);
  if (title > 0) {
    for (const mode of MODES) {
      if (brand + gap + tmin + gap + right[mode] <= avail) return { mode, titleBelow: false, claim: true };
    }
  }
  for (const mode of MODES) {
    if (brand + gap + right[mode] <= avail) return { mode, titleBelow: title > 0, claim: true };
  }
  // nothing fits beside the full brand: drop its claim (the menu row is the narrowest)
  return { mode: 'menu', titleBelow: title > 0, claim: false };
}

/** Actions shown in the header row in a mode: all in full/icons, the primary ones in menu. */
export function visibleActions(actions, mode) {
  return mode === 'menu' ? actions.filter((a) => a.primary) : actions;
}

/** Actions that go into the ☰ menu in a mode (none outside the menu mode). */
export function menuActions(actions, mode) {
  return mode === 'menu' ? actions.filter((a) => !a.primary) : [];
}
