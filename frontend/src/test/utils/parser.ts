/**
 * Matchers for the `{ parse }` option every typed api call now passes.
 */

import { expect } from 'vitest';

/**
 * An asymmetric matcher for the response parser a call passes, typed as
 * `unknown` so an expectation object carrying it stays free of `any`.
 *
 * @returns A matcher that accepts any parser.
 */
export function anyParser(): unknown {
  return expect.anything();
}
