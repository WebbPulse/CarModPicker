/**
 * Validates where the extension sign in handoff may redirect, so the handoff
 * page cannot become an open redirect.
 */

/**
 * Extension ids this frontend will hand a code to, from
 * `VITE_ALLOWED_EXTENSION_IDS`. Empty means no extension is trusted.
 *
 * @param env - The environment bag to read, `import.meta.env` by default.
 * @returns The trusted extension ids.
 */
export const allowedExtensionIds = (
  env: Record<string, unknown> = import.meta.env
): string[] => {
  const raw = env['VITE_ALLOWED_EXTENSION_IDS'];
  if (typeof raw !== 'string') return [];
  return raw
    .split(',')
    .map((id) => id.trim())
    .filter((id) => id !== '');
};

/**
 * The validated redirect target, or null when it is not one this page will use.
 * Checks the `chrome-extension:` scheme and allowlist membership of the id.
 *
 * @param value - The redirect URI from the query string.
 * @param allowed - The trusted extension ids.
 * @returns The redirect URI when it is safe to use, otherwise null.
 */
export const validateRedirectUri = (
  value: string | null,
  allowed: readonly string[]
): string | null => {
  if (value === null || value === '') return null;
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return null;
  }
  if (url.protocol !== 'chrome-extension:') return null;
  if (url.hostname === '' || !allowed.includes(url.hostname)) return null;
  return url.toString();
};
