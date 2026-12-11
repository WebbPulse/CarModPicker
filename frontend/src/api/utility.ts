/**
 * Unauthenticated service endpoints used for health checks and smoke tests.
 */

import { apiClient } from './client';
import { StringRecordSchema, UnknownRecordSchema } from './schemas';

/** Unauthenticated root and health endpoints. */
export const utilityApi = {
  getRoot: () => apiClient.get('/', { parse: StringRecordSchema }),
  healthCheck: () => apiClient.get('/health', { parse: UnknownRecordSchema }),
};
