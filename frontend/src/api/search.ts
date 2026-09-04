// Search domain API. Mirrors backend endpoints/search.py.
// Extracted from services/Api.ts (lines 919-938) per Phase 6 D-22.
//
// Co-located response types per D-04 (these are not pydantic-generated; they
// describe the bespoke search-result envelope produced by the search router).
import { apiClient } from './client';
import type {
  BuildListRead,
  CursorPage,
  PartRead,
  UserRead,
} from '../types/Api';

export interface SearchResults {
  build_lists: CursorPage<BuildListRead>;
  users: CursorPage<UserRead>;
  parts: CursorPage<PartRead>;
  query: string;
}

export interface SearchParams {
  q: string;
  limit?: number;
  build_lists_cursor?: string | null;
  users_cursor?: string | null;
  parts_cursor?: string | null;
}

export const searchApi = {
  search: (params: SearchParams) =>
    apiClient.get<SearchResults>('/search/', { params }),
};
