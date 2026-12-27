/**
 * Tests for the response schemas the API modules validate bodies with.
 */

import { describe, expect, it } from 'vitest';
import {
  AnyUserReadSchema,
  BuildListReadSchema,
  BuildListReadWithVotesSchema,
  BuildLogPostReadSchema,
  CarGenerationReadSchema,
  CategoryResponseSchema,
  PartReadSchema,
  UserReadSchema,
  VoteSummarySchema,
  cursorPageSchema,
  paginatedSchema,
} from './schemas';
import {
  mockBuildList,
  mockCar,
  mockCategory,
  mockPart,
  mockUser,
  mockVoteSummary,
} from '../test/mocks/api';

describe('response schemas', () => {
  it.each([
    ['UserRead', UserReadSchema, mockUser],
    ['CarGenerationRead', CarGenerationReadSchema, mockCar],
    ['BuildListRead', BuildListReadSchema, mockBuildList],
    ['PartRead', PartReadSchema, mockPart],
    ['CategoryResponse', CategoryResponseSchema, mockCategory],
    ['VoteSummary', VoteSummarySchema, mockVoteSummary],
  ] as const)('accepts a well formed %s unchanged', (_, schema, body) => {
    expect(schema.parse(body)).toEqual(body);
  });

  it('rejects a body missing a required field', () => {
    const { username: _username, ...withoutUsername } = mockUser;
    expect(UserReadSchema.safeParse(withoutUsername).success).toBe(false);
  });

  it('rejects a field of the wrong type', () => {
    expect(
      PartReadSchema.safeParse({ ...mockPart, car_ids: 'not-a-list' }).success
    ).toBe(false);
  });

  it('keeps fields it does not name, so extra server data survives', () => {
    const withVotes = { ...mockBuildList, total_votes: 7 };
    expect(BuildListReadSchema.parse(withVotes)).toEqual(withVotes);
  });

  it('accepts optional fields left out and nullable fields sent as null', () => {
    const { description: _description, ...noDescription } = mockBuildList;
    expect(BuildListReadSchema.safeParse(noDescription).success).toBe(true);
    expect(
      BuildListReadSchema.safeParse({ ...mockBuildList, description: null })
        .success
    ).toBe(true);
  });

  it('accepts a build log post whose author was deleted', () => {
    const post = {
      id: 'p1',
      build_log_id: 'l1',
      user_id: null,
      content: 'Fitted the coilovers',
      created_at: '2026-04-24T00:00:00Z',
      updated_at: '2026-04-24T00:00:00Z',
    };
    expect(BuildLogPostReadSchema.parse(post)).toEqual(post);
  });

  it('checks the vote counts on a build list with votes', () => {
    expect(
      BuildListReadWithVotesSchema.safeParse({
        ...mockBuildList,
        upvotes: 1,
        downvotes: 0,
        total_votes: 1,
        user_vote: 'sideways',
      }).success
    ).toBe(false);
  });

  it('reads a full user where one is sent and a public one otherwise', () => {
    const { email: _email, ...publicUser } = mockUser;
    expect(AnyUserReadSchema.parse(mockUser)).toEqual(mockUser);
    expect(AnyUserReadSchema.parse(publicUser)).toEqual(publicUser);
  });

  it('validates every item of a cursor page', () => {
    const page = cursorPageSchema(PartReadSchema);
    expect(
      page.parse({
        items: [mockPart],
        next_cursor: null,
        total: null,
        total_is_lower_bound: false,
      })
    ).toEqual({
      items: [mockPart],
      next_cursor: null,
      total: null,
      total_is_lower_bound: false,
    });
    expect(
      page.safeParse({
        items: [{ ...mockPart, id: 3 }],
        next_cursor: null,
        total: null,
        total_is_lower_bound: false,
      }).success
    ).toBe(false);
  });

  it('defaults the totals an older API leaves out of a cursor page', () => {
    expect(
      cursorPageSchema(PartReadSchema).parse({ items: [], next_cursor: null })
    ).toEqual({
      items: [],
      next_cursor: null,
      total: null,
      total_is_lower_bound: false,
    });
  });

  it('validates the items and pagination of a numbered page', () => {
    const page = paginatedSchema(PartReadSchema);
    const pagination = {
      current_page: 1,
      total_pages: 1,
      total_items: 1,
      items_per_page: 20,
      has_next: false,
      has_previous: false,
    };
    expect(page.parse({ data: [mockPart], pagination })).toEqual({
      data: [mockPart],
      pagination,
    });
    expect(page.safeParse({ data: [mockPart] }).success).toBe(false);
  });
});
