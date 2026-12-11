/**
 * Tests for adminApi.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiClient } from './client';
import { adminApi } from './admin';
import { makeSystemStats } from '../test/mocks/admin/stats';
import { anyParser } from '../test/utils/parser';

describe('adminApi — db-ops', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('initCarGenerations POSTs to /admin/db-ops/init/car-generations', async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      data: { success: true, message: 'seeded' },
    });

    await adminApi.initCarGenerations();

    expect(vi.mocked(apiClient.post)).toHaveBeenCalledWith(
      '/admin/db-ops/init/car-generations',
      undefined,
      { parse: anyParser() }
    );
  });

  it('initPartCategories POSTs to /admin/db-ops/init/part-categories', async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      data: { success: true, message: 'seeded' },
    });

    await adminApi.initPartCategories();

    expect(vi.mocked(apiClient.post)).toHaveBeenCalledWith(
      '/admin/db-ops/init/part-categories',
      undefined,
      { parse: anyParser() }
    );
  });

  it('deleteAllParts POSTs to /admin/db-ops/parts/delete-all', async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      data: { deleted_count: 42 },
    });

    const result = await adminApi.deleteAllParts();

    expect(vi.mocked(apiClient.post)).toHaveBeenCalledWith(
      '/admin/db-ops/parts/delete-all',
      undefined,
      { parse: anyParser() }
    );
    expect(result.data.deleted_count).toBe(42);
  });

  it('deleteAllCars POSTs to /admin/db-ops/cars/delete-all', async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      data: {
        deleted_count: 5,
        deleted_car_models_count: 10,
        deleted_makes_count: 3,
      },
    });

    const result = await adminApi.deleteAllCars();

    expect(vi.mocked(apiClient.post)).toHaveBeenCalledWith(
      '/admin/db-ops/cars/delete-all',
      undefined,
      { parse: anyParser() }
    );
    expect(result.data.deleted_makes_count).toBe(3);
  });

  it('deleteAllPartManufacturers POSTs to /admin/db-ops/part-manufacturers/delete-all', async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      data: { deleted_count: 7 },
    });

    await adminApi.deleteAllPartManufacturers();

    expect(vi.mocked(apiClient.post)).toHaveBeenCalledWith(
      '/admin/db-ops/part-manufacturers/delete-all',
      undefined,
      { parse: anyParser() }
    );
  });
});

describe('adminApi — system stats', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('getTableCounts GETs /admin/stats/table-counts', async () => {
    const stats = makeSystemStats({ build_logs: 123, part_listings: 456 });
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: stats });

    const result = await adminApi.getTableCounts();

    expect(vi.mocked(apiClient.get)).toHaveBeenCalledWith(
      '/admin/stats/table-counts',
      { parse: anyParser() }
    );
    expect(result.data).toEqual(stats);
    expect(result.data.build_logs).toBe(123);
  });

  it('getTableCounts returns vote/report polymorphic breakdown', async () => {
    const stats = makeSystemStats({
      votes_by_entity_type: { part: 10, build_list: 5 },
      reports_by_entity_type: { part: 2 },
    });
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: stats });

    const result = await adminApi.getTableCounts();

    expect(result.data.votes_by_entity_type).toEqual({
      part: 10,
      build_list: 5,
    });
    expect(result.data.reports_by_entity_type).toEqual({ part: 2 });
  });
});
