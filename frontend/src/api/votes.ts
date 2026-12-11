/**
 * Voting and flagging across car generations, build lists, and parts. One module
 * because every entity type shares the same vote endpoints.
 */

import { apiClient } from './client';
import type { VoteCreate } from '../types/Api';
import { z } from 'zod';
import {
  CountSchema,
  FlaggedEntitySummarySchema,
  VoteMutationResultSchema,
  VoteSummarySchema,
} from './schemas';

/** Voting and flagging across every votable entity type. */
export const votesApi = {
  voteOnEntity: (
    entityType: 'car_generation' | 'build_list' | 'part',
    entityId: string,
    data: VoteCreate
  ) =>
    apiClient.post(`/votes/${entityType}/${entityId}`, data, {
      parse: VoteMutationResultSchema,
    }),
  removeVote: (
    entityType: 'car_generation' | 'build_list' | 'part',
    entityId: string
  ) =>
    apiClient.delete(`/votes/${entityType}/${entityId}`, {
      parse: VoteMutationResultSchema,
    }),
  getVoteSummary: (
    entityType: 'car_generation' | 'build_list' | 'part',
    entityId: string
  ) =>
    apiClient.get(`/votes/${entityType}/${entityId}/summary`, {
      parse: VoteSummarySchema,
    }),
  getFlaggedEntities: (
    entityType: 'car_generation' | 'build_list' | 'part',
    limit?: number
  ) =>
    apiClient.get(`/votes/admin/flagged/${entityType}`, {
      params: { limit },
      parse: z.array(FlaggedEntitySummarySchema),
    }),
  countVotes: () => apiClient.get('/votes/count', { parse: CountSchema }),
};

/** Vote endpoints scoped to parts. */
export const partVotesApi = {
  voteOnPart: (partId: string, data: { vote_type: 'upvote' | 'downvote' }) =>
    votesApi.voteOnEntity('part', partId, {
      vote_type: data.vote_type,
      entity_type: 'part',
      entity_id: partId,
    }),
  removeVote: (partId: string) => votesApi.removeVote('part', partId),
  getVoteSummary: (partId: string) => votesApi.getVoteSummary('part', partId),
  getFlaggedParts: (params?: { limit?: number }) =>
    votesApi.getFlaggedEntities('part', params?.limit),
};

/** Vote endpoints scoped to build lists. */
export const buildListVotesApi = {
  voteOnBuildList: (
    buildListId: string,
    data: { vote_type: 'upvote' | 'downvote' }
  ) =>
    votesApi.voteOnEntity('build_list', buildListId, {
      vote_type: data.vote_type,
      entity_type: 'build_list',
      entity_id: buildListId,
    }),
  removeVote: (buildListId: string) =>
    votesApi.removeVote('build_list', buildListId),
  getVoteSummary: (buildListId: string) =>
    votesApi.getVoteSummary('build_list', buildListId),
  getFlaggedBuildLists: (params?: { limit?: number }) =>
    votesApi.getFlaggedEntities('build_list', params?.limit),
};
