/** Runtime narrowing helpers for values that cross a trust boundary. */

/**
 * Whether a value is a non-null, non-array object.
 * @param value - The value to test.
 * @returns True when the value can be read as a string-keyed record.
 */
export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/**
 * Read a string field from an unknown value.
 * @param value - The value to read from.
 * @param key - The field name.
 * @returns The field when it is a string, otherwise undefined.
 */
export function readString(value: unknown, key: string): string | undefined {
  if (!isRecord(value)) return undefined;
  const field = value[key];
  return typeof field === 'string' ? field : undefined;
}

/**
 * Read a number field from an unknown value.
 * @param value - The value to read from.
 * @param key - The field name.
 * @returns The field when it is a number, otherwise undefined.
 */
export function readNumber(value: unknown, key: string): number | undefined {
  if (!isRecord(value)) return undefined;
  const field = value[key];
  return typeof field === 'number' ? field : undefined;
}
