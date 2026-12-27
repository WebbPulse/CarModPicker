/**
 * Tests for partsApi.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiClient } from './client';
import { partsApi } from './parts';
import { mockCar, mockCategory, mockPart } from '../test/mocks/api';
import type { PartCreate, PartUpdate } from '../types/Api';
import { objectContaining } from '../test/matchers';
import { anyParser } from '../test/utils/parser';

describe('partsApi', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('getParts GETs /parts with default undefined params', async () => {
    const page = {
      items: [mockPart],
      next_cursor: null,
      total: null,
      total_is_lower_bound: false,
    };
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: page });

    const result = await partsApi.getParts();

    expect(apiClient.get).toHaveBeenCalledWith('/parts', {
      params: undefined,
      parse: anyParser(),
    });
    expect(result.data).toEqual(page);
  });

  it('getParts GETs /parts forwarding search, cursor and limit', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: {
        items: [mockPart],
        next_cursor: null,
        total: null,
        total_is_lower_bound: false,
      },
    });

    await partsApi.getParts({
      cursor: 'cursor-1',
      limit: 50,
      search: 'intake',
    });

    expect(apiClient.get).toHaveBeenCalledWith('/parts', {
      params: objectContaining({
        cursor: 'cursor-1',
        limit: 50,
        search: 'intake',
      }),
      parse: anyParser(),
    });
  });

  it('getPartsWithVotes GETs /parts/with-votes with default undefined params', async () => {
    const paginated = {
      items: [],
      next_cursor: null,
      total: null,
      total_is_lower_bound: false,
    };
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: paginated });

    const result = await partsApi.getPartsWithVotes();

    expect(apiClient.get).toHaveBeenCalledWith('/parts/with-votes', {
      params: undefined,
      parse: anyParser(),
    });
    expect(result.data).toEqual(paginated);
  });

  it('getPartsWithVotes GETs /parts/with-votes forwarding rich filter params', async () => {
    const paginated = {
      items: [],
      next_cursor: null,
      total: null,
      total_is_lower_bound: false,
    };
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: paginated });

    await partsApi.getPartsWithVotes({
      category_ids: [mockCategory.id],
      car_ids: [mockCar.id],
      part_manufacturer_ids: ['pm-1'],
      sort: 'votes',
      min_price_cents: 100,
      max_price_cents: 99999,
      universal: false,
      search: 'coilover',
    });

    expect(apiClient.get).toHaveBeenCalledWith('/parts/with-votes', {
      params: objectContaining({
        category_ids: [mockCategory.id],
        car_ids: [mockCar.id],
        part_manufacturer_ids: ['pm-1'],
        sort: 'votes',
        min_price_cents: 100,
        max_price_cents: 99999,
        universal: false,
        search: 'coilover',
      }),
      parse: anyParser(),
    });
  });

  it('getFilterOptions GETs /parts/filter-options with default undefined params', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: { category_ids: [], part_manufacturer_ids: [] },
    });

    await partsApi.getFilterOptions();

    expect(apiClient.get).toHaveBeenCalledWith('/parts/filter-options', {
      params: undefined,
      parse: anyParser(),
    });
  });

  it('getFilterOptions forwards category_ids/car_ids/search/user_id/universal', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: {
        category_ids: [mockCategory.id],
        part_manufacturer_ids: ['pm-1'],
        car_ids: [mockCar.id],
      },
    });

    await partsApi.getFilterOptions({
      category_ids: [mockCategory.id],
      part_manufacturer_ids: ['pm-1'],
      car_ids: [mockCar.id],
      search: 'brake',
      user_id: 'user-1',
      universal: true,
    });

    expect(apiClient.get).toHaveBeenCalledWith('/parts/filter-options', {
      params: objectContaining({
        category_ids: [mockCategory.id],
        part_manufacturer_ids: ['pm-1'],
        car_ids: [mockCar.id],
        search: 'brake',
        user_id: 'user-1',
        universal: true,
      }),
      parse: anyParser(),
    });
  });

  it('getPartsByCategory GETs /parts/category/:categoryId with filter_id injected into params', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [mockPart] });

    await partsApi.getPartsByCategory(mockCategory.id, {
      cursor: 'cursor-5',
      limit: 20,
    });

    expect(apiClient.get).toHaveBeenCalledWith(
      `/parts/category/${mockCategory.id}`,
      {
        params: objectContaining({
          filter_id: mockCategory.id,
          cursor: 'cursor-5',
          limit: 20,
        }),
        parse: anyParser(),
      }
    );
  });

  it('getPartsByCategory works with no pagination params (filter_id still present)', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [mockPart] });

    await partsApi.getPartsByCategory(mockCategory.id);

    expect(apiClient.get).toHaveBeenCalledWith(
      `/parts/category/${mockCategory.id}`,
      {
        params: objectContaining({ filter_id: mockCategory.id }),
        parse: anyParser(),
      }
    );
  });

  it('createPart POSTs body to /parts/', async () => {
    const body: PartCreate = {
      name: 'New Part',
      category_id: mockCategory.id,
      part_manufacturer_id: 'pm-1',
    };
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      data: { ...mockPart, ...body },
    });

    const result = await partsApi.createPart(body);

    expect(apiClient.post).toHaveBeenCalledWith('/parts/', body, {
      parse: anyParser(),
    });
    expect(result.data).toMatchObject(body);
  });

  it('getPart GETs /parts/:id', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: mockPart });

    const result = await partsApi.getPart(mockPart.id);

    expect(apiClient.get).toHaveBeenCalledWith(`/parts/${mockPart.id}`, {
      parse: anyParser(),
    });
    expect(result.data).toEqual(mockPart);
  });

  it('getPartListings GETs /parts/:id/listings', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [] });

    await partsApi.getPartListings(mockPart.id);

    expect(apiClient.get).toHaveBeenCalledWith(
      `/parts/${mockPart.id}/listings`,
      { parse: anyParser() }
    );
  });

  it('getPartPriceHistorySummary forwards window to GET /parts/:id/price-history with object response type', async () => {
    const summary = {
      summary: {
        min_cents: 1000,
        max_cents: 2000,
        last_cents: 1500,
        last_observed_at: '2026-04-01T00:00:00Z',
        trend: 'flat' as const,
        observation_count: 5,
      },
      retailers: [],
      history: [],
      window: '90d',
    };
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: summary });

    const result = await partsApi.getPartPriceHistorySummary(mockPart.id, {
      window: '90d',
    });

    expect(apiClient.get).toHaveBeenCalledWith(
      `/parts/${mockPart.id}/price-history`,
      { params: objectContaining({ window: '90d' }), parse: anyParser() }
    );
    expect(result.data).toEqual(summary);
    expect(Array.isArray(result.data)).toBe(false);
  });

  it('getPartPriceHistorySummary forwards retailer_id when provided', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: {
        summary: {
          min_cents: null,
          max_cents: null,
          last_cents: null,
          last_observed_at: null,
          trend: 'flat',
          observation_count: 0,
        },
        retailers: [],
        history: [],
        window: '30d',
      },
    });

    await partsApi.getPartPriceHistorySummary(mockPart.id, {
      window: '30d',
      retailer_id: 'r-2',
    });

    expect(apiClient.get).toHaveBeenCalledWith(
      `/parts/${mockPart.id}/price-history`,
      {
        params: objectContaining({
          window: '30d',
          retailer_id: 'r-2',
        }),
        parse: anyParser(),
      }
    );
  });

  it('getBatchPriceHistorySummary POSTs body to /parts/price-history', async () => {
    const body = {
      part_ids: [mockPart.id, 'p-2', 'p-3'],
      window: '90d' as const,
    };
    const responseBody = {
      summaries: {},
      window: '90d',
      requested_count: 3,
      found_count: 0,
    };
    vi.mocked(apiClient.post).mockResolvedValueOnce({ data: responseBody });

    const result = await partsApi.getBatchPriceHistorySummary(body);

    expect(apiClient.post).toHaveBeenCalledWith('/parts/price-history', body, {
      parse: anyParser(),
    });
    expect(result.data).toEqual(responseBody);
  });

  it('updatePart PUTs body to /parts/:id', async () => {
    const body: PartUpdate = {
      name: 'Updated Name',
      part_manufacturer_id: 'pm-1',
    };
    vi.mocked(apiClient.put).mockResolvedValueOnce({
      data: { ...mockPart, ...body },
    });

    await partsApi.updatePart(mockPart.id, body);

    expect(apiClient.put).toHaveBeenCalledWith(`/parts/${mockPart.id}`, body, {
      parse: anyParser(),
    });
  });

  it('deletePart DELETEs /parts/:id', async () => {
    vi.mocked(apiClient.delete).mockResolvedValueOnce({ data: mockPart });

    await partsApi.deletePart(mockPart.id);

    expect(apiClient.delete).toHaveBeenCalledWith(`/parts/${mockPart.id}`, {
      parse: anyParser(),
    });
  });

  it('appendPartImages POSTs file_keys body to /parts/:id/append-images', async () => {
    const fileKeys = ['key-1', 'key-2'];
    vi.mocked(apiClient.post).mockResolvedValueOnce({ data: mockPart });

    await partsApi.appendPartImages(mockPart.id, fileKeys);

    expect(apiClient.post).toHaveBeenCalledWith(
      `/parts/${mockPart.id}/append-images`,
      { file_keys: fileKeys },
      { parse: anyParser() }
    );
  });

  it('removePartImage DELETEs /parts/:id/images/:index', async () => {
    vi.mocked(apiClient.delete).mockResolvedValueOnce({ data: mockPart });

    await partsApi.removePartImage(mockPart.id, 2);

    expect(apiClient.delete).toHaveBeenCalledWith(
      `/parts/${mockPart.id}/images/2`,
      { parse: anyParser() }
    );
  });

  it('setPartPrimaryImage PATCHes index body to /parts/:id/primary-image', async () => {
    vi.mocked(apiClient.patch).mockResolvedValueOnce({ data: mockPart });

    await partsApi.setPartPrimaryImage(mockPart.id, 3);

    expect(apiClient.patch).toHaveBeenCalledWith(
      `/parts/${mockPart.id}/primary-image`,
      { index: 3 },
      { parse: anyParser() }
    );
  });

  it('countParts GETs /parts/count', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: { count: 42 } });

    const result = await partsApi.countParts();

    expect(apiClient.get).toHaveBeenCalledWith('/parts/count', {
      parse: anyParser(),
    });
    expect(result.data).toEqual({ count: 42 });
  });

  it('countPartsByUser GETs /parts/user/:userId/count', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: { count: 7 } });

    await partsApi.countPartsByUser(mockPart.user_id);

    expect(apiClient.get).toHaveBeenCalledWith(
      `/parts/user/${mockPart.user_id}/count`,
      { parse: anyParser() }
    );
  });

  it('checkProductUrl GETs /parts/check-url with product_url param', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: { existing_part_id: mockPart.id },
    });

    const result = await partsApi.checkProductUrl(
      'https://retailer.example/abc'
    );

    expect(apiClient.get).toHaveBeenCalledWith('/parts/check-url', {
      params: objectContaining({
        product_url: 'https://retailer.example/abc',
      }),
      parse: anyParser(),
    });
    expect(result.data).toEqual({ existing_part_id: mockPart.id });
  });

  it('checkProductUrl returns null existing_part_id when no match', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: { existing_part_id: null },
    });

    const result = await partsApi.checkProductUrl('https://new.example/xyz');

    expect(result.data.existing_part_id).toBeNull();
  });
});
