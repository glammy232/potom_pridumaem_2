const key = 'ui-reduced-motion';
export function readReducedMotion(): boolean {
  try { const saved = localStorage.getItem(key); if (saved !== null) return saved === 'true'; } catch { /* Use system preference. */ }
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}
export function applyReducedMotion(value: boolean) {
  document.documentElement.dataset.reducedMotion = String(value);
}
export function saveReducedMotion(value: boolean) {
  try { localStorage.setItem(key, String(value)); } catch { /* Apply for this page. */ }
  applyReducedMotion(value);
}
