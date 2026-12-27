/**
 * Adapts CarModPicker's cursor pages to the shared paged response shape.
 */

import type { PagedResponse } from '@webbpulse/api-client';
import type { CursorPage } from '../types/Api';

/**
 * Turns a backend cursor page into the shape `useInfiniteList` reads. The
 * backend sends no total yet, so the total is null and the count renders as
 * a lower bound until the last page arrives.
 *
 * @param page - The cursor page the backend sent.
 * @returns The same rows with the cursor that reads the next page, if any.
 */
export function toPagedResponse<T>(page: CursorPage<T>): PagedResponse<T> {
  return {
    items: page.items,
    next_cursor: page.has_next ? page.next_cursor : null,
    total: null,
    total_is_lower_bound: false,
  };
}
