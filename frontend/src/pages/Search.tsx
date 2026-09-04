import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { useSearchParams } from 'react-router-dom';
import BuildListItem from '../components/buildLists/BuildListItem';
import PageHeader from '../components/layout/PageHeader';
import SectionHeader from '../components/layout/SectionHeader';
import { ErrorAlert } from '../components/ui/alert';
import { Button } from '../components/ui/button';
import { Card } from '../components/ui/card';
import { Input } from '../components/ui/input';
import Spinner from '../components/ui/spinner';
import UserCard from '../components/users/UserCard';
import { SEARCH_INITIAL_LIMITS, SEARCH_RESULTS_LIMIT } from '../constants';
import useApiRequest from '../hooks/UseApiRequest';
import { useDocumentMeta } from '../hooks/useDocumentMeta';
import { searchApi } from '../services/Api';
import type { SearchParams } from '../api/search';
import type { BuildListRead, UserRead } from '../types/Api';

type SearchSection = 'build_lists' | 'users';

const fetchSearchResultsRequestFn = (params: SearchParams) =>
  searchApi.search(params);

function Search() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [searchTerm, setSearchTerm] = useState(
    () => searchParams.get('q') || ''
  );

  const queryFromUrl = searchParams.get('q') || '';
  useDocumentMeta({
    title: queryFromUrl ? `Search: ${queryFromUrl}` : 'Search',
    description: queryFromUrl
      ? `Search results on CarModPicker for "${queryFromUrl}" — builds and users matching your query.`
      : 'Search CarModPicker for builds and users across the community.',
    canonicalPath: '/search',
  });

  // Track accumulated results and pagination state for each category
  const [buildLists, setBuildLists] = useState<BuildListRead[]>([]);
  const [users, setUsers] = useState<UserRead[]>([]);
  const [displayedCounts, setDisplayedCounts] = useState<{
    build_lists: number;
    users: number;
  }>({
    build_lists: 0,
    users: 0,
  });
  const [pagination, setPagination] = useState<{
    build_lists: { has_next: boolean; next_cursor: string | null };
    users: { has_next: boolean; next_cursor: string | null };
  } | null>(null);
  const loadMoreSectionRef = useRef<SearchSection | null>(null);
  const [currentQuery, setCurrentQuery] = useState<string>(
    () => searchParams.get('q') || ''
  );

  const sortedSections = useMemo(() => {
    const sections: SearchSection[] = ['build_lists', 'users'];
    const counts = {
      build_lists: buildLists.length,
      users: users.length,
    };
    return [...sections].sort((a, b) => counts[b] - counts[a]);
  }, [buildLists.length, users.length]);

  const {
    data: searchResults,
    isLoading,
    error,
    executeRequest: performSearch,
  } = useApiRequest(fetchSearchResultsRequestFn);

  const handleSearch = useCallback(() => {
    if (searchTerm.trim()) {
      const query = searchTerm.trim();
      setSearchParams({ q: query });
      setCurrentQuery(query);
      // Reset accumulated results for new search
      setBuildLists([]);
      setUsers([]);
      setDisplayedCounts({
        build_lists: 0,
        users: 0,
      });
      setPagination(null);
      loadMoreSectionRef.current = null;
      void performSearch({ q: query, limit: SEARCH_RESULTS_LIMIT });
    }
  }, [searchTerm, setSearchParams, performSearch]);

  // Live search: debounce search as user types (300ms delay)
  useEffect(() => {
    const trimmed = searchTerm.trim();
    const timer = setTimeout(() => {
      if (trimmed) {
        setSearchParams({ q: trimmed });
      } else {
        setSearchParams({});
        setCurrentQuery('');
        setBuildLists([]);
        setUsers([]);
        setDisplayedCounts({
          build_lists: 0,
          users: 0,
        });
        setPagination(null);
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [searchTerm, setSearchParams]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      handleSearch();
    }
  };

  // Load more results for a specific category
  const loadMore = useCallback(
    (category: SearchSection) => {
      if (!pagination || !currentQuery) return;

      // Check if we have more results already fetched that we haven't displayed
      const currentDisplayed = displayedCounts[category];
      const allResults: BuildListRead[] | UserRead[] =
        category === 'build_lists' ? buildLists : users;

      // If we have more results already fetched, just increase the displayed count
      if (currentDisplayed < allResults.length) {
        setDisplayedCounts((prev) => ({
          ...prev,
          [category]: Math.min(
            currentDisplayed + SEARCH_INITIAL_LIMITS[category],
            allResults.length
          ),
        }));
      } else if (pagination[category].has_next) {
        const nextCursor = pagination[category].next_cursor;
        if (!nextCursor) return;
        loadMoreSectionRef.current = category;
        void performSearch({
          q: currentQuery,
          limit: SEARCH_RESULTS_LIMIT,
          [`${category}_cursor`]: nextCursor,
        });
      }
    },
    [
      pagination,
      currentQuery,
      performSearch,
      displayedCounts,
      buildLists,
      users,
    ]
  );

  useEffect(() => {
    if (!searchResults) return;
    setCurrentQuery(searchResults.query);

    const loadMoreSection = loadMoreSectionRef.current;
    loadMoreSectionRef.current = null;

    const buildListItems = searchResults.build_lists.items ?? [];
    const userItems = searchResults.users.items ?? [];
    const buildListsPage = {
      has_next: searchResults.build_lists.has_next ?? false,
      next_cursor: searchResults.build_lists.next_cursor ?? null,
    };
    const usersPage = {
      has_next: searchResults.users.has_next ?? false,
      next_cursor: searchResults.users.next_cursor ?? null,
    };

    if (loadMoreSection === 'build_lists') {
      setBuildLists((prev) => {
        const newList = [...prev, ...buildListItems];
        setDisplayedCounts((prevCounts) => ({
          ...prevCounts,
          build_lists: Math.min(
            prevCounts.build_lists + SEARCH_INITIAL_LIMITS.build_lists,
            newList.length
          ),
        }));
        return newList;
      });
      setPagination((prev) => ({
        build_lists: buildListsPage,
        users: prev?.users ?? usersPage,
      }));
      return;
    }

    if (loadMoreSection === 'users') {
      setUsers((prev) => {
        const newList = [...prev, ...userItems];
        setDisplayedCounts((prevCounts) => ({
          ...prevCounts,
          users: Math.min(
            prevCounts.users + SEARCH_INITIAL_LIMITS.users,
            newList.length
          ),
        }));
        return newList;
      });
      setPagination((prev) => ({
        build_lists: prev?.build_lists ?? buildListsPage,
        users: usersPage,
      }));
      return;
    }

    setBuildLists(buildListItems);
    setUsers(userItems);
    setDisplayedCounts({
      build_lists: Math.min(
        SEARCH_INITIAL_LIMITS.build_lists,
        buildListItems.length
      ),
      users: Math.min(SEARCH_INITIAL_LIMITS.users, userItems.length),
    });
    setPagination({ build_lists: buildListsPage, users: usersPage });
  }, [searchResults]);

  // Perform search when query param changes (e.g., from URL)
  useEffect(() => {
    const query = searchParams.get('q');
    if (query && query.trim()) {
      setSearchTerm(query);
      setCurrentQuery(query);
      // Reset accumulated results
      setBuildLists([]);
      setUsers([]);
      setDisplayedCounts({
        build_lists: 0,
        users: 0,
      });
      setPagination(null);
      loadMoreSectionRef.current = null;
      void performSearch({
        q: query.trim(),
        limit: SEARCH_RESULTS_LIMIT,
      });
    }
  }, [searchParams, performSearch]);

  return (
    <div className="container mx-auto px-4 py-8">
      <PageHeader title="Search" />

      {/* Search Input */}
      <Card className="mb-8">
        <div className="flex gap-4">
          <div className="flex-1">
            <Input
              type="text"
              placeholder="Search build lists and users..."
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

      {/* Loading State */}
      {isLoading && (
        <Card>
          <div className="flex justify-center py-8">
            <Spinner />
          </div>
        </Card>
      )}

      {/* Error State */}
      {error && !isLoading && (
        <Card>
          <ErrorAlert message={`Search failed: ${error}`} />
        </Card>
      )}

      {/* Search Results (including "no results" state when currentQuery is set) */}
      {!isLoading && !error && currentQuery && (
        <>
          {sortedSections.map((section) => {
            if (section === 'build_lists') {
              return (
                <Card key="build_lists" className="mb-6">
                  <SectionHeader
                    title={`Build Lists (${buildLists.length}${pagination?.build_lists.has_next ? '+' : ''})`}
                  />
                  {buildLists.length === 0 ? (
                    <div className="text-center py-8 text-muted-foreground">
                      <p>No build lists found.</p>
                    </div>
                  ) : (
                    <>
                      <div className="tile-grid-compact">
                        {buildLists
                          .slice(
                            0,
                            displayedCounts.build_lists ||
                              Math.min(
                                SEARCH_INITIAL_LIMITS.build_lists,
                                buildLists.length
                              )
                          )
                          .map((buildList) => (
                            <BuildListItem
                              key={buildList.id}
                              buildList={buildList}
                            />
                          ))}
                      </div>
                      {(pagination?.build_lists.has_next ||
                        displayedCounts.build_lists < buildLists.length) && (
                        <div className="mt-6 flex justify-center">
                          <Button
                            type="button"
                            onClick={() => loadMore('build_lists')}
                            disabled={isLoading}
                          >
                            {isLoading ? 'Loading...' : 'Load More Build Lists'}
                          </Button>
                        </div>
                      )}
                    </>
                  )}
                </Card>
              );
            }

            return (
              <Card key="users" className="mb-6">
                <SectionHeader
                  title={`Users (${users.length}${pagination?.users.has_next ? '+' : ''})`}
                />
                {users.length === 0 ? (
                  <div className="text-center py-8 text-muted-foreground">
                    <p>No users found.</p>
                  </div>
                ) : (
                  <>
                    <div className="tile-grid-compact">
                      {users
                        .slice(
                          0,
                          displayedCounts.users ||
                            Math.min(SEARCH_INITIAL_LIMITS.users, users.length)
                        )
                        .map((user) => (
                          <UserCard key={user.id} user={user} />
                        ))}
                    </div>
                    {(pagination?.users.has_next ||
                      displayedCounts.users < users.length) && (
                      <div className="mt-6 flex justify-center">
                        <Button
                          type="button"
                          onClick={() => loadMore('users')}
                          disabled={isLoading}
                        >
                          {isLoading ? 'Loading...' : 'Load More Users'}
                        </Button>
                      </div>
                    )}
                  </>
                )}
              </Card>
            );
          })}

          {/* No Results Message */}
          {buildLists.length === 0 && users.length === 0 && currentQuery && (
            <Card>
              <div className="text-center py-12">
                <p className="text-xl text-muted-foreground mb-2">
                  No results found for "{currentQuery}"
                </p>
                <p className="text-muted-foreground">
                  Try different search terms or check your spelling.
                </p>
              </div>
            </Card>
          )}
        </>
      )}

      {/* Initial State (no search performed yet or search cleared) */}
      {!isLoading && !error && !currentQuery && (
        <Card>
          <div className="text-center py-12">
            <p className="text-xl text-muted-foreground mb-2">
              Enter a search term to find build lists and users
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
