/**
 * Car generation lookup and search, the vehicle taxonomy build lists hang from.
 */

import { apiClient } from './client';
import type { CursorParams } from '../types/Api';
import { z } from 'zod';
import {
  CarGenerationReadSchema,
  CountSchema,
  NumberRecordSchema,
  cursorPageSchema,
} from './schemas';

/** Car generation lookup, search, and make or model browsing. */
export const carGenerationsApi = {
  getCar: (carId: string) =>
    apiClient.get(`/car-generations/${carId}`, {
      parse: CarGenerationReadSchema,
    }),
  listCars: (params?: CursorParams) =>
    apiClient.get('/car-generations', {
      params,
      parse: cursorPageSchema(CarGenerationReadSchema),
    }),
  searchCars: (q: string, params?: CursorParams) =>
    apiClient.get('/car-generations/search', {
      params: { q, ...params },
      parse: cursorPageSchema(CarGenerationReadSchema),
    }),
  getCarsByMake: (make: string, params?: CursorParams) =>
    apiClient.get(`/car-generations/car-makes/${encodeURIComponent(make)}`, {
      params,
      parse: cursorPageSchema(CarGenerationReadSchema),
    }),
  getCarsByMakeModel: (make: string, model: string, params?: CursorParams) =>
    apiClient.get(
      `/car-generations/car-makes/${encodeURIComponent(make)}/car-models/${encodeURIComponent(model)}`,
      { params, parse: cursorPageSchema(CarGenerationReadSchema) }
    ),
  getCarsByIds: (ids: string[]) =>
    apiClient.get('/car-generations/by-ids', {
      params: { ids },
      parse: z.array(CarGenerationReadSchema),
    }),
  getCarMakeStats: () =>
    apiClient.get('/car-generations/stats/car-makes', {
      parse: NumberRecordSchema,
    }),
  countCars: () =>
    apiClient.get('/car-generations/count', { parse: CountSchema }),
  countMakes: () =>
    apiClient.get('/car-generations/car-makes/count', { parse: CountSchema }),
  countCarModels: () =>
    apiClient.get('/car-generations/car-models/count', { parse: CountSchema }),
};
