import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

import { apiClient, type ApiRequestConfig } from '../api/client';
import type { SearchResults } from '../api/search';
import {
  mockBuildList,
  mockCar,
  mockPart,
  mockUser,
  mockVoteSummary,
} from '../test/mocks/api';
import { mockUseAuth } from '../test/utils/test-mocks';

vi.mock('../hooks/useAuth', () => ({
  useAuth: () => mockUseAuth(),
}));

import Search from './Search';
import { objectContaining } from '../test/matchers';

const searchResults: SearchResults = {
  query: 'honda',
  build_lists: {
    items: [mockBuildList],
    next_cursor: null,
    total: 1,
    total_is_lower_bound: false,
  },
  users: {
    items: [mockUser],
    next_cursor: null,
    total: 1,
    total_is_lower_bound: false,
  },
  parts: {
    items: [mockPart],
    next_cursor: 'parts-cursor-1',
    total: 2,
    total_is_lower_bound: false,
  },
};

const secondPartsPage: SearchResults = {
  query: 'honda',
  build_lists: {
    items: [mockBuildList],
    next_cursor: null,
    total: 1,
    total_is_lower_bound: false,
  },
  users: {
    items: [mockUser],
    next_cursor: null,
    total: 1,
    total_is_lower_bound: false,
  },
  parts: {
    items: [{ ...mockPart, id: 'part-2', name: 'Second Part' }],
    next_cursor: null,
    total: null,
    total_is_lower_bound: false,
  },
};

const emptyResults: SearchResults = {
  query: 'missing',
  build_lists: {
    items: [],
    next_cursor: null,
    total: 0,
    total_is_lower_bound: false,
  },
  users: {
    items: [],
    next_cursor: null,
    total: 0,
    total_is_lower_bound: false,
  },
  parts: {
    items: [],
    next_cursor: null,
    total: 0,
    total_is_lower_bound: false,
  },
};

const routeGet = (
  search: (
    params: Record<string, unknown>
  ) => SearchResults | Promise<SearchResults>
) => {
  vi.mocked(apiClient.get).mockImplementation(
    (path: string, config?: ApiRequestConfig) => {
      if (path === '/search') {
        const params = (config?.params ?? {}) as Record<string, unknown>;
        return Promise.resolve().then(async () => ({
          data: await search(params),
        }));
      }
      if (path.startsWith('/car-generations/')) {
        return Promise.resolve({ data: mockCar });
      }
      return Promise.resolve({ data: mockVoteSummary });
    }
  );
};

const renderSearch = () =>
  render(
    <MemoryRouter initialEntries={['/search?q=honda']}>
      <Search />
    </MemoryRouter>
  );

const searchCalls = (): unknown[] =>
  vi
    .mocked(apiClient.get)
    .mock.calls.filter(([path]) => path === '/search')
    .map(([, config]) => config?.params);

