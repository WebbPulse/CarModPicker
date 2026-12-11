/**
 * Retailer lookup and the per-retailer listings that back part pricing.
 */

import { apiClient } from './client';
import { CountSchema } from './schemas';

/** Retailer lookup and their part listings. */
export const retailersApi = {
  countRetailers: () =>
    apiClient.get('/retailers/count', { parse: CountSchema }),
};
