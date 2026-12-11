/**
 * Tests for votesApi and the per entity vote helpers.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiClient } from './client';
import { buildListVotesApi, partVotesApi, votesApi } from './votes';
import {
  mockBuildList,
  mockCar,
  mockPart,
  mockVoteSummary,
} from '../test/mocks/api';
import type { VoteCreate, VoteRead } from '../types/Api';
import { anyParser } from '../test/utils/parser';

const makeVoteRead = (overrides: Partial<VoteRead> = {}): VoteRead => ({
  id: '66666666-6666-7666-8666-666666666666',
  user_id: '11111111-1111-7111-8111-111111111111',
  vote_type: 'upvote',
  entity_type: 'part',
  entity_id: mockPart.id,
  created_at: '2026-04-24T00:00:00Z',
  updated_at: '2026-04-24T00:00:00Z',
  ...overrides,
});

describe('votesApi (polymorphic)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('voteOnEntity forwards entity_type=part in URL', async () => {
    const body: VoteCreate = {
      vote_type: 'upvote',
      entity_type: 'part',
      entity_id: mockPart.id,
    };
    vi.mocked(apiClient.post).mockResolvedValueOnce({ data: makeVoteRead() });

    await votesApi.voteOnEntity('part', mockPart.id, body);

    expect(apiClient.post).toHaveBeenCalledWith(
      `/votes/part/${mockPart.id}`,
      body,
      { parse: anyParser() }
    );
  });

  it('voteOnEntity forwards entity_type=build_list in URL', async () => {
    const body: VoteCreate = {
      vote_type: 'downvote',
      entity_type: 'build_list',
      entity_id: mockBuildList.id,
    };
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      data: makeVoteRead({
        vote_type: 'downvote',
        entity_type: 'build_list',
        entity_id: mockBuildList.id,
      }),
    });

    await votesApi.voteOnEntity('build_list', mockBuildList.id, body);

    expect(apiClient.post).toHaveBeenCalledWith(
      `/votes/build_list/${mockBuildList.id}`,
      body,
      { parse: anyParser() }
    );
  });

  it('voteOnEntity forwards entity_type=car_generation in URL', async () => {
    const body: VoteCreate = {
      vote_type: 'upvote',
      entity_type: 'car_generation',
      entity_id: mockCar.id,
    };
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      data: makeVoteRead({
        entity_type: 'car_generation',
        entity_id: mockCar.id,
      }),
    });

    await votesApi.voteOnEntity('car_generation', mockCar.id, body);

    expect(apiClient.post).toHaveBeenCalledWith(
      `/votes/car_generation/${mockCar.id}`,
      body,
      { parse: anyParser() }
    );
  });

  it('removeVote DELETEs /votes/:entityType/:entityId for part', async () => {
    vi.mocked(apiClient.delete).mockResolvedValueOnce({
      data: { message: 'Vote removed' },
    });

    await votesApi.removeVote('part', mockPart.id);

    expect(apiClient.delete).toHaveBeenCalledWith(
      `/votes/part/${mockPart.id}`,
      { parse: anyParser() }
    );
  });

  it('removeVote DELETEs /votes/:entityType/:entityId for build_list', async () => {
    vi.mocked(apiClient.delete).mockResolvedValueOnce({
      data: { message: 'Vote removed' },
    });

    await votesApi.removeVote('build_list', mockBuildList.id);

    expect(apiClient.delete).toHaveBeenCalledWith(
      `/votes/build_list/${mockBuildList.id}`,
      { parse: anyParser() }
    );
  });

  it('getVoteSummary GETs /votes/:entityType/:entityId/summary for part', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: mockVoteSummary,
    });

    const result = await votesApi.getVoteSummary('part', mockPart.id);

    expect(apiClient.get).toHaveBeenCalledWith(
      `/votes/part/${mockPart.id}/summary`,
      { parse: anyParser() }
    );
    expect(result.data).toEqual(mockVoteSummary);
  });

  it('getVoteSummary GETs /votes/:entityType/:entityId/summary for build_list', async () => {
    const buildListSummary = {
      ...mockVoteSummary,
      entity_id: mockBuildList.id,
      entity_type: 'build_list',
    };
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: buildListSummary,
    });

    const result = await votesApi.getVoteSummary(
      'build_list',
      mockBuildList.id
    );

    expect(apiClient.get).toHaveBeenCalledWith(
      `/votes/build_list/${mockBuildList.id}/summary`,
      { parse: anyParser() }
    );
    expect(result.data.entity_type).toBe('build_list');
  });

  it('getFlaggedEntities GETs /votes/admin/flagged/:entityType for part with limit param', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [] });

    await votesApi.getFlaggedEntities('part', 10);

    expect(apiClient.get).toHaveBeenCalledWith('/votes/admin/flagged/part', {
      params: { limit: 10 },
      parse: anyParser(),
    });
  });

  it('getFlaggedEntities GETs /votes/admin/flagged/:entityType for build_list without limit', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [] });

    await votesApi.getFlaggedEntities('build_list');

    expect(apiClient.get).toHaveBeenCalledWith(
      '/votes/admin/flagged/build_list',
      { params: { limit: undefined }, parse: anyParser() }
    );
  });

  it('getFlaggedEntities GETs /votes/admin/flagged/car_generation', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [] });

    await votesApi.getFlaggedEntities('car_generation', 5);

    expect(apiClient.get).toHaveBeenCalledWith(
      '/votes/admin/flagged/car_generation',
      { params: { limit: 5 }, parse: anyParser() }
    );
  });

  it('countVotes GETs /votes/count', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: { count: 42 } });

    const result = await votesApi.countVotes();

    expect(apiClient.get).toHaveBeenCalledWith('/votes/count', {
      parse: anyParser(),
    });
    expect(result.data).toEqual({ count: 42 });
  });
});

describe('partVotesApi (legacy entity-scoped wrapper)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('voteOnPart delegates to votesApi.voteOnEntity with entity_type=part', async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({ data: makeVoteRead() });

    await partVotesApi.voteOnPart(mockPart.id, { vote_type: 'upvote' });

    expect(apiClient.post).toHaveBeenCalledWith(
      `/votes/part/${mockPart.id}`,
      {
        vote_type: 'upvote',
        entity_type: 'part',
        entity_id: mockPart.id,
      },
      { parse: anyParser() }
    );
  });

  it('removeVote delegates to votesApi.removeVote with entity_type=part', async () => {
    vi.mocked(apiClient.delete).mockResolvedValueOnce({
      data: { message: 'ok' },
    });

    await partVotesApi.removeVote(mockPart.id);

    expect(apiClient.delete).toHaveBeenCalledWith(
      `/votes/part/${mockPart.id}`,
      { parse: anyParser() }
    );
  });

  it('getVoteSummary delegates to votesApi.getVoteSummary with entity_type=part', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: mockVoteSummary });

    await partVotesApi.getVoteSummary(mockPart.id);

    expect(apiClient.get).toHaveBeenCalledWith(
      `/votes/part/${mockPart.id}/summary`,
      { parse: anyParser() }
    );
  });

  it('getFlaggedParts delegates to votesApi.getFlaggedEntities with entity_type=part', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [] });

    await partVotesApi.getFlaggedParts({ limit: 3 });

    expect(apiClient.get).toHaveBeenCalledWith('/votes/admin/flagged/part', {
      params: { limit: 3 },
      parse: anyParser(),
    });
  });
});

describe('buildListVotesApi (legacy entity-scoped wrapper)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('voteOnBuildList delegates to votesApi.voteOnEntity with entity_type=build_list', async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      data: makeVoteRead({
        entity_type: 'build_list',
        entity_id: mockBuildList.id,
      }),
    });

    await buildListVotesApi.voteOnBuildList(mockBuildList.id, {
      vote_type: 'downvote',
    });

    expect(apiClient.post).toHaveBeenCalledWith(
      `/votes/build_list/${mockBuildList.id}`,
      {
        vote_type: 'downvote',
        entity_type: 'build_list',
        entity_id: mockBuildList.id,
      },
      { parse: anyParser() }
    );
  });

  it('removeVote delegates to votesApi.removeVote with entity_type=build_list', async () => {
    vi.mocked(apiClient.delete).mockResolvedValueOnce({
      data: { message: 'ok' },
    });

    await buildListVotesApi.removeVote(mockBuildList.id);

    expect(apiClient.delete).toHaveBeenCalledWith(
      `/votes/build_list/${mockBuildList.id}`,
      { parse: anyParser() }
    );
  });

  it('getFlaggedBuildLists delegates to votesApi.getFlaggedEntities with entity_type=build_list', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [] });

    await buildListVotesApi.getFlaggedBuildLists();

    expect(apiClient.get).toHaveBeenCalledWith(
      '/votes/admin/flagged/build_list',
      { params: { limit: undefined }, parse: anyParser() }
    );
  });
});
