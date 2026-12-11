/**
 * Phases that group a build list's parts. Phases are created through the build
 * list endpoints, so only update and delete live here.
 */

import { apiClient } from './client';
import type { BuildListPhaseUpdate } from '../types/Api';
import { BuildListPhaseReadSchema } from './schemas';

/** Update and delete for build list phases. */
export const buildListPhasesApi = {
  updatePhase: (phaseId: string, data: BuildListPhaseUpdate) =>
    apiClient.put(`/build-list-phases/${phaseId}`, data, {
      parse: BuildListPhaseReadSchema,
    }),
  deletePhase: (phaseId: string) =>
    apiClient.delete(`/build-list-phases/${phaseId}`, {
      parse: BuildListPhaseReadSchema,
    }),
};
