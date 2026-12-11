/**
 * Part category lookup and the parts listed under each category.
 */

import { apiClient } from './client';
import type { CursorParams } from '../types/Api';
import { z } from 'zod';
import {
  CategoryResponseSchema,
  CountSchema,
  PartReadSchema,
  cursorPageSchema,
} from './schemas';

/** Part category lookup and the parts under each category. */
export const categoriesApi = {
  getCategories: () =>
    apiClient.get('/categories', { parse: z.array(CategoryResponseSchema) }),
  getCategory: (categoryId: string) =>
    apiClient.get(`/categories/${categoryId}`, {
      parse: CategoryResponseSchema,
    }),
  getPartsByCategory: (categoryId: string, params?: CursorParams) =>
    apiClient.get(`/categories/${categoryId}/parts`, {
      params,
      parse: cursorPageSchema(PartReadSchema),
    }),

  getCategoryPartsCount: (categoryId: string) =>
    apiClient.get(`/categories/${categoryId}/parts-count`, {
      parse: CountSchema,
    }),
  countCategories: () =>
    apiClient.get('/categories/count', { parse: CountSchema }),
};
