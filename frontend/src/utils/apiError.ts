/**
 * Narrows an unknown thrown value onto `@webbpulse/api-client`'s error
 * envelope, which the package itself reads only from an already narrowed
 * `ApiError`. Every call site here catches an `unknown`.
 */
import {
  ApiError,
  getErrorCode,
  getWebbPulseError,
} from '@webbpulse/api-client';

/** The machine readable code, for branching on a specific failure. */
export const getApiErrorCode = getErrorCode;

/**
 * A route-specific `details` object, for the errors that attach one. Excludes
 * the array case, which is a 422's per-field list and a different shape.
 *
 * @param err - The value the failed request threw.
 * @returns The error's `details` object, or null when it has none.
 */
export const getApiErrorDetails = (
  err: unknown
): Record<string, unknown> | null => {
  if (!(err instanceof ApiError)) return null;
  const { details } = getWebbPulseError(err);
  return typeof details === 'object' &&
    details !== null &&
    !Array.isArray(details)
    ? details
    : null;
};
