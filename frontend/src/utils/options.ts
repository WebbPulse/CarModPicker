/**
 * Narrowing for string values that come back from form controls.
 */

/**
 * Finds `value` among a closed set of options, so a select's or tab's raw
 * string narrows to the option type without an assertion.
 *
 * @param options - The allowed values.
 * @param value - The raw value the control reported.
 * @returns The matching option, or undefined when `value` is not one of them.
 */
export function findOption<T extends string>(
  options: readonly T[],
  value: string
): T | undefined {
  return options.find((option) => option === value);
}
