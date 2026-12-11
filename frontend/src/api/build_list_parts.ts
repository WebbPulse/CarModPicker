/**
 * Parts attached to a build list, including ordering and phase assignment.
 */

import { apiClient } from './client';
import type {
  BuildListPartCreate,
  BuildListPartUpdate,
  PartCreate,
} from '../types/Api';
import { z } from 'zod';
import {
  BuildListPartReadSchema,
  BuildListPartReadWithPartSchema,
  CountSchema,
} from './schemas';

/** Manages the parts attached to a build list. */
export const buildListPartsApi = {
  createPartAndAddToBuildList: (
    buildListId: string,
    partData: PartCreate,
    buildListPartData: BuildListPartCreate
  ) =>
    apiClient.post(
      `/build-list-parts/${buildListId}/create-and-add-part`,
      {
        name: partData.name,
        description: partData.description,
        image_urls: partData.image_urls,
        category_id: partData.category_id,
        car_ids: partData.car_ids ?? undefined,
        is_universal: partData.is_universal ?? false,
        part_manufacturer_id: partData.part_manufacturer_id,
        part_number: partData.part_number,
        retailer_id: partData.retailer_id,
        price_cents: partData.price_cents,
        product_url: partData.product_url,
        quantity: buildListPartData.quantity ?? 1,
        notes: buildListPartData.notes,
        build_list_phase_id: buildListPartData.build_list_phase_id ?? undefined,
      },
      { parse: BuildListPartReadWithPartSchema }
    ),
  addPartToBuildList: (
    buildListId: string,
    partId: string,
    data: BuildListPartCreate
  ) =>
    apiClient.post(
      `/build-list-parts/${buildListId}/parts/${partId}`,
      {
        ...data,
        build_list_phase_id: data.build_list_phase_id ?? undefined,
      },
      { parse: BuildListPartReadSchema }
    ),
  updateBuildListPart: (
    buildListId: string,
    partId: string,
    data: BuildListPartUpdate
  ) =>
    apiClient.put(`/build-list-parts/${buildListId}/parts/${partId}`, data, {
      parse: BuildListPartReadSchema,
    }),
  updateBuildListPartById: (
    buildListPartId: string,
    data: BuildListPartUpdate
  ) =>
    apiClient.put(`/build-list-parts/${buildListPartId}`, data, {
      parse: BuildListPartReadSchema,
    }),
  removeBuildListPart: (buildListId: string, partId: string) =>
    apiClient.delete(`/build-list-parts/${buildListId}/parts/${partId}`, {
      parse: BuildListPartReadSchema,
    }),
  deleteBuildListPartById: (buildListPartId: string) =>
    apiClient.delete(`/build-list-parts/${buildListPartId}`, {
      parse: BuildListPartReadSchema,
    }),
  getBuildListPartsBasic: (buildListId: string) =>
    apiClient.get(`/build-list-parts/${buildListId}`, {
      parse: z.array(BuildListPartReadSchema),
    }),
  getBuildListParts: (buildListId: string) =>
    apiClient.get(`/build-list-parts/${buildListId}/parts`, {
      parse: z.array(BuildListPartReadWithPartSchema),
    }),
  countBuildListsContainingPart: (partId: string) =>
    apiClient.get(`/build-list-parts/parts/${partId}/build-lists/count`, {
      parse: CountSchema,
    }),
  countBuildListParts: () =>
    apiClient.get('/build-list-parts/count', { parse: CountSchema }),
};
