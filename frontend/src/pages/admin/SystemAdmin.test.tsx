import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { BrowserRouter } from 'react-router-dom';

import { apiClient } from '../../api/client';
import { mockUseAuth } from '../../test/utils/test-mocks';
import { testScenarios } from '../../test/utils/test-utils';
import { mockUser } from '../../test/mocks/api';

const adminUser = testScenarios.adminAuthenticated.initialAuthState.user;

const mockSetAppSettings = vi.fn();

vi.mock('../../hooks/useAuth', () => ({
  useAuth: () => mockUseAuth(),
}));

vi.mock('../../hooks/useAppSettings', () => ({
  useAppSettings: () => ({
    settings: {
      premium_disabled: false,
      updated_at: '2026-04-24T00:00:00Z',
    },
    isLoading: false,
    refresh: vi.fn(),
    setSettings: mockSetAppSettings,
  }),
}));

import SystemAdmin from './SystemAdmin';
import { anyParser } from '../../test/utils/parser';

describe('SystemAdmin page', () => {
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
    vi.mocked(apiClient.get).mockResolvedValue({ data: {} });
  });

  it('renders the page header and all major section headings for admin', () => {
    render(
      <BrowserRouter>
        <SystemAdmin />
      </BrowserRouter>
    );

    expect(
      screen.getByRole('heading', { name: /system & database/i })
    ).toBeInTheDocument();

    expect(
      screen.getByRole('heading', { name: /global app settings/i })
    ).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { name: /data initialization/i })
    ).toBeInTheDocument();
  });

  it('offers no migration or crawler controls, whose backend routes are gone', () => {
    render(
      <BrowserRouter>
        <SystemAdmin />
      </BrowserRouter>
    );

    expect(
      screen.queryByRole('heading', { name: /database migrations/i })
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /run migrations/i })
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/crawler/i)).not.toBeInTheDocument();
    expect(vi.mocked(apiClient.get)).not.toHaveBeenCalled();
  });

  it('toggles the premium-system kill switch via appSettingsApi.update', async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.put).mockResolvedValueOnce({
      data: { premium_disabled: true, updated_at: '2026-04-24T00:01:00Z' },
    });

    render(
      <BrowserRouter>
        <SystemAdmin />
      </BrowserRouter>
    );

    const premiumLabel = screen.getByText(/disconnect premium system/i);
    const toggle = premiumLabel
      .closest('label')!
      .querySelector('input[type="checkbox"]') as HTMLInputElement;
    expect(toggle).not.toBeNull();

    await user.click(toggle);

    await waitFor(() =>
      expect(vi.mocked(apiClient.put)).toHaveBeenCalledWith(
        '/app-settings/',
        expect.objectContaining({ premium_disabled: true }),
        { parse: anyParser() }
      )
    );
    expect(mockSetAppSettings).toHaveBeenCalled();
  });

  it('initializes car generations from the Data Initialization section', async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      data: { success: true, message: 'Seeded 42 generations.' },
    });

    render(
      <BrowserRouter>
        <SystemAdmin />
      </BrowserRouter>
    );

    const initButton = await screen.findByRole('button', {
      name: /init car generations/i,
    });
    await user.click(initButton);

    await waitFor(() =>
      expect(vi.mocked(apiClient.post)).toHaveBeenCalledWith(
        '/admin/db-ops/init/car-generations',
        undefined,
        { parse: anyParser() }
      )
    );
    await waitFor(() =>
      expect(
        screen.getByText(/car generations: seeded 42 generations/i)
      ).toBeInTheDocument()
    );
  });

  it('lists orphaned bucket objects from the destructive-ops section', async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/images/admin/orphaned') {
        return Promise.resolve({
          data: {
            count: 2,
            total_bucket: 100,
            total_referenced: 98,
            orphaned_keys: ['users/a.jpg', 'users/b.jpg'],
          },
        });
      }
      return Promise.resolve({ data: {} });
    });

    render(
      <BrowserRouter>
        <SystemAdmin />
      </BrowserRouter>
    );

    const summary = screen.getByText(/deletion options \(cars, global parts/i);
    await user.click(summary);

    const listButton = await screen.findByRole('button', {
      name: /list orphaned \(dry run\)/i,
    });
    await user.click(listButton);

    await waitFor(() =>
      expect(vi.mocked(apiClient.get)).toHaveBeenCalledWith(
        '/images/admin/orphaned',
        { parse: anyParser() }
      )
    );
    await waitFor(() =>
      expect(screen.getByText(/orphaned object\(s\) of/i)).toBeInTheDocument()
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
        <SystemAdmin />
      </BrowserRouter>
    );

    expect(
      screen.getByText(
        /you do not have permission to access the admin dashboard/i
      )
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
        <SystemAdmin />
      </BrowserRouter>
    );

    expect(
      screen.getByText(/please log in to access the admin dashboard/i)
    ).toBeInTheDocument();
  });
});
