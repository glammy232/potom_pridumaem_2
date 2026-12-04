/** Parse user rubles without floating point rounding. */
export function parseRubles(value: string): number | null {
  const match = /^(\d+)(?:[.,](\d{1,2}))?$/.exec(value.trim());
  if (!match) return null;
  const minor = Number(match[1]) * 100 + Number((match[2] || '').padEnd(2, '0'));
  return Number.isSafeInteger(minor) && minor > 0 && minor <= 1_000_000_000 ? minor : null;
}
export const rublesInput = (minor: number) => (minor / 100).toFixed(2);
