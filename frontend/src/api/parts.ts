/**
 * Parts catalog: lookup, search, filtering, and the price summaries shown on a part.
 */

import { apiClient } from './client';
import type {
  CursorParams,
  PartCreate,
  PartUpdate,
  PriceHistoryBatchRequest,
} from '../types/Api';
import { z } from 'zod';
import {
  CountSchema,
  PartFilterOptionsSchema,
  PartListingReadWithRetailerSchema,
  PartReadSchema,
  PartReadWithVotesSchema,
  PriceHistoryBatchResponseSchema,
  PriceHistorySinglePartResponseSchema,
  ProductUrlCheckSchema,
  cursorPageSchema,
} from './schemas';

/** Part lookup, search, filtering, and price history. */
export const partsApi = {
  getParts: (params?: CursorParams & { search?: string }) =>
    apiClient.get('/parts', {
      params,
      parse: cursorPageSchema(PartReadSchema),
    }),

  getPartsWithVotes: (params?: {
    cursor?: string;
    limit?: number;
    category_id?: string;
    category_ids?: string[];
    car_id?: string;
    car_ids?: string[];
    part_manufacturer_id?: string;
    part_manufacturer_ids?: string[];
    user_id?: string;
    search?: string;
    sort?: string;
    min_price_cents?: number;
    max_price_cents?: number;
    universal?: boolean;
  }) =>
    apiClient.get('/parts/with-votes', {
      params,
      parse: cursorPageSchema(PartReadWithVotesSchema),
    }),

  getFilterOptions: (params?: {
    category_ids?: string[];
    part_manufacturer_ids?: string[];
    car_id?: string;
    car_ids?: string[];
    search?: string;
    user_id?: string;
    universal?: boolean;
  }) =>
    apiClient.get('/parts/filter-options', {
      params,
      parse: PartFilterOptionsSchema,
    }),

  getPartsByCategory: (categoryId: string, params?: CursorParams) =>
    apiClient.get(`/parts/category/${categoryId}`, {
      params: { filter_id: categoryId, ...params },
      parse: cursorPageSchema(PartReadSchema),
    }),

  createPart: (data: PartCreate) =>
    apiClient.post('/parts/', data, { parse: PartReadSchema }),

  getPart: (partId: string) =>
    apiClient.get(`/parts/${partId}`, { parse: PartReadSchema }),

  getPartListings: (partId: string) =>
    apiClient.get(`/parts/${partId}/listings`, {
      parse: z.array(PartListingReadWithRetailerSchema),
    }),

  getPartPriceHistorySummary: (
    partId: string,
    params?: {
      window?: PriceHistoryBatchRequest['window'];
      retailer_id?: string;
    }
  ) =>
    apiClient.get(`/parts/${partId}/price-history`, {
      params,
      parse: PriceHistorySinglePartResponseSchema,
    }),

  getBatchPriceHistorySummary: (body: PriceHistoryBatchRequest) =>
    apiClient.post('/parts/price-history', body, {
      parse: PriceHistoryBatchResponseSchema,
    }),

  updatePart: (partId: string, data: PartUpdate) =>
    apiClient.put(`/parts/${partId}`, data, { parse: PartReadSchema }),

  deletePart: (partId: string) =>
    apiClient.delete(`/parts/${partId}`, { parse: PartReadSchema }),

  appendPartImages: (partId: string, fileKeys: string[]) =>
    apiClient.post(
      `/parts/${partId}/append-images`,
      {
        file_keys: fileKeys,
      },
      { parse: PartReadSchema }
    ),
  removePartImage: (partId: string, imageIndex: number) =>
    apiClient.delete(`/parts/${partId}/images/${imageIndex}`, {
      parse: PartReadSchema,
    }),
  setPartPrimaryImage: (partId: string, index: number) =>
    apiClient.patch(
      `/parts/${partId}/primary-image`,
      {
        index,
      },
      { parse: PartReadSchema }
    ),

  countParts: () => apiClient.get('/parts/count', { parse: CountSchema }),
  countPartsByUser: (userId: string) =>
    apiClient.get(`/parts/user/${userId}/count`, { parse: CountSchema }),

  checkProductUrl: (productUrl: string) =>
    apiClient.get('/parts/check-url', {
      params: { product_url: productUrl },
      parse: ProductUrlCheckSchema,
    }),
};
