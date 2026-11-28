/** Colours and number formats for the analytics charts (validated reference palette). */
export const SERIES = ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#008300', '#6250d6', '#e34948'];
export const OTHER = '#898781';
const ORDINAL = ['#86b6ef', '#6da7ec', '#5598e7', '#3987e5', '#2a78d6', '#256abf', '#1c5cab', '#184f95', '#104281'];
/** n ordered colours from light to dark on the blue ramp (older / later = darker). */
export function ordinal(n: number): string[] {
  if (n <= 1) return [ORDINAL[4]];
  return Array.from({ length: n }, (_, i) => ORDINAL[Math.round((i * (ORDINAL.length - 1)) / (n - 1))]);
}

/** ₹ in lakh / crore for axis ticks and labels: ₹1.2 Cr, ₹45.3 L, ₹8,500 */
export function short(v: number): string {
  const a = Math.abs(v);
  if (a >= 1e7) return `₹${(v / 1e7).toFixed(a >= 1e8 ? 0 : 1)} Cr`;
  if (a >= 1e5) return `₹${(v / 1e5).toFixed(a >= 1e6 ? 0 : 1)} L`;
  return `₹${Math.round(v).toLocaleString('en-IN')}`;
}

