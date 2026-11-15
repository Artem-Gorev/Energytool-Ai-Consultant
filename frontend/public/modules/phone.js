export function normalizePhone(text) {
  const clean = String(text ?? '').trim();
  if (!/^\+?[0-9\s().-]+$/.test(clean)) return null;
  const digits = clean.replace(/\D/g, '');
  if (digits.length < 10 || digits.length > 15) return null;
  if (clean.startsWith('+')) return '+' + digits;
  if (digits.length === 10) return '+7' + digits;
  if (digits.length === 11 && digits.startsWith('8')) return '+7' + digits.slice(1);
  return '+' + digits;
}
