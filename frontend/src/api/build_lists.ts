/**
 * Build lists: the user-owned collections of parts that anchor most of the app.
 */

import { apiClient } from './client';
import type {
  BuildListCreate,
  BuildListLaborEstimateCreate,
  BuildListPhaseCreate,
  BuildListUpdate,
  CursorParams,
} from '../types/Api';
import { z } from 'zod';
import {
  BuildListLaborEstimateReadSchema,
  BuildListPhaseReadSchema,
  BuildListReadSchema,
  BuildListReadWithVotesSchema,
  CountSchema,
  cursorPageSchema,
  paginatedSchema,
} from './schemas';

/** Build list lookup, creation, and editing. */
export const buildListsApi = {
  createBuildList: (data: BuildListCreate) =>
    apiClient.post('/build-lists/', data, { parse: BuildListReadSchema }),
  getBuildList: (buildListId: string) =>
    apiClient.get(`/build-lists/${buildListId}`, {
      parse: BuildListReadSchema,
    }),
  updateBuildList: (buildListId: string, data: BuildListUpdate) =>
    apiClient.put(`/build-lists/${buildListId}`, data, {
      parse: BuildListReadSchema,
    }),
  deleteBuildList: (buildListId: string) =>
    apiClient.delete(`/build-lists/${buildListId}`, {
      parse: BuildListReadSchema,
    }),

  listBuildLists: (params?: CursorParams) =>
    apiClient.get('/build-lists', {
      params,
      parse: cursorPageSchema(BuildListReadSchema),
    }),
  getBuildListsWithVotes: (params?: {
    skip?: number;
    limit?: number;
    search?: string;
    car_id?: string;
    car_ids?: string[];
    owner_id?: string;
    min_cost_cents?: number;
    max_cost_cents?: number;
    sort?: 'votes' | 'votes_asc' | 'price_asc' | 'price_desc';
  }) =>
    apiClient.get('/build-lists/with-votes', {
      params,
      parse: paginatedSchema(BuildListReadWithVotesSchema),
    }),
  getBuildListsByCar: (
    carId: string,
    params?: { skip?: number; limit?: number; search?: string }
  ) =>
    apiClient.get(`/build-lists/car/${carId}`, {
      params,
      parse: paginatedSchema(BuildListReadSchema),
    }),
  getBuildListsByUser: (
    userId: string,
    params?: { skip?: number; limit?: number }
  ) =>
    apiClient.get(`/build-lists/user/${userId}`, {
      params,
      parse: z.array(BuildListReadSchema),
    }),

  countBuildLists: () =>
    apiClient.get('/build-lists/count', { parse: CountSchema }),

  copyBuildList: (buildListId: string, newName?: string) =>
    apiClient.post(
      `/build-lists/${buildListId}/copy`,
      {
        new_name: newName || null,
      },
      { parse: BuildListReadSchema }
    ),

  getPhases: (buildListId: string) =>
    apiClient.get(`/build-lists/${buildListId}/phases`, {
      parse: z.array(BuildListPhaseReadSchema),
    }),
  createPhase: (buildListId: string, data: BuildListPhaseCreate) =>
    apiClient.post(`/build-lists/${buildListId}/phases`, data, {
      parse: BuildListPhaseReadSchema,
    }),

  getLaborEstimates: (buildListId: string) =>
    apiClient.get(`/build-lists/${buildListId}/labor-estimates`, {
      parse: z.array(BuildListLaborEstimateReadSchema),
    }),
  createLaborEstimate: (
    buildListId: string,
    data: BuildListLaborEstimateCreate
  ) =>
    apiClient.post(`/build-lists/${buildListId}/labor-estimates`, data, {
      parse: BuildListLaborEstimateReadSchema,
    }),

  appendBuildListImages: (buildListId: string, fileKeys: string[]) =>
    apiClient.post(
      `/build-lists/${buildListId}/append-images`,
      {
        file_keys: fileKeys,
      },
      { parse: BuildListReadSchema }
    ),
  removeBuildListImage: (buildListId: string, imageIndex: number) =>
    apiClient.delete(`/build-lists/${buildListId}/images/${imageIndex}`, {
      parse: BuildListReadSchema,
    }),
  setBuildListPrimaryImage: (buildListId: string, index: number) =>
    apiClient.patch(
      `/build-lists/${buildListId}/primary-image`,
      { index },
      { parse: BuildListReadSchema }
    ),
};
