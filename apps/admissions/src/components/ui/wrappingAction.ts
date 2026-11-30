/**
 * A primary action whose label wraps (fixall F2.4, finding W2-R1-6).
 *
 * Decided 2026-11-30 under the owner's full approval: at enlarged text the primary
 * actions wrap rather than spill out of their button. `Button` already lets its text
 * wrap and its height grow; two things were missing:
 *
 * - The label is its own flex item that may shrink (`min-w-0`), so it wraps between
 *   words inside the button instead of keeping its one-line width. A word is broken
 *   (`break-words`) only when it alone is wider than the button.
 * - The row of label and icon may wrap (`flex-wrap`): when the label and its icon do
 *   not fit side by side, the icon moves to its own line. An arrow therefore always
 *   stays after the text, beside its last line or below it, and an icon before the
 *   text goes above it. Icons stay `aria-hidden`.
 *
 * At the default text size both are invisible: a label that fits keeps its one row.
 */
export const WRAPPING_ACTION_CLASSES = 'flex-wrap'
export const WRAPPING_ACTION_LABEL_CLASSES = 'min-w-0 break-words'
