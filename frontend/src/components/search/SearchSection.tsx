/**
 * One category of search results, scrolled in its own pane so a long category
 * never pushes the next one out of reach.
 */

import { useState, type Key, type ReactNode } from 'react';
import { errorMessage } from '@webbpulse/api-client';
import { Count, useInfiniteList } from '@webbpulse/api-client/react';
import { Button, Spinner } from '@webbpulse/ui';
import { useMountKey } from '../../hooks/useMountKey';
import type { CursorPage } from '../../types/Api';
import SectionHeader from '../layout/SectionHeader';
import { ErrorAlert } from '../ui/alert';
import { Card } from '../ui/card';

/** Props for SearchSection. */
export interface SearchSectionProps<T extends { id: Key }> {
  /** The category's heading, such as "Build Lists". */
  label: string;
  /** Identifies the category and the query its rows belong to. */
  queryKey: readonly string[];
  /** Page one, which the search response carries for every category. */
  firstPage: CursorPage<T>;
  /** Reads the page a cursor points at. */
  fetchNextPage: (cursor: string) => Promise<CursorPage<T>>;
  renderItem: (item: T) => ReactNode;
}

/**
 * A category's heading with its real total, and its rows, reading the next page
 * as the end of the pane scrolls into view.
 *
 * @returns The category's card.
 */
function SearchSection<T extends { id: Key }>({
  label,
  queryKey,
  firstPage,
  fetchNextPage,
  renderItem,
}: SearchSectionProps<T>) {
  const mountKey = useMountKey();
  const [pane, setPane] = useState<HTMLDivElement | null>(null);
  const list = useInfiniteList<T>({
    queryKey: [...queryKey, mountKey],
    fetchPage: (cursor) =>
      cursor === undefined ? Promise.resolve(firstPage) : fetchNextPage(cursor),
    root: pane,
    enabled: pane !== null,
  });
  const items = list.items ?? firstPage.items;

  return (
    <Card className="mb-6">
      <SectionHeader
        title={
          <>
            {label} (
            <Count
              total={list.total ?? firstPage.total}
              totalIsLowerBound={
                list.total === null
                  ? firstPage.total_is_lower_bound
                  : list.totalIsLowerBound
              }
              loadedCount={items.length}
              hasMore={
                list.items === null
                  ? firstPage.next_cursor !== null
                  : list.hasMore
              }
            />
            )
          </>
        }
      />
      <div ref={setPane} className="max-h-[70vh] overflow-y-auto">
        {items.length === 0 ? (
          <div className="text-center py-8 text-muted-foreground">
            <p>No {label.toLowerCase()} found.</p>
          </div>
        ) : (
          <div className="tile-grid-compact">
            {items.map((item) => renderItem(item))}
          </div>
        )}
        <div ref={list.sentinelRef} />
        {list.isFetchingNext && (
          <div className="flex justify-center py-4">
            <Spinner />
          </div>
        )}
        {list.error != null && (
          <div className="space-y-3 py-4">
            <ErrorAlert
              message={errorMessage(list.error, 'Could not load more results.')}
            />
            <Button
              variant="secondary"
              size="sm"
              onClick={list.hasMore ? list.retry : list.refetch}
            >
              Try again
            </Button>
          </div>
        )}
      </div>
    </Card>
  );
}

export default SearchSection;
