// Phase 8 Wave 1 API-module test pattern (PATTERNS.md §7).
// `vi.mocked(apiClient.method)` and `expect(apiClient.method).toHaveBeenCalledWith(...)`
// both reference methods as unbound values; the eslint rule `@typescript-eslint/unbound-method`
// is a false positive here because vitest's mock runtime invokes them via the same
// `mockApiClient` object identity (see frontend/src/test/setup.ts dual-mock block).
/* eslint-disable @typescript-eslint/unbound-method, @typescript-eslint/no-unsafe-assignment */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiClient } from './client';
import { categoriesApi } from './categories';
import { mockCategory, mockPart } from '../test/mocks/api';

describe('categoriesApi', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('getCategories GETs /categories/', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [mockCategory] });

    const result = await categoriesApi.getCategories();

    expect(apiClient.get).toHaveBeenCalledWith('/categories/');
    expect(result.data).toEqual([mockCategory]);
  });

  it('getCategory GETs /categories/:id', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: mockCategory });

    const result = await categoriesApi.getCategory(mockCategory.id);

    expect(apiClient.get).toHaveBeenCalledWith(
      `/categories/${mockCategory.id}`
    );
    expect(result.data).toEqual(mockCategory);
  });

  it('getPartsByCategory GETs /categories/:id/parts with undefined params by default', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: { items: [mockPart], next_cursor: null, has_next: false },
    });

    const result = await categoriesApi.getPartsByCategory(mockCategory.id);

    expect(apiClient.get).toHaveBeenCalledWith(
      `/categories/${mockCategory.id}/parts`,
      { params: undefined }
    );
    expect(result.data.items).toEqual([mockPart]);
  });

  it('getPartsByCategory forwards limit/cursor pagination params', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: { items: [mockPart], next_cursor: null, has_next: false },
    });

    await categoriesApi.getPartsByCategory(mockCategory.id, {
      limit: 25,
      cursor: 'c1',
    });

    expect(apiClient.get).toHaveBeenCalledWith(
      `/categories/${mockCategory.id}/parts`,
      { params: expect.objectContaining({ limit: 25, cursor: 'c1' }) }
    );
  });

  it('getCategoryPartsCount GETs /categories/:id/parts-count', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: { count: 12 } });

    const result = await categoriesApi.getCategoryPartsCount(mockCategory.id);

    expect(apiClient.get).toHaveBeenCalledWith(
      `/categories/${mockCategory.id}/parts-count`
    );
    expect(result.data).toEqual({ count: 12 });
  });

  it('countCategories GETs /categories/count', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: { count: 8 } });

    const result = await categoriesApi.countCategories();

    expect(apiClient.get).toHaveBeenCalledWith('/categories/count');
    expect(result.data).toEqual({ count: 8 });
  });
});
