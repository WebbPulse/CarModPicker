import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import VerifyEmailRoute from './VerifyEmailRoute';
import { authHarness } from '../../test/utils/authHarness';

/**
 * Mounts the guard over the real session store, a stub page and a stub login
 * screen to land on.
 *
 * @param route - The path the router starts at.
 * @param isAuthenticated - Whether the session holds a signed-in user.
 * @returns The render result.
 */
const renderAt = (route: string, isAuthenticated: boolean) => {
  const { Wrapper } = authHarness({
    status: isAuthenticated ? 'authenticated' : 'anonymous',
  });
  return render(
    <Wrapper>
      <MemoryRouter initialEntries={[route]}>
        <Routes>
          <Route element={<VerifyEmailRoute />}>
            <Route path="/verify-email" element={<div>verify page</div>} />
          </Route>
          <Route path="/login" element={<div>login page</div>} />
        </Routes>
      </MemoryRouter>
    </Wrapper>
  );
};

describe('VerifyEmailRoute', () => {
  it('lets a signed out visitor through when the URL carries a token', () => {
    renderAt('/verify-email?token=tok-1', false);
    expect(screen.getByText('verify page')).toBeInTheDocument();
  });

  it('lets a signed in user through with a token too', () => {
    renderAt('/verify-email?token=tok-1', true);
    expect(screen.getByText('verify page')).toBeInTheDocument();
  });

  it('still protects the bare request page from a signed out visitor', () => {
    renderAt('/verify-email', false);
    expect(screen.getByText('login page')).toBeInTheDocument();
  });

  it('shows the request page to a signed in user with no token', () => {
    renderAt('/verify-email', true);
    expect(screen.getByText('verify page')).toBeInTheDocument();
  });

  it('treats an empty token as no token', () => {
    renderAt('/verify-email?token=', false);
    expect(screen.getByText('login page')).toBeInTheDocument();
  });
});
