/**
 * Part manufacturer lookup, used to populate filters and part forms.
 */

import { apiClient } from './client';
import type {
  CursorParams,
  PartManufacturerCreate,
  PartManufacturerUpdate,
} from '../types/Api';
import { z } from 'zod';
import {
  CountSchema,
  PartManufacturerResponseSchema,
  PartReadSchema,
  PartsCountSchema,
  StringRecordSchema,
  TotalSchema,
  cursorPageSchema,
} from './schemas';

/** Part manufacturer lookup and editing. */
export const partManufacturersApi = {
  getPartManufacturers: (activeOnly: boolean = true) =>
    apiClient.get('/part-manufacturers/', {
      params: { active_only: activeOnly },
      parse: z.array(PartManufacturerResponseSchema),
    }),
  searchPartManufacturers: (q: string, params?: CursorParams) =>
    apiClient.get('/part-manufacturers/search', {
      params: { q, ...params },
      parse: cursorPageSchema(PartManufacturerResponseSchema),
    }),
  getPartManufacturer: (part_manufacturerId: string) =>
    apiClient.get(`/part-manufacturers/${part_manufacturerId}`, {
      parse: PartManufacturerResponseSchema,
    }),
  createPartManufacturer: (data: PartManufacturerCreate) =>
    apiClient.post('/part-manufacturers/', data, {
      parse: PartManufacturerResponseSchema,
    }),
  updatePartManufacturer: (
    part_manufacturerId: string,
    data: PartManufacturerUpdate
  ) =>
    apiClient.put(`/part-manufacturers/${part_manufacturerId}`, data, {
      parse: PartManufacturerResponseSchema,
    }),
  deletePartManufacturer: (part_manufacturerId: string) =>
    apiClient.delete(`/part-manufacturers/${part_manufacturerId}`, {
      parse: StringRecordSchema,
    }),
  getPartsByPartManufacturer: (
    part_manufacturerId: string,
    params?: CursorParams
  ) =>
    apiClient.get(`/part-manufacturers/${part_manufacturerId}/parts`, {
      params,
      parse: cursorPageSchema(PartReadSchema),
    }),
  getPartManufacturerPartsCount: (part_manufacturerId: string) =>
    apiClient.get(`/part-manufacturers/${part_manufacturerId}/parts-count`, {
      parse: PartsCountSchema,
    }),
  countPartManufacturers: () =>
    apiClient.get('/part-manufacturers/count', { parse: CountSchema }),
  countPartManufacturersBySource: () =>
    apiClient.get('/part-manufacturers/counts/by-source', {
      parse: TotalSchema,
    }),
};
