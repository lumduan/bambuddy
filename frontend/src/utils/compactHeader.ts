/**
 * Bottom edge, in px, of the compact layout's fixed header (Layout.tsx `.compact-header`).
 *
 * The bar is 56 px, plus the top safe-area inset in an installed iPhone web app (about 47-59 px
 * more), so code that keeps things below it must measure rather than assume 56. Without a
 * compact header in the page (the sidebar layout, tests) this returns `fallback`, the old
 * constant, so those layouts keep their behaviour.
 */
export function compactHeaderBottom(fallback = 56): number {
  if (typeof document === 'undefined') return fallback;
  const el = document.querySelector('.compact-header');
  if (!el) return fallback;
  const bottom = el.getBoundingClientRect().bottom;
  return bottom > 0 ? bottom : fallback;
}
