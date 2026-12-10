/**
 * Typed wrappers around Vitest's asymmetric matchers, which are declared as
 * returning `any` and so trip the unsafe-assignment rule wherever they are
 * placed inside an expected object literal.
 */
import { expect } from 'vitest';

/**
 * Matches any object that contains every property of `expected`.
 *
 * @param expected - The properties the received object must include.
 * @returns An asymmetric matcher typed as `unknown` so it can sit inside an
 *   expected object without widening it to `any`.
 */
export function objectContaining(expected: Record<string, unknown>): unknown {
  return expect.objectContaining(expected);
}
