import type { ReactElement, ReactNode } from 'react';
import {
  fireEvent,
  render as rtlRender,
  screen,
  waitFor,
} from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { mockUseAuth } from '../../test/utils/test-mocks';
import { mockCategory, mockPart, mockUser } from '../../test/mocks/api';
import type { CursorPage, PartReadWithVotes, UserRead } from '../../types/Api';
import UserParts from './UserParts';

vi.mock('../../hooks/useAuth', () => ({
  useAuth: () => mockUseAuth(),
}));

import { apiClient } from '../../api/client';

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}
if (typeof globalThis.ResizeObserver === 'undefined') {
  (
    globalThis as unknown as { ResizeObserver: typeof ResizeObserverStub }
  ).ResizeObserver = ResizeObserverStub;
}

interface AuthState {
  isAuthenticated: boolean;
  user: UserRead | null;
  isLoading?: boolean;
}

const seedAuth = (state: AuthState) => {
  mockUseAuth.mockReturnValue({
    isAuthenticated: state.isAuthenticated,
    user: state.user,
    isLoading: state.isLoading ?? false,
    setUser: vi.fn(),
    logout: vi.fn(),
    reloadUser: vi.fn(),
  });
};

const renderWithRouter = (
  ui: ReactElement,
  { route = '/my-parts' }: { route?: string } = {}
) =>
  rtlRender(ui, {
    wrapper: ({ children }: { children: ReactNode }) => (
      <MemoryRouter initialEntries={[route]}>{children}</MemoryRouter>
    ),
  });

const makePaginatedPartsResponse = (
  items: (typeof mockPart)[] = [mockPart]
): CursorPage<PartReadWithVotes> => ({
  items: items.map((p) => ({
    ...p,
    upvotes: 0,
    downvotes: 0,
    total_votes: 0,
    user_vote: null,
  })),
  next_cursor: null,
  total: null,
  total_is_lower_bound: false,
});

