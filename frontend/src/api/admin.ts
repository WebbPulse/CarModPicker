/**
 * Admin-only endpoints: reference data seeding, destructive database
 * operations, and table statistics. Separated from the user-facing api so
 * admin surface changes never widen the bundle every visitor loads.
 */

import { apiClient } from './client';
import type { BucketEntityTypeCountResponse } from './images';
import { z } from 'zod';
import { DeletedCarsSchema, DeletedCountSchema } from './schemas';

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

/** Validates the init-data result at the boundary. */
const InitDataResultSchema: z.ZodType<InitDataResult> = z.looseObject({
  success: z.boolean(),
  message: z.string(),
});

/** Validates the table counts at the boundary. */
const AdminTableCountsResponseSchema: z.ZodType<AdminTableCountsResponse> =
  z.looseObject({
    build_list_phases: z.number(),
    part_listings: z.number(),
    part_price_histories: z.number(),
    image_source_mappings: z.number(),
    build_logs: z.number(),
    part_cars: z.number(),
    oauth_accounts: z.number(),
    webauthn_credentials: z.number(),
    votes_by_entity_type: z.record(z.string(), z.number()),
    reports_by_entity_type: z.record(z.string(), z.number()),
  });

/** Calls for the admin console, each backed by a route in the backend contract. */
export const adminApi = {
  initCarGenerations: () =>
    apiClient.post('/admin/db-ops/init/car-generations', undefined, {
      parse: InitDataResultSchema,
    }),
  initPartCategories: () =>
    apiClient.post('/admin/db-ops/init/part-categories', undefined, {
      parse: InitDataResultSchema,
    }),

  /**
   * Delete all global parts (admin only). Cascades to listings, votes, reports, build list parts.
   *
   * @returns The number of parts deleted.
   */
  deleteAllParts: () =>
    apiClient.post('/admin/db-ops/parts/delete-all', undefined, {
      parse: DeletedCountSchema,
    }),

  /**
   * Delete all cars / car generations (admin only). Also deletes car models and makes for a clean init.
   *
   * @returns The number of car generations, car models and makes deleted.
   */
  deleteAllCars: () =>
    apiClient.post('/admin/db-ops/cars/delete-all', undefined, {
      parse: DeletedCarsSchema,
    }),

  /**
   * Delete all part_manufacturers (admin only). Nullifies part_manufacturer on parts first, then deletes all part_manufacturers.
   *
   * @returns The number of part manufacturers deleted.
   */
  deleteAllPartManufacturers: () =>
    apiClient.post('/admin/db-ops/part-manufacturers/delete-all', undefined, {
      parse: DeletedCountSchema,
    }),

  /**
   * Supplemental table counts and polymorphic vote/report breakdown (admin only).
   *
   * @returns Per-table row counts and the vote and report breakdown.
   */
  getTableCounts: () =>
    apiClient.get('/admin/stats/table-counts', {
      parse: AdminTableCountsResponseSchema,
    }),
};
