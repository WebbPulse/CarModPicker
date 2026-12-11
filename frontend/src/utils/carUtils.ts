/**
 * Display formatting and normalization for car generation records.
 */

import type { CarGenerationRead } from '../types/Api';

/**
 * Format year range for display; handles null end_year (current/ongoing generation).
 *
 * @param startYear - The generation's first model year.
 * @param endYear - The generation's last model year, or null while in production.
 * @returns The range, such as "1993-1998" or "2019-present".
 */
export function formatCarYearRange(
  startYear: number,
  endYear: number | null | undefined
): string {
  if (endYear == null) return `${startYear}-present`;
  return `${startYear}-${endYear}`;
}

/**
 * Fills absent name and label fields so callers can render without null checks.
 *
 * @param car - The car generation as the API returned it.
 * @returns The car with every name and label field filled, or null when no car
 *   was given.
 */
export function normalizeCarRead(
  car: CarGenerationRead | null | undefined
): CarGenerationRead | null {
  if (car == null) return null;
  const generationName = car.generation_name ?? '';
  const modelName = car.car_model_name ?? '';
  return {
    ...car,
    car_make_name: car.car_make_name ?? '',
    car_model_name: modelName,
    generation_name: generationName,
    display_label: car.display_label ?? car.display_name ?? generationName,
    car_model_display_label:
      car.car_model_display_label ?? car.car_model_display_name ?? modelName,
  };
}

/**
 * Consumer-friendly generation label (e.g. "Mk4 Supra" vs raw "A80").
 *
 * @param car - The generation's label fields.
 * @returns The friendliest generation label that is set.
 */
export function carGenerationDisplayName(
  car: Pick<
    CarGenerationRead,
    'display_label' | 'display_name' | 'generation_name'
  >
): string {
  return car.display_label || car.display_name || car.generation_name;
}

/**
 * Consumer-friendly model label.
 *
 * @param car - The generation's model label fields.
 * @returns The friendliest model label that is set.
 */
export function carModelDisplayName(
  car: Pick<
    CarGenerationRead,
    'car_model_display_label' | 'car_model_display_name' | 'car_model_name'
  >
): string {
  return (
    car.car_model_display_label ||
    car.car_model_display_name ||
    car.car_model_name
  );
}

/**
 * "<make> <model> <generation>" using friendly labels where set.
 *
 * @param car - The car generation to name.
 * @returns The full display name.
 */
export function carFullDisplayName(car: CarGenerationRead): string {
  const make = car.car_make_name ?? '';
  const model = carModelDisplayName(car);
  const generation = carGenerationDisplayName(car);
  const parts =
    model && generationContainsModel(generation, model)
      ? [make, generation]
      : [make, model, generation];
  return parts.filter(Boolean).join(' ');
}

/**
 * Whether a generation label already names the model, as a whole word.
 *
 * @param generation - The generation's display label.
 * @param model - The model's display label.
 * @returns True when `model` appears in `generation` as a whole word.
 */
function generationContainsModel(generation: string, model: string): boolean {
  if (!generation || !model) return false;
  const escaped = model.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return new RegExp(`(?:^|\\W)${escaped}(?:$|\\W)`, 'i').test(generation);
}

/**
 * Normalizes every car in a list, dropping entries that are null.
 *
 * @param cars - The car generations as the API returned them.
 * @returns The normalized cars, without null entries.
 */
export function normalizeCarReadList(
  cars: CarGenerationRead[] | null | undefined
): CarGenerationRead[] {
  if (cars == null || !Array.isArray(cars)) return [];
  return cars
    .map(normalizeCarRead)
    .filter((c): c is CarGenerationRead => c != null);
}
