/**
 * Presigned S3 upload flow for user images, plus the admin bucket usage report.
 * Uploads go straight to S3 so image bytes never pass through the API.
 */

import { apiClient } from './client';
import { z } from 'zod';
import {
  CountSchema,
  OrphanedBucketObjectsSchema,
  PurgedBucketObjectsSchema,
} from './schemas';

/** Presigned upload target plus the key the caller stores. */
export interface ImageUploadResponse {
  file_key: string;
  presigned_url: string;
  message: string;
}

/** A presigned URL for reading or writing one object. */
export interface PresignedUrlResponse {
  presigned_url: string;
  file_key: string;
}

/** Admin-only: S3 user-images bucket totals grouped by upload key prefix (entity_type). */
export interface BucketEntityTypeCountResponse {
  total: number;
  by_entity_type: Record<string, number>;
  other: number;
  /** Total stored data in GB (sum of all object sizes). */
  size_gb?: number;
}

/** Validates an upload response at the boundary. */
const ImageUploadResponseSchema: z.ZodType<ImageUploadResponse> = z.looseObject(
  {
    file_key: z.string(),
    presigned_url: z.string(),
    message: z.string(),
  }
);

/** Validates a presigned URL at the boundary. */
const PresignedUrlResponseSchema: z.ZodType<PresignedUrlResponse> =
  z.looseObject({
    presigned_url: z.string(),
    file_key: z.string(),
  });

/** Validates a delete acknowledgement at the boundary. */
const DeletedImageSchema: z.ZodType<{ message: string; file_key: string }> =
  z.looseObject({
    message: z.string(),
    file_key: z.string(),
  });

/** Validates the bucket usage report at the boundary. */
const BucketEntityTypeCountResponseSchema: z.ZodType<BucketEntityTypeCountResponse> =
  z.looseObject({
    total: z.number(),
    by_entity_type: z.record(z.string(), z.number()),
    other: z.number(),
    size_gb: z.number().exactOptional(),
  });

/** Presigned image upload and the admin bucket usage report. */
export const imageApi = {
  uploadImage: async (
    file: File,
    entityType: string,
    entityId?: string
  ): Promise<ImageUploadResponse> => {
    const formData = new FormData();
    formData.append('file', file);

    const params = new URLSearchParams();
    params.append('entity_type', entityType);
    if (entityId !== undefined) {
      params.append('entity_id', entityId.toString());
    }

    const response = await apiClient.post(
      `/images/upload?${params.toString()}`,
      formData,
      {
        headers: {
          'Content-Type': 'multipart/form-data',
        },
        parse: ImageUploadResponseSchema,
      }
    );
    return response.data;
  },

  getPresignedUrl: (
    fileKey: string,
    expiration?: number
  ): Promise<PresignedUrlResponse> => {
    const params = new URLSearchParams();
    params.append('file_key', fileKey);
    if (expiration !== undefined) {
      params.append('expiration', expiration.toString());
    }
    return apiClient
      .get(`/images/presigned-url?${params.toString()}`, {
        parse: PresignedUrlResponseSchema,
      })
      .then((response) => response.data);
  },

  deleteImage: (
    fileKey: string
  ): Promise<{ message: string; file_key: string }> => {
    const params = new URLSearchParams();
    params.append('file_key', fileKey);
    return apiClient
      .delete(`/images/delete?${params.toString()}`, {
        parse: DeletedImageSchema,
      })
      .then((response) => response.data);
  },

  countBucketObjects: () =>
    apiClient.get('/images/admin/count', { parse: CountSchema }),

  /**
   * Single S3 pass: total plus counts by standard key prefix (admin only).
   *
   * @returns The bucket total and the object count for each key prefix.
   */
  getBucketCountByEntityType: () =>
    apiClient.get('/images/admin/count-by-entity-type', {
      parse: BucketEntityTypeCountResponseSchema,
    }),

  /**
   * Dry run: list bucket object keys not referenced by any entity (admin only).
   *
   * @returns The orphaned keys with bucket and reference totals.
   */
  getOrphanedBucketObjects: () =>
    apiClient.get('/images/admin/orphaned', {
      parse: OrphanedBucketObjectsSchema,
    }),

  /**
   * Delete bucket objects not referenced by any entity (admin only). Non-destructive.
   *
   * @returns The number of objects deleted and their keys.
   */
  purgeOrphanedBucketObjects: () =>
    apiClient.post('/images/admin/purge-orphaned', undefined, {
      parse: PurgedBucketObjectsSchema,
    }),
};
