import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

class ResizeObserverStub {
  constructor(_cb: ResizeObserverCallback) {
    void _cb;
  }
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}
if (typeof globalThis.ResizeObserver === 'undefined') {
  (
    globalThis as unknown as { ResizeObserver: typeof ResizeObserverStub }
  ).ResizeObserver = ResizeObserverStub;
}

import { apiClient } from '../../api/client';
import {
  mockBuildList,
  mockCar,
  mockPart,
  mockUser,
  mockVoteSummary,
} from '../../test/mocks/api';
import { mockUseAuth } from '../../test/utils/test-mocks';
import ViewBuildList from './ViewBuildlist';
import { anyParser } from '../../test/utils/parser';

vi.mock('../../hooks/useAuth', () => ({
  useAuth: () => mockUseAuth(),
}));

const authenticatedAuthState = {
  isAuthenticated: true,
  isLoading: false,
} as const;

function seedAuthenticated(): void {
  mockUseAuth.mockReturnValue({
    isAuthenticated: authenticatedAuthState.isAuthenticated,
    user: mockUser,
    isLoading: authenticatedAuthState.isLoading,
    setUser: vi.fn(),
    logout: vi.fn(),
    reloadUser: vi.fn().mockResolvedValue(null),
  });
}

type BuildListPartRow = {
  id: string;
  build_list_id: string;
  part_id: string;
  quantity: number;
  build_list_phase_id: string | null;
  is_purchased: boolean;
  is_installed: boolean;
  created_at: string;
  updated_at: string;
  part: typeof mockPart;
};

function makeBuildListPart(): BuildListPartRow {
  return {
    id: '66666666-6666-7666-8666-666666666666',
    build_list_id: mockBuildList.id,
    part_id: mockPart.id,
    quantity: 1,
    build_list_phase_id: null,
    is_purchased: false,
    is_installed: false,
    created_at: '2024-01-01T00:00:00Z',
    updated_at: '2024-01-01T00:00:00Z',
    part: mockPart,
  };
}

describe('ViewBuildList page', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    seedAuthenticated();
  });

  it('renders the build list name, owner, and associated car when fetches succeed', async () => {
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === `/build-lists/${mockBuildList.id}`) {
        return Promise.resolve({ data: mockBuildList });
      }
      if (url === `/car-generations/${mockCar.id}`) {
        return Promise.resolve({ data: mockCar });
      }
      if (url === `/users/${mockUser.id}`) {
        return Promise.resolve({ data: mockUser });
      }
      if (url === `/votes/build_list/${mockBuildList.id}/summary`) {
        return Promise.resolve({
          data: { ...mockVoteSummary, entity_type: 'build_list' },
        });
      }
      if (url === `/build-list-parts/${mockBuildList.id}/parts`) {
        return Promise.resolve({ data: [makeBuildListPart()] });
      }
      if (url === `/build-lists/${mockBuildList.id}/phases`) {
        return Promise.resolve({ data: [] });
      }
      return Promise.resolve({ data: null });
    });

    render(
      <MemoryRouter initialEntries={[`/build-lists/${mockBuildList.id}`]}>
        <Routes>
          <Route path="/build-lists/:buildListId" element={<ViewBuildList />} />
        </Routes>
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(
        screen.getByRole('heading', { level: 1, name: mockBuildList.name })
      ).toBeInTheDocument()
    );

    expect(screen.getByText('Build List Information')).toBeInTheDocument();
    expect(screen.getByText('Description:')).toBeInTheDocument();

    await waitFor(() =>
      expect(screen.getByText('Associated Car:')).toBeInTheDocument()
    );

    await waitFor(() =>
      expect(screen.getByText('Build List Owner:')).toBeInTheDocument()
    );

    expect(vi.mocked(apiClient.get)).toHaveBeenCalledWith(
      `/build-lists/${mockBuildList.id}`,
      { parse: anyParser() }
    );
    expect(vi.mocked(apiClient.get)).toHaveBeenCalledWith(
      `/car-generations/${mockCar.id}`,
      { parse: anyParser() }
    );
  });

  it('renders the parts section with at least one part row when BuildListParts resolves', async () => {
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === `/build-lists/${mockBuildList.id}`) {
        return Promise.resolve({ data: mockBuildList });
      }
      if (url === `/car-generations/${mockCar.id}`) {
        return Promise.resolve({ data: mockCar });
      }
      if (url === `/users/${mockUser.id}`) {
        return Promise.resolve({ data: mockUser });
      }
      if (url === `/votes/build_list/${mockBuildList.id}/summary`) {
        return Promise.resolve({
          data: { ...mockVoteSummary, entity_type: 'build_list' },
        });
      }
      if (url === `/build-list-parts/${mockBuildList.id}/parts`) {
        return Promise.resolve({ data: [makeBuildListPart()] });
      }
      if (url === `/build-lists/${mockBuildList.id}/phases`) {
        return Promise.resolve({ data: [] });
      }
      return Promise.resolve({ data: null });
    });

    render(
      <MemoryRouter initialEntries={[`/build-lists/${mockBuildList.id}`]}>
        <Routes>
          <Route path="/build-lists/:buildListId" element={<ViewBuildList />} />
        </Routes>
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(
        screen.getByText(new RegExp(`Parts in ${mockBuildList.name}`, 'i'))
      ).toBeInTheDocument()
    );

    await waitFor(() =>
      expect(screen.getAllByText(mockPart.name).length).toBeGreaterThan(0)
    );
  });

  it('renders the empty-parts message when BuildListParts resolves empty', async () => {
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === `/build-lists/${mockBuildList.id}`) {
        return Promise.resolve({ data: mockBuildList });
      }
      if (url === `/car-generations/${mockCar.id}`) {
        return Promise.resolve({ data: mockCar });
      }
      if (url === `/users/${mockUser.id}`) {
        return Promise.resolve({ data: mockUser });
      }
      if (url === `/votes/build_list/${mockBuildList.id}/summary`) {
        return Promise.resolve({
          data: { ...mockVoteSummary, entity_type: 'build_list' },
        });
      }
      if (url === `/build-list-parts/${mockBuildList.id}/parts`) {
        return Promise.resolve({ data: [] });
      }
      if (url === `/build-lists/${mockBuildList.id}/phases`) {
        return Promise.resolve({ data: [] });
      }
      return Promise.resolve({ data: null });
    });

    render(
      <MemoryRouter initialEntries={[`/build-lists/${mockBuildList.id}`]}>
        <Routes>
          <Route path="/build-lists/:buildListId" element={<ViewBuildList />} />
        </Routes>
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByText(/currently has no parts/i)).toBeInTheDocument()
    );
  });
});
