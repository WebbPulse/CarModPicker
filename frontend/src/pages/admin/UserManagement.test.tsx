import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { BrowserRouter } from 'react-router-dom';

import { apiClient } from '../../api/client';
import { mockUseAuth } from '../../test/utils/test-mocks';
import { testScenarios } from '../../test/utils/test-utils';
import { mockUser } from '../../test/mocks/api';
import { makeAdminUserView, makeUserList } from '../../test/mocks/admin/users';
import type { CursorPage, UserRead } from '../../types/Api';

const adminUser = testScenarios.adminAuthenticated.initialAuthState.user;

vi.mock('../../hooks/useAuth', () => ({
  useAuth: () => mockUseAuth(),
}));

import UserManagement from './UserManagement';
import { objectContaining } from '../../test/matchers';
import { anyParser } from '../../test/utils/parser';
import { createPendingGate } from '@webbpulse/vitest-config/pending';
import type { QueryParams } from '@webbpulse/api-client';

/**
 * Reads the cursor a mocked GET was sent with.
 *
 * @param params - The query params of the call.
 * @returns The cursor, or undefined for page one.
 */
function cursorOf(params: QueryParams | undefined): unknown {
  if (params instanceof URLSearchParams) return params.get('cursor');
  return params?.['cursor'];
}

const makePaginatedUserList = (
  items: UserRead[] = makeUserList()
): CursorPage<UserRead> => ({
  items,
  next_cursor: null,
  total: null,
  total_is_lower_bound: false,
});

describe('UserManagement page', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUseAuth.mockReturnValue({
      isAuthenticated: true,
      user: adminUser,
      isLoading: false,
      setUser: vi.fn(),
      logout: vi.fn(),
      reloadUser: vi.fn(),
    });
    vi.mocked(apiClient.get).mockResolvedValue({
      data: makePaginatedUserList(),
    });
  });

  it('renders user list for admin and fetches from /users/admin/users', async () => {
    render(
      <BrowserRouter>
        <UserManagement />
      </BrowserRouter>
    );

    expect(
      screen.getByRole('heading', { name: /user management/i })
    ).toBeInTheDocument();

    await waitFor(() => {
      expect(vi.mocked(apiClient.get)).toHaveBeenCalledWith(
        '/users/admin/users',
        objectContaining({
          params: objectContaining({ limit: 10 }),
        })
      );
    });

    await waitFor(() =>
      expect(screen.getByText('adminuser')).toBeInTheDocument()
    );
    expect(screen.getByText('admin@example.com')).toBeInTheDocument();
  });

  it('debounces the search input and re-fetches with a search param', async () => {
    const user = userEvent.setup();

    render(
      <BrowserRouter>
        <UserManagement />
      </BrowserRouter>
    );

    await waitFor(() => expect(vi.mocked(apiClient.get)).toHaveBeenCalled());
    vi.mocked(apiClient.get).mockClear();

    const searchInput = screen.getByPlaceholderText(
      /search by username, email, or id/i
    );
    await user.type(searchInput, 'bob');

    await waitFor(() =>
      expect(vi.mocked(apiClient.get)).toHaveBeenCalledWith(
        '/users/admin/users',
        objectContaining({
          params: objectContaining({ search: 'bob' }),
        })
      )
    );
  });

  it('opens the edit dialog and calls adminUpdateUser with the form payload', async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.put).mockResolvedValueOnce({
      data: makeAdminUserView({ username: 'adminuser-updated' }),
    });

    render(
      <BrowserRouter>
        <UserManagement />
      </BrowserRouter>
    );

    await waitFor(() =>
      expect(screen.getByText('adminuser')).toBeInTheDocument()
    );

    const editButtons = screen.getAllByRole('button', { name: /^edit$/i });
    await user.click(editButtons[0]!);

    const usernameInput = await screen.findByLabelText(/^username$/i);
    expect(usernameInput).toHaveValue('adminuser');

    const updateButton = screen.getByRole('button', { name: /update user/i });
    await user.click(updateButton);

    await waitFor(() =>
      expect(vi.mocked(apiClient.put)).toHaveBeenCalledWith(
        `/users/admin/users/${makeAdminUserView().id}`,
        objectContaining({
          username: 'adminuser',
          email: 'admin@example.com',
        }),
        { parse: anyParser() }
      )
    );
  });

  it('denies access to authenticated non-admin user', () => {
    mockUseAuth.mockReturnValue({
      isAuthenticated: true,
      user: mockUser,
      isLoading: false,
      setUser: vi.fn(),
      logout: vi.fn(),
      reloadUser: vi.fn(),
    });

    render(
      <BrowserRouter>
        <UserManagement />
      </BrowserRouter>
    );

    expect(
      screen.getByText(/you do not have permission to access user management/i)
    ).toBeInTheDocument();
  });

  it('shows a login prompt when no user is authenticated', () => {
    mockUseAuth.mockReturnValue({
      isAuthenticated: false,
      user: null,
      isLoading: false,
      setUser: vi.fn(),
      logout: vi.fn(),
      reloadUser: vi.fn(),
    });

    render(
      <BrowserRouter>
        <UserManagement />
      </BrowserRouter>
    );

    expect(
      screen.getByText(/please log in to access user management/i)
    ).toBeInTheDocument();
  });

  describe('infinite list', () => {
    const firstPage: CursorPage<UserRead> = {
      items: [makeAdminUserView()],
      next_cursor: 'cursor-2',
      total: 1000,
      total_is_lower_bound: true,
    };
    const secondPage: CursorPage<UserRead> = {
      items: [
        makeAdminUserView({
          id: '22222222-2222-7222-8222-222222222222',
          username: 'seconduser',
          email: 'second@example.com',
        }),
      ],
      next_cursor: null,
      total: null,
      total_is_lower_bound: false,
    };

    it('shows the lower-bound total the server sends', async () => {
      const nextPage = createPendingGate<{ data: CursorPage<UserRead> }>();
      vi.mocked(apiClient.get).mockImplementation((_url, options) =>
        cursorOf(options?.params) === 'cursor-2'
          ? nextPage.promise
          : Promise.resolve({ data: firstPage })
      );

      render(
        <BrowserRouter>
          <UserManagement />
        </BrowserRouter>
      );

      expect(await screen.findByText(/^1,?000\+ users$/)).toBeInTheDocument();
      expect(screen.queryByText('seconduser')).not.toBeInTheDocument();
      nextPage.release({ data: secondPage });
      expect(await screen.findByText('seconduser')).toBeInTheDocument();
    });

    it('reads the next page at the end of the list and stops on the last page', async () => {
      vi.mocked(apiClient.get).mockImplementation((_url, options) =>
        Promise.resolve({
          data:
            cursorOf(options?.params) === 'cursor-2'
              ? secondPage
              : { ...firstPage, total: 2, total_is_lower_bound: false },
        })
      );

      render(
        <BrowserRouter>
          <UserManagement />
        </BrowserRouter>
      );

      expect(await screen.findByText('seconduser')).toBeInTheDocument();
      expect(screen.getByText('adminuser')).toBeInTheDocument();
      expect(await screen.findByText('2 users')).toBeInTheDocument();
      expect(
        vi
          .mocked(apiClient.get)
          .mock.calls.filter(([url]) => url === '/users/admin/users')
      ).toHaveLength(2);
    });
  });
});
