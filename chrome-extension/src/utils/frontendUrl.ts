/** Mapping from the configured API environment to the matching web app. */

/**
 * The frontend origin matching a stored API URL setting.
 * @param apiUrlSetting - The stored `apiUrl` value, which may be missing.
 * @returns The web app origin for that API environment.
 */
export function frontendUrlFor(apiUrlSetting: unknown): string {
  const apiUrl =
    typeof apiUrlSetting === 'string' && apiUrlSetting
      ? apiUrlSetting
      : 'https://api.carmodpicker.com/api';
  if (apiUrl.includes('localhost') || apiUrl.includes('127.0.0.1')) {
    return 'http://localhost:4000';
  }
  if (apiUrl.includes('staging')) {
    return 'https://staging.carmodpicker.com';
  }
  return 'https://www.carmodpicker.com';
}
