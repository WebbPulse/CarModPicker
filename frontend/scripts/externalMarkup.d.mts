/** Origins a snapshot may load from besides its own. */
export const ALLOWED_ORIGINS: readonly string[];

/**
 * Lists the elements of a page that load from an origin not on the allowlist.
 *
 * @param html - The page's HTML.
 * @param allowedOrigins - Origins that are permitted.
 * @returns The opening tag of each offending element.
 */
export function findExternalMarkup(
  html: string,
  allowedOrigins?: readonly string[]
): string[];

/**
 * Removes the elements `findExternalMarkup` would report.
 *
 * @param html - The page's HTML.
 * @param allowedOrigins - Origins that are permitted.
 * @returns The page without them, unchanged when there are none.
 */
export function stripExternalMarkup(
  html: string,
  allowedOrigins?: readonly string[]
): string;
