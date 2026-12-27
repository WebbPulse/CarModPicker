/**
 * Holds every API read of the main pages pending and checks that none of
 * them shows empty-value text before its data arrives.
 */

import type { ReactElement } from 'react';
import { beforeEach, describe, it, vi } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import {
  createPendingGate,
  expectNoPlaceholderWhilePending,
  type PendingGate,
} from '@webbpulse/vitest-config/pending';
import { apiClient } from '../../api/client';
import { mockUser } from '../mocks/api';
import { mockUseAuth } from '../utils/test-mocks';
import Home from '../../pages/Home';
import Search from '../../pages/Search';
import ViewUser from '../../pages/ViewUser';
import BuildListsCatalog from '../../pages/buildLists/BuildListsCatalog';
import ViewBuildLog from '../../pages/buildLists/ViewBuildLog';
import ViewCar from '../../pages/builder/ViewCar';
import ViewBuildList from '../../pages/builder/ViewBuildlist';
import ViewPart from '../../pages/builder/ViewPart';
import UserParts from '../../pages/parts/UserParts';
import Builder from '../../pages/builder/Builder';
import Profile from '../../pages/Profile';
import UserManagement from '../../pages/admin/UserManagement';
import SystemStatistics from '../../pages/admin/SystemStatistics';

vi.mock('../../hooks/useAuth', () => ({
  useAuth: () => mockUseAuth(),
}));

const ID = '11111111-1111-7111-8111-111111111111';

let gate: PendingGate<never>;

/**
 * Renders one page at a path under its route pattern.
 *
 * @param path - The URL to open.
 * @param pattern - The route pattern the page is mounted on.
 * @param element - The page.
 * @returns The routed page.
 */
function atRoute(path: string, pattern: string, element: ReactElement) {
  return (
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path={pattern} element={element} />
      </Routes>
    </MemoryRouter>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  gate = createPendingGate<never>();
  vi.mocked(apiClient.get).mockImplementation(() => gate.promise);
  mockUseAuth.mockReturnValue({
    isAuthenticated: true,
    user: { ...mockUser, is_admin: true },
    isLoading: false,
    setUser: vi.fn(),
    logout: vi.fn(),
    reloadUser: vi.fn(),
  });
});

describe('main pages while their reads are pending', () => {
  const pages: [string, () => ReactElement][] = [
    ['Home', () => atRoute('/', '/', <Home />)],
    ['Search', () => atRoute('/search?q=brakes', '/search', <Search />)],
    ['ViewUser', () => atRoute(`/user/${ID}`, '/user/:userId', <ViewUser />)],
    [
      'BuildListsCatalog',
      () => atRoute('/build-lists', '/build-lists', <BuildListsCatalog />),
    ],
    [
      'ViewBuildList',
      () =>
        atRoute(
          `/build-lists/${ID}`,
          '/build-lists/:buildListId',
          <ViewBuildList />
        ),
    ],
    [
      'ViewBuildLog',
      () =>
        atRoute(
          `/build-lists/${ID}/build-log`,
          '/build-lists/:buildListId/build-log',
          <ViewBuildLog />
        ),
    ],
    [
      'ViewCar',
      () =>
        atRoute(
          `/car-generations/${ID}`,
          '/car-generations/:carId',
          <ViewCar />
        ),
    ],
    ['ViewPart', () => atRoute(`/parts/${ID}`, '/parts/:partId', <ViewPart />)],
    ['UserParts', () => atRoute('/my-parts', '/my-parts', <UserParts />)],
    ['Builder', () => atRoute('/builder', '/builder', <Builder />)],
    ['Profile', () => atRoute('/profile', '/profile', <Profile />)],
    [
      'UserManagement',
      () => atRoute('/admin/users', '/admin/users', <UserManagement />),
    ],
    [
      'SystemStatistics',
      () =>
        atRoute('/admin/statistics', '/admin/statistics', <SystemStatistics />),
    ],
  ];

  it.each(pages)('%s shows no empty-value text', async (_name, page) => {
    await expectNoPlaceholderWhilePending(page(), { pending: gate });
  });
});
