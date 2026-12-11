/**
 * Build log entries, the dated progress notes attached to a build list.
 */

import { apiClient } from './client';
import type { BuildLogPostCreate, BuildLogPostUpdate } from '../types/Api';
import {
  BuildLogPostReadSchema,
  BuildLogReadPaginatedSchema,
  CountSchema,
  MessageSchema,
} from './schemas';

/** Build log and build log post endpoints. */
export const buildLogsApi = {
  getBuildLogByBuildList: (
    buildListId: string,
    skip?: number,
    limit?: number
  ) => {
    const params = new URLSearchParams();
    if (skip !== undefined) params.append('skip', skip.toString());
    if (limit !== undefined) params.append('limit', limit.toString());
    const queryString = params.toString();
    return apiClient.get(
      `/build-logs/build-list/${buildListId}${queryString ? `?${queryString}` : ''}`,
      { parse: BuildLogReadPaginatedSchema }
    );
  },
  createBuildLogPost: (buildListId: string, data: BuildLogPostCreate) =>
    apiClient.post(`/build-logs/build-list/${buildListId}/posts`, data, {
      parse: BuildLogPostReadSchema,
    }),
  updateBuildLogPost: (postId: string, data: BuildLogPostUpdate) =>
    apiClient.put(`/build-logs/posts/${postId}`, data, {
      parse: BuildLogPostReadSchema,
    }),
  deleteBuildLogPost: (postId: string) =>
    apiClient.delete(`/build-logs/posts/${postId}`, { parse: MessageSchema }),
  countBuildLogPosts: () =>
    apiClient.get('/build-logs/posts/count', { parse: CountSchema }),
};
