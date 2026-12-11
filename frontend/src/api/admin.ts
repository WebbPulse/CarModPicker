/**
 * Admin-only endpoints: reference data seeding, destructive database
 * operations, and table statistics. Separated from the user-facing api so
 * admin surface changes never widen the bundle every visitor loads.
 */

import { apiClient } from './client';
import type { BucketEntityTypeCountResponse } from './images';

export type { BucketEntityTypeCountResponse };

/** Outcome of seeding initial reference data. */
export interface InitDataResult {
  success: boolean;
  message: string;
}

/** Admin-only: supplemental DB table row counts plus votes/reports by entity_type. */
export interface AdminTableCountsResponse {
  build_list_phases: number;
  part_listings: number;
  part_price_histories: number;
  image_source_mappings: number;
  build_logs: number;
  part_cars: number;
  oauth_accounts: number;
  webauthn_credentials: number;
  votes_by_entity_type: Record<string, number>;
  reports_by_entity_type: Record<string, number>;
}

/** Calls for the admin console, each backed by a route in the backend contract. */
export const adminApi = {
  initCarGenerations: () =>
    apiClient.post<InitDataResult>('/admin/db-ops/init/car-generations'),
  initPartCategories: () =>
    apiClient.post<InitDataResult>('/admin/db-ops/init/part-categories'),

  /**
   * Delete all global parts (admin only). Cascades to listings, votes, reports, build list parts.
   *
   * @returns The number of parts deleted.
   */
  deleteAllParts: () =>
    apiClient.post<{ deleted_count: number }>('/admin/db-ops/parts/delete-all'),

  /**
   * Delete all cars / car generations (admin only). Also deletes car models and makes for a clean init.
   *
   * @returns The number of car generations, car models and makes deleted.
   */
  deleteAllCars: () =>
    apiClient.post<{
      deleted_count: number;
      deleted_car_models_count: number;
      deleted_makes_count: number;
    }>('/admin/db-ops/cars/delete-all'),

  /**
   * Delete all part_manufacturers (admin only). Nullifies part_manufacturer on parts first, then deletes all part_manufacturers.
   *
   * @returns The number of part manufacturers deleted.
   */
  deleteAllPartManufacturers: () =>
    apiClient.post<{ deleted_count: number }>(
      '/admin/db-ops/part-manufacturers/delete-all'
    ),

  /**
   * Supplemental table counts and polymorphic vote/report breakdown (admin only).
   *
   * @returns Per-table row counts and the vote and report breakdown.
   */
  getTableCounts: () =>
    apiClient.get<AdminTableCountsResponse>('/admin/stats/table-counts'),
};
