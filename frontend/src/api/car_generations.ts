// Car Generations domain API. Mirrors backend endpoints/car_generations.py.
// Extracted from services/Api.ts (lines 236-273) per Phase 6 D-22.
// Read-only; cars are seeded from backend car_generations_data.
import { apiClient } from './client';
import type {
  CarGenerationRead,
  CursorPage,
  CursorParams,
} from '../types/Api';

export const carGenerationsApi = {
  getCar: (carId: string) =>
    apiClient.get<CarGenerationRead>(`/car-generations/${carId}`),
  listCars: (params?: CursorParams) =>
    apiClient.get<CursorPage<CarGenerationRead>>('/car-generations/', {
      params,
    }),
  searchCars: (q: string, params?: CursorParams) =>
    apiClient.get<CursorPage<CarGenerationRead>>('/car-generations/search', {
      params: { q, ...params },
    }),
  getCarsByMake: (make: string, params?: CursorParams) =>
    apiClient.get<CursorPage<CarGenerationRead>>(
      `/car-generations/car-makes/${encodeURIComponent(make)}`,
      {
        params,
      }
    ),
  getCarsByMakeModel: (make: string, model: string, params?: CursorParams) =>
    apiClient.get<CursorPage<CarGenerationRead>>(
      `/car-generations/car-makes/${encodeURIComponent(make)}/car-models/${encodeURIComponent(model)}`,
      { params }
    ),
  getCarsByIds: (ids: string[]) =>
    apiClient.get<CarGenerationRead[]>('/car-generations/by-ids', {
      params: { ids },
    }),
  // Stats and count endpoints
  getCarMakeStats: () =>
    apiClient.get<Record<string, number>>('/car-generations/stats/car-makes'),
  countCars: () => apiClient.get<{ count: number }>('/car-generations/count'),
  countMakes: () =>
    apiClient.get<{ count: number }>('/car-generations/car-makes/count'),
  countCarModels: () =>
    apiClient.get<{ count: number }>('/car-generations/car-models/count'),
};
