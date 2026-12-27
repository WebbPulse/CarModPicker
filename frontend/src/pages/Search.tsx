import type React from 'react';
import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import BuildListItem from '../components/buildLists/BuildListItem';
import PageHeader from '../components/layout/PageHeader';
import PartListItem from '../components/parts/PartListItem';
import SearchSection from '../components/search/SearchSection';
import { ErrorAlert } from '../components/ui/alert';
import { Button, Input, Spinner } from '@webbpulse/ui';
import { Card } from '../components/ui/card';
import UserCard from '../components/users/UserCard';
import { SEARCH_RESULTS_LIMIT } from '../constants';
import useApiRequest from '../hooks/UseApiRequest';
import { useDocumentMeta } from '../lib/documentMeta';
import {
  searchApi,
  type SearchCategory,
  type SearchParams,
  type SearchResults,
} from '../api/search';
const SECTION_ORDER: SearchCategory[] = ['build_lists', 'parts', 'users'];

/**
 * Orders the categories by how many matches each has, largest first.
 *
 * @param results - The first page of results.
 * @returns The categories in display order.
 */
const orderSections = (results: SearchResults): SearchCategory[] => {
  const size = (category: SearchCategory): number =>
    results[category].total ?? results[category].items.length;
  return [...SECTION_ORDER].sort((a, b) => size(b) - size(a));
};

const fetchSearchResultsRequestFn = (params: SearchParams) =>
  searchApi.search(params);

/**
 * Site search page. The query lives in the URL, so a search is shareable and
 * survives reload, and results cover build lists, parts and users, each
 * scrolled by its own cursor.
 *
 * @returns The search page.
 */
function Search() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [searchTerm, setSearchTerm] = useState(
    () => searchParams.get('q') || ''
  );

  const queryFromUrl = (searchParams.get('q') || '').trim();
  useDocumentMeta({
    title: queryFromUrl ? `Search: ${queryFromUrl}` : 'Search',
    description: queryFromUrl
      ? `Search results on CarModPicker for "${queryFromUrl}": builds, parts and users matching your query.`
      : 'Search CarModPicker for builds, parts and users across the community.',
    canonicalPath: '/search',
  });

  const [results, setResults] = useState<SearchResults | null>(null);

  const {
    data: searchResults,
    error,
    executeRequest: performSearch,
  } = useApiRequest(fetchSearchResultsRequestFn);

  const handleSearch = useCallback(() => {
    const query = searchTerm.trim();
    if (query) setSearchParams({ q: query });
  }, [searchTerm, setSearchParams]);

  useEffect(() => {
    const trimmed = searchTerm.trim();
    const timer = setTimeout(() => {
      if (trimmed) {
        setSearchParams({ q: trimmed });
      } else {
        setSearchParams({});
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [searchTerm, setSearchParams]);

  const [syncedQuery, setSyncedQuery] = useState<string | null>(null);

  if (syncedQuery !== queryFromUrl) {
    setSyncedQuery(queryFromUrl);
    setResults(null);
    if (queryFromUrl) {
      setSearchTerm((prev) =>
        prev.trim() === queryFromUrl ? prev : queryFromUrl
      );
    }
  }

  if (results === null && searchResults?.query === queryFromUrl) {
    setResults(searchResults);
  }

  useEffect(() => {
    if (queryFromUrl) {
      void performSearch({ q: queryFromUrl, limit: SEARCH_RESULTS_LIMIT });
    }
  }, [queryFromUrl, performSearch]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      handleSearch();
    }
  };

  const renderSection = (page: SearchResults, category: SearchCategory) => {
    const readPage = async (cursors: Partial<SearchParams>) =>
      (
        await searchApi.search({
          q: page.query,
          limit: SEARCH_RESULTS_LIMIT,
          ...cursors,
        })
      ).data;
    const key = `${category}:${page.query}`;
    const queryKey = ['search', category, page.query];
    switch (category) {
      case 'build_lists':
        return (
          <SearchSection
            key={key}
            label="Build Lists"
            queryKey={queryKey}
            firstPage={page.build_lists}
            fetchNextPage={async (cursor) =>
              (await readPage({ build_lists_cursor: cursor })).build_lists
            }
            renderItem={(buildList) => (
              <BuildListItem key={buildList.id} buildList={buildList} />
            )}
          />
        );
      case 'parts':
        return (
          <SearchSection
            key={key}
            label="Parts"
            queryKey={queryKey}
            firstPage={page.parts}
            fetchNextPage={async (cursor) =>
              (await readPage({ parts_cursor: cursor })).parts
            }
            renderItem={(part) => <PartListItem key={part.id} part={part} />}
          />
        );
      case 'users':
        return (
          <SearchSection
            key={key}
            label="Users"
            queryKey={queryKey}
            firstPage={page.users}
            fetchNextPage={async (cursor) =>
              (await readPage({ users_cursor: cursor })).users
            }
            renderItem={(user) => <UserCard key={user.id} user={user} />}
          />
        );
    }
  };

  const hasNoResults =
    results !== null &&
    SECTION_ORDER.every((category) => results[category].items.length === 0);

  return (
    <div className="container mx-auto px-4 py-8">
      <PageHeader title="Search" />

      <Card className="mb-8">
        <div className="flex gap-4">
          <div className="flex-1">
            <Input
              type="text"
              placeholder="Search build lists, parts and users..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              onKeyDown={handleKeyDown}
              className="w-full"
            />
          </div>
          <Button
            type="button"
            onClick={handleSearch}
            className="bg-info hover:bg-info/90 text-white"
          >
            Search
          </Button>
        </div>
      </Card>

      {queryFromUrl && results === null && !error && (
        <Card>
          <div className="flex justify-center py-8">
            <Spinner className="flex justify-center" />
          </div>
        </Card>
      )}

      {queryFromUrl && results === null && error && (
        <Card>
          <ErrorAlert message={`Search failed: ${error}`} />
        </Card>
      )}

      {results !== null && (
        <>
          {orderSections(results).map((category) =>
            renderSection(results, category)
          )}

          {hasNoResults && (
            <Card>
              <div className="text-center py-12">
                <p className="text-xl text-muted-foreground mb-2">
                  No results found for "{results.query}"
                </p>
                <p className="text-muted-foreground">
                  Try different search terms or check your spelling.
                </p>
              </div>
            </Card>
          )}
        </>
      )}

      {!queryFromUrl && (
        <Card>
          <div className="text-center py-12">
            <p className="text-xl text-muted-foreground mb-2">
              Enter a search term to find build lists, parts and users
            </p>
            <p className="text-muted-foreground">
              Search across names and descriptions
            </p>
          </div>
        </Card>
      )}
    </div>
  );
}

export default Search;
