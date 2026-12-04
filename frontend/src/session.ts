export type Theme = 'light' | 'dark' | 'system';
export const normalizeLogin = (value: string) => value.trim().toLowerCase();
export const validLogin = (value: string) => /^[a-z][a-z0-9_]{2,31}$/.test(normalizeLogin(value));
export function readSession(key: string) { try { return sessionStorage.getItem(key) || ''; } catch { return ''; } }
export function writeSession(key: string, value: string) { try { if (value) sessionStorage.setItem(key, value); else sessionStorage.removeItem(key); } catch { /* Session remains in memory. */ } }
export function readTheme(): Theme { const value = readSession('ui-theme'); return value === 'light' || value === 'dark' ? value : 'system'; }
