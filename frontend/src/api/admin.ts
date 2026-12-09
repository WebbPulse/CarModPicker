// Admin domain API. Mirrors backend endpoints/admin/*.
//
// All admin-specific response types are co-located here. Re-imports
// `BucketEntityTypeCountResponse` from `./images` to avoid duplicating the
// images-bucket type that's already authoritative there.
import { apiClient } from './client';
import type { BucketEntityTypeCountResponse } from './images';

// Re-export the cross-domain images bucket type so call sites that previously
// imported it from `services/Api` still resolve through the shim's wildcard.
export type { BucketEntityTypeCountResponse };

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

export const adminApi = {
  initCarGenerations: () =>
    apiClient.post<InitDataResult>('/admin/db-ops/init/car-generations'),
  initPartCategories: () =>
    apiClient.post<InitDataResult>('/admin/db-ops/init/part-categories'),

  /** Delete all global parts (admin only). Cascades to listings, votes, reports, build list parts. */
  deleteAllParts: () =>
    apiClient.post<{ deleted_count: number }>('/admin/db-ops/parts/delete-all'),

  /** Delete all cars / car generations (admin only). Also deletes car models and makes for a clean init. */
  deleteAllCars: () =>
    apiClient.post<{
      deleted_count: number;
      deleted_car_models_count: number;
      deleted_makes_count: number;
    }>('/admin/db-ops/cars/delete-all'),

  /** Delete all part_manufacturers (admin only). Nullifies part_manufacturer on parts first, then deletes all part_manufacturers. */
  deleteAllPartManufacturers: () =>
    apiClient.post<{ deleted_count: number }>(
      '/admin/db-ops/part-manufacturers/delete-all'
    ),

  /** Supplemental table counts and polymorphic vote/report breakdown (admin only). */
  getTableCounts: () =>
    apiClient.get<AdminTableCountsResponse>('/admin/stats/table-counts'),
};