describe('Search page', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUseAuth.mockReturnValue({
      isAuthenticated: false,
      user: null,
      isLoading: false,
      setUser: vi.fn(),
      logout: vi.fn(),
      reloadUser: vi.fn(),
    });
  });

  it('renders the initial empty state when no query is in the URL', () => {
    render(
      <MemoryRouter initialEntries={['/search']}>
        <Search />
      </MemoryRouter>
    );
    expect(
      screen.getByRole('heading', { name: /^search$/i })
    ).toBeInTheDocument();
    expect(
      screen.getByText(/enter a search term to find build lists/i)
    ).toBeInTheDocument();
    expect(
      screen.getByPlaceholderText(/search build lists, parts and users/i)
    ).toBeInTheDocument();
  });

  it('renders build lists, parts and users from the cursor paged response', async () => {
    routeGet(() => searchResults);

    render(
      <MemoryRouter initialEntries={['/search?q=honda']}>
        <Search />
      </MemoryRouter>
    );

    expect(await screen.findByText(mockBuildList.name)).toBeInTheDocument();
    expect(screen.getByText(mockPart.name)).toBeInTheDocument();
    expect(screen.getByText(mockUser.username)).toBeInTheDocument();
    expect(screen.getByText('Parts (2)')).toBeInTheDocument();
    expect(vi.mocked(apiClient.get)).toHaveBeenCalledWith(
      '/search',
      objectContaining({
        params: objectContaining({ q: 'honda' }),
      })
    );
  });

  it('reads the next page of one category at its end and stops on the last', async () => {
    routeGet((params) =>
      params['parts_cursor'] === 'parts-cursor-1'
        ? secondPartsPage
        : searchResults
    );

    renderSearch();

    expect(await screen.findByText('Second Part')).toBeInTheDocument();
    expect(screen.getByText(mockPart.name)).toBeInTheDocument();
    expect(screen.getByText('Parts (2)')).toBeInTheDocument();
    expect(screen.getAllByText(mockBuildList.name)).toHaveLength(1);
    expect(searchCalls()).toEqual([
      objectContaining({ q: 'honda' }),
      objectContaining({ q: 'honda', parts_cursor: 'parts-cursor-1' }),
    ]);
  });

  it('renders a lower-bound total as "N+"', async () => {
    routeGet(() => ({
      ...searchResults,
      parts: {
        items: [mockPart],
        next_cursor: null,
        total: 500,
        total_is_lower_bound: true,
      },
    }));

    renderSearch();

    expect(await screen.findByText('Parts (500+)')).toBeInTheDocument();
  });

  it('keeps the loaded rows and offers a retry when a later page fails', async () => {
    const failing = { current: true };
    routeGet((params) => {
      if (params['parts_cursor'] === undefined) return searchResults;
      if (failing.current) throw new Error('Search is down');
      return secondPartsPage;
    });

    renderSearch();

    const retry = await screen.findByRole('button', { name: 'Try again' });
    expect(
      screen.getByText('Could not load more results.')
    ).toBeInTheDocument();
    expect(screen.getByText(mockPart.name)).toBeInTheDocument();

    failing.current = false;
    fireEvent.click(retry);

    expect(await screen.findByText('Second Part')).toBeInTheDocument();
    expect(
      screen.queryByText('Could not load more results.')
    ).not.toBeInTheDocument();
  });

  it('draws the pages an earlier visit loaded, then an edit made since', async () => {
    routeGet((params) =>
      params['parts_cursor'] === undefined ? searchResults : secondPartsPage
    );
    const firstVisit = renderSearch();
    expect(await screen.findByText('Second Part')).toBeInTheDocument();
    firstVisit.unmount();

    let release = (): void => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    routeGet(async (params) => {
      if (params['parts_cursor'] !== undefined) {
        await held;
        return secondPartsPage;
      }
      return {
        ...searchResults,
        parts: {
          ...searchResults.parts,
          items: [{ ...mockPart, name: 'Renamed Part' }],
          total: 3,
        },
      };
    });
    renderSearch();

    expect(await screen.findByText('Second Part')).toBeInTheDocument();
    expect(screen.getByText('Parts (2)')).toBeInTheDocument();

    release();
    expect(await screen.findByText('Renamed Part')).toBeInTheDocument();
    expect(screen.getByText('Parts (3)')).toBeInTheDocument();
    expect(screen.getByText('Second Part')).toBeInTheDocument();
    expect(screen.queryByText(mockPart.name)).not.toBeInTheDocument();
  });

  it('repeats a background re-read that failed', async () => {
    const failing = { current: false };
    routeGet((params) => {
      if (params['parts_cursor'] === undefined) return searchResults;
      if (failing.current) throw new Error('Search is down');
      return secondPartsPage;
    });
    const firstVisit = renderSearch();
    expect(await screen.findByText('Second Part')).toBeInTheDocument();
    firstVisit.unmount();

    failing.current = true;
    renderSearch();
    const retry = await screen.findByRole('button', { name: 'Try again' });
    expect(screen.getByText('Second Part')).toBeInTheDocument();

    failing.current = false;
    fireEvent.click(retry);

    await waitFor(() =>
      expect(
        screen.queryByText('Could not load more results.')
      ).not.toBeInTheDocument()
    );
    expect(screen.getByText('Second Part')).toBeInTheDocument();
    expect(screen.getByText('Parts (2)')).toBeInTheDocument();
  });

  it('shows a no-results message when the API returns empty result sets', async () => {
    routeGet(() => emptyResults);

    render(
      <MemoryRouter initialEntries={['/search?q=missing']}>
        <Search />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(
        screen.getByText(/no results found for "missing"/i)
      ).toBeInTheDocument()
    );
  });
});
