import type { ReactElement, ReactNode } from 'react';
import {
  fireEvent,
  render as rtlRender,
  screen,
  waitFor,
} from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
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
