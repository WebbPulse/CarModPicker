/**
 * The Chrome extension ids this frontend trusts, for the extension sign in
 * handoff and the extension token bridge.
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
