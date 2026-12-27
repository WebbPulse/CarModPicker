/**
 * Tests for toPagedResponse.
 */

import { describe, expect, it } from 'vitest';
import { formatCount } from '@webbpulse/api-client';
import { toPagedResponse } from './pagedResponse';

describe('toPagedResponse', () => {
  it('keeps the next cursor while the backend says more pages remain', () => {
    expect(
      toPagedResponse({ items: [1, 2], next_cursor: 'c2', has_next: true })
    ).toEqual({
      items: [1, 2],
      next_cursor: 'c2',
      total: null,
      total_is_lower_bound: false,
    });
  });

  it('drops a stale cursor on the last page', () => {
    expect(
      toPagedResponse({ items: [1], next_cursor: 'stale', has_next: false })
        .next_cursor
    ).toBeNull();
  });

  it('leaves the total unknown so the count renders as a lower bound', () => {
    const page = toPagedResponse({
      items: [1, 2, 3],
      next_cursor: 'c2',
      has_next: true,
    });
    expect(
      formatCount(
        {
          total: page.total,
          totalIsLowerBound: page.total_is_lower_bound,
          loadedCount: page.items.length,
          hasMore: page.next_cursor !== null,
        },
        'en-US'
      )
    ).toBe('3+');
  });
});
