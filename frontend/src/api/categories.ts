// Categories domain API. Mirrors backend endpoints/categories.py.
// Extracted from services/Api.ts (lines 461-477) per Phase 6 D-22.
// Read-only; categories are seeded from backend part_categories_data.
import { apiClient } from './client';
import type {
  CategoryResponse,
  CursorPage,
  CursorParams,
  PartRead,
} from '../types/Api';

export const categoriesApi = {
  getCategories: () => apiClient.get<CategoryResponse[]>('/categories/'),
  getCategory: (categoryId: string) =>
    apiClient.get<CategoryResponse>(`/categories/${categoryId}`),
  getPartsByCategory: (categoryId: string, params?: CursorParams) =>
    apiClient.get<CursorPage<PartRead>>(`/categories/${categoryId}/parts`, {
      params,
    }),

  // Count endpoints
  getCategoryPartsCount: (categoryId: string) =>
    apiClient.get<{ count: number }>(`/categories/${categoryId}/parts-count`),
  countCategories: () => apiClient.get<{ count: number }>('/categories/count'),
};