describe('UserParts page', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("lists the authenticated user's parts from the API", async () => {
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url.startsWith('/parts/with-votes')) {
        return Promise.resolve({ data: makePaginatedPartsResponse() });
      }
      if (url.startsWith('/parts/filter-options')) {
        return Promise.resolve({
          data: {
            category_ids: [mockCategory.id],
            part_manufacturer_ids: [],
            car_ids: [],
            make_names: [],
          },
        });
      }
      if (url.startsWith('/categories')) {
        return Promise.resolve({ data: [mockCategory] });
      }
      return Promise.resolve({ data: [] });
    });

    seedAuth({ isAuthenticated: true, user: mockUser });
    renderWithRouter(<UserParts />);

    expect(screen.getByText(/my parts/i)).toBeInTheDocument();

    await waitFor(() => {
      const calls = vi.mocked(apiClient.get).mock.calls.map(([url]) => url);
      expect(calls.some((u) => u.startsWith('/parts/with-votes'))).toBe(true);
    });

    await waitFor(() => {
      expect(screen.getByText(mockPart.name)).toBeInTheDocument();
    });
  });

  describe('infinite list', () => {
    const secondPart = { ...mockPart, id: 'part-2', name: 'Second Part' };

    /**
     * Serves the parts list from a handler and every other read as empty.
     *
     * @param answer - Answers one parts read, given its cursor.
     */
    const serveParts = (
      answer: (cursor: unknown) => CursorPage<PartReadWithVotes>
    ) => {
      vi.mocked(apiClient.get).mockImplementation(async (url, config) => {
        await Promise.resolve();
        if (url.startsWith('/parts/with-votes')) {
          const params = config?.params;
          return {
            data: answer(
              params instanceof URLSearchParams
                ? params.get('cursor')
                : params?.['cursor']
            ),
          };
        }
        return { data: url.startsWith('/categories') ? [mockCategory] : [] };
      });
      seedAuth({ isAuthenticated: true, user: mockUser });
    };

    const partsReads = () =>
      vi
        .mocked(apiClient.get)
        .mock.calls.filter(([url]) => url.startsWith('/parts/with-votes'));

    it('reads the next page at the end of the list and stops on the last page', async () => {
      serveParts((cursor) =>
        cursor === 'cursor-2'
          ? makePaginatedPartsResponse([secondPart])
          : {
              ...makePaginatedPartsResponse(),
              next_cursor: 'cursor-2',
              total: 2,
            }
      );
      renderWithRouter(<UserParts />);

      expect(await screen.findByText('Second Part')).toBeInTheDocument();
      expect(screen.getByText(mockPart.name)).toBeInTheDocument();
      expect(screen.getByText('2 parts')).toBeInTheDocument();
      expect(partsReads()).toHaveLength(2);
    });

    it('renders a lower-bound total as "N+"', async () => {
      serveParts(() => ({
        ...makePaginatedPartsResponse(),
        total: 500,
        total_is_lower_bound: true,
      }));
      renderWithRouter(<UserParts />);

      expect(await screen.findByText('500+ parts')).toBeInTheDocument();
    });

    it('keeps the loaded rows and offers a retry when a later page fails', async () => {
      const failing = { current: true };
      serveParts((cursor) => {
        if (cursor !== 'cursor-2') {
          return { ...makePaginatedPartsResponse(), next_cursor: 'cursor-2' };
        }
        if (failing.current) throw new Error('Parts are down');
        return makePaginatedPartsResponse([secondPart]);
      });
      renderWithRouter(<UserParts />);

      const retry = await screen.findByRole('button', { name: 'Try again' });
      expect(screen.getByText(mockPart.name)).toBeInTheDocument();

      failing.current = false;
      fireEvent.click(retry);

      expect(await screen.findByText('Second Part')).toBeInTheDocument();
    });

    it('looks up the fitted cars of a long list in bounded batches', async () => {
      const carIds = Array.from({ length: 60 }, (_, n) => `car-${n}`);
      serveParts(() =>
        makePaginatedPartsResponse([
          { ...mockPart, is_universal: false, car_ids: carIds },
        ])
      );
      renderWithRouter(<UserParts />);

      const batches = () =>
        vi
          .mocked(apiClient.get)
          .mock.calls.filter(([url]) => url === '/car-generations/by-ids')
          .map(([, config]) => {
            const params = config?.params;
            return params instanceof URLSearchParams
              ? params.getAll('ids')
              : params?.['ids'];
          });
      await waitFor(() => expect(batches()).toHaveLength(2));
      expect(batches().flat().sort()).toEqual([...carIds].sort());
    });

    it('reads the list again from page one after a deletion', async () => {
      const remaining = { current: [mockPart, secondPart] };
      serveParts(() => ({
        ...makePaginatedPartsResponse(remaining.current),
        total: remaining.current.length,
      }));
      vi.mocked(apiClient.delete).mockImplementation(async () => {
        await Promise.resolve();
        remaining.current = [secondPart];
        return { data: null };
      });
      renderWithRouter(<UserParts />);

      const [firstDelete] = await screen.findAllByRole('button', {
        name: 'Delete',
      });
      if (firstDelete === undefined) throw new Error('No delete button');
      fireEvent.click(firstDelete);
      fireEvent.click(
        await screen.findByRole('button', { name: 'Confirm Delete' })
      );

      expect(await screen.findByText('1 part')).toBeInTheDocument();
      expect(screen.queryByText(mockPart.name)).not.toBeInTheDocument();
    });
  });

  describe('going back to the list', () => {
    const secondPart = { ...mockPart, id: 'part-2', name: 'Second Part' };

    /** An observer that never reports the end of the list as in view. */
    class OutOfViewObserver {
      observe(): void {}
      unobserve(): void {}
      disconnect(): void {}
    }

    /** What the next parts reads answer, and a gate that can hold them. */
    interface PartsServer {
      answer: (params: URLSearchParams) => CursorPage<PartReadWithVotes>;
      gate: Promise<void>;
      reads: URLSearchParams[];
    }

    /**
     * Normalises a request's params, whichever form the api module sent.
     *
     * @param params - The params from the request config.
     * @returns The params as URLSearchParams.
     */
    const toSearchParams = (params: unknown): URLSearchParams => {
      if (params instanceof URLSearchParams) return params;
      const result = new URLSearchParams();
      if (typeof params === 'object' && params !== null) {
        for (const [name, value] of Object.entries(params)) {
          if (typeof value === 'string') result.set(name, value);
        }
      }
      return result;
    };

    /**
     * Serves parts reads from a server the test can change between visits.
     *
     * @param answer - The first answer.
     * @returns The server.
     */
    const startServer = (answer: PartsServer['answer']): PartsServer => {
      const server: PartsServer = {
        answer,
        gate: Promise.resolve(),
        reads: [],
      };
      vi.mocked(apiClient.get).mockImplementation(async (url, config) => {
        if (!url.startsWith('/parts/with-votes')) {
          await Promise.resolve();
          return { data: url.startsWith('/categories') ? [mockCategory] : [] };
        }
        const params = toSearchParams(config?.params);
        server.reads.push(params);
        await server.gate;
        return { data: server.answer(params) };
      });
      seedAuth({ isAuthenticated: true, user: mockUser });
      return server;
    };

    /**
     * Holds every parts read until released.
     *
     * @param server - The server to hold.
     * @returns Releases the held reads.
     */
    const holdReads = (server: PartsServer): (() => void) => {
      let release = (): void => {};
      server.gate = new Promise<void>((resolve) => {
        release = resolve;
      });
      return release;
    };

    const pageOf = (
      parts: (typeof mockPart)[],
      rest: Partial<CursorPage<PartReadWithVotes>> = {}
    ): CursorPage<PartReadWithVotes> => ({
      ...makePaginatedPartsResponse(parts),
      total: parts.length,
      ...rest,
    });

    beforeEach(() => {
      vi.stubGlobal('IntersectionObserver', OutOfViewObserver);
    });

    afterEach(() => {
      vi.unstubAllGlobals();
    });

    it('draws the cached rows and total at once, then an edit made since', async () => {
      const server = startServer(() =>
        pageOf([mockPart], { next_cursor: 'cursor-2', total: 7 })
      );
      const firstVisit = renderWithRouter(<UserParts />);
      expect(await screen.findByText('7 parts')).toBeInTheDocument();
      firstVisit.unmount();

      const release = holdReads(server);
      server.answer = () =>
        pageOf([{ ...mockPart, name: 'Renamed Part' }], {
          next_cursor: 'cursor-2',
          total: 8,
        });
      renderWithRouter(<UserParts />);

      expect(screen.getByText(mockPart.name)).toBeInTheDocument();
      expect(screen.getByText('7 parts')).toBeInTheDocument();

      release();
      expect(await screen.findByText('Renamed Part')).toBeInTheDocument();
      expect(screen.getByText('8 parts')).toBeInTheDocument();
      expect(screen.queryByText(mockPart.name)).not.toBeInTheDocument();
    });

    it('shows a vote cast since the rows were cached', async () => {
      const server = startServer(() => pageOf([mockPart]));
      const firstVisit = renderWithRouter(<UserParts />);
      expect(await screen.findByText('(0 votes)')).toBeInTheDocument();
      firstVisit.unmount();

      server.answer = () => {
        const page = pageOf([mockPart]);
        return {
          ...page,
          items: page.items.map((part) => ({
            ...part,
            upvotes: 3,
            total_votes: 3,
            user_vote: 'upvote',
          })),
        };
      };
      renderWithRouter(<UserParts />);

      expect(await screen.findByText('(3 votes)')).toBeInTheDocument();
    });

    it('does not draw a part deleted on the earlier visit', async () => {
      const server = startServer(() => pageOf([mockPart, secondPart]));
      vi.mocked(apiClient.delete).mockImplementation(async () => {
        await Promise.resolve();
        server.answer = () => pageOf([secondPart]);
        return { data: null };
      });
      const firstVisit = renderWithRouter(<UserParts />);
      const [firstDelete] = await screen.findAllByRole('button', {
        name: 'Delete',
      });
      if (firstDelete === undefined) throw new Error('No delete button');
      fireEvent.click(firstDelete);
      fireEvent.click(
        await screen.findByRole('button', { name: 'Confirm Delete' })
      );
      expect(await screen.findByText('1 part')).toBeInTheDocument();
      firstVisit.unmount();

      holdReads(server);
      renderWithRouter(<UserParts />);

      expect(screen.getByText('1 part')).toBeInTheDocument();
      expect(screen.getByText(secondPart.name)).toBeInTheDocument();
      expect(screen.queryByText(mockPart.name)).not.toBeInTheDocument();
    });

    it('retries a first load that failed', async () => {
      const server = startServer(() => {
        throw new Error('Parts are down');
      });
      renderWithRouter(<UserParts />);
      const retry = await screen.findByRole('button', { name: 'Try again' });

      server.answer = () => pageOf([mockPart]);
      fireEvent.click(retry);

      expect(await screen.findByText(mockPart.name)).toBeInTheDocument();
      expect(screen.getByText('1 part')).toBeInTheDocument();
    });

    it.each([
      { list: 'a complete list', nextCursor: null },
      { list: 'a list with more pages', nextCursor: 'cursor-2' },
    ])(
      'repeats a background re-read that failed on $list',
      async ({ nextCursor }) => {
        const server = startServer(() =>
          pageOf([mockPart], { next_cursor: nextCursor })
        );
        const firstVisit = renderWithRouter(<UserParts />);
        expect(await screen.findByText(mockPart.name)).toBeInTheDocument();
        firstVisit.unmount();

        server.answer = () => {
          throw new Error('Parts are down');
        };
        renderWithRouter(<UserParts />);
        const retry = await screen.findByRole('button', { name: 'Try again' });
        expect(screen.getByText(mockPart.name)).toBeInTheDocument();

        server.answer = () =>
          pageOf([{ ...mockPart, name: 'Renamed Part' }], {
            next_cursor: nextCursor,
          });
        fireEvent.click(retry);

        expect(await screen.findByText('Renamed Part')).toBeInTheDocument();
        expect(
          screen.queryByRole('button', { name: 'Try again' })
        ).not.toBeInTheDocument();
        expect(server.reads.every((params) => !params.has('cursor'))).toBe(
          true
        );
      }
    );

    it('shows fresh rows for a changed filter and for one used before', async () => {
      const server = startServer((params) =>
        pageOf(params.get('search') === 'second' ? [secondPart] : [mockPart])
      );
      renderWithRouter(<UserParts />);
      expect(await screen.findByText(mockPart.name)).toBeInTheDocument();
      const search = screen.getByPlaceholderText('Search your parts...');

      fireEvent.change(search, { target: { value: 'second' } });
      expect(await screen.findByText(secondPart.name)).toBeInTheDocument();
      expect(screen.queryByText(mockPart.name)).not.toBeInTheDocument();

      server.answer = () => pageOf([{ ...mockPart, name: 'Renamed Part' }]);
      fireEvent.change(search, { target: { value: '' } });
      expect(await screen.findByText('Renamed Part')).toBeInTheDocument();
      expect(screen.queryByText(secondPart.name)).not.toBeInTheDocument();
    });
  });

  it('renders the empty-state copy when the user has no parts', async () => {
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url.startsWith('/parts/with-votes')) {
        return Promise.resolve({ data: makePaginatedPartsResponse([]) });
      }
      if (url.startsWith('/parts/filter-options')) {
        return Promise.resolve({
          data: {
            category_ids: [],
            part_manufacturer_ids: [],
            car_ids: [],
            make_names: [],
          },
        });
      }
      if (url.startsWith('/categories')) {
        return Promise.resolve({ data: [mockCategory] });
      }
      return Promise.resolve({ data: [] });
    });

    seedAuth({ isAuthenticated: true, user: mockUser });
    renderWithRouter(<UserParts />);

    await waitFor(() => {
      expect(
        screen.getByText(/haven't created any parts yet/i)
      ).toBeInTheDocument();
    });
    expect(screen.queryByText(mockPart.name)).not.toBeInTheDocument();
  });

  it('shows a login-required error when the viewer is unauthenticated', () => {
    seedAuth({ isAuthenticated: false, user: null });
    renderWithRouter(<UserParts />);

    expect(
      screen.getByText(/must be logged in to view your parts/i)
    ).toBeInTheDocument();
    expect(screen.queryByText(mockPart.name)).not.toBeInTheDocument();
  });
});
