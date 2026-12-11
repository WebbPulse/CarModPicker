/**
 * Labor estimate rows on a build list. Estimates are created through the phase
 * endpoints, so only update and delete live here.
 */

import { apiClient } from './client';
import type { BuildListLaborEstimateUpdate } from '../types/Api';
import { BuildListLaborEstimateReadSchema } from './schemas';

/** Update and delete for build list labor estimates. */
export const buildListLaborEstimatesApi = {
  updateLaborEstimate: (
    laborEstimateId: string,
    data: BuildListLaborEstimateUpdate
  ) =>
    apiClient.put(`/build-list-labor-estimates/${laborEstimateId}`, data, {
      parse: BuildListLaborEstimateReadSchema,
    }),
  deleteLaborEstimate: (laborEstimateId: string) =>
    apiClient.delete(`/build-list-labor-estimates/${laborEstimateId}`, {
      parse: BuildListLaborEstimateReadSchema,
    }),
};
