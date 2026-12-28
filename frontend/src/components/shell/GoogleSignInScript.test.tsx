/**
 * Tests for which pages load Google's sign in script.
 */

import { act, render } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { LINK_TOKEN_PATHS } from '../../lib/linkQuery';
import GoogleSignInScript from './GoogleSignInScript';

/** Every Google sign in script in the document. */
const googleScripts = () =>
  document.querySelectorAll('script[src^="https://accounts.google.com/"]');

/** Renders the loader at an address. */
const openAt = (url: string) => {
  const router = createMemoryRouter(
    [{ path: '*', element: <GoogleSignInScript /> }],
    { initialEntries: [url] }
  );
  render(<RouterProvider router={router} />);
  return router;
};

describe('GoogleSignInScript', () => {
  it.each([
    ...LINK_TOKEN_PATHS,
    '/alerts/unsubscribe#token=abc',
    '/Reset-Password/?token=abc',
    '/login?returnTo=%2Fextension-auth%3Fstate%3Dabc',
  ])('loads nothing on %s', (url) => {
    openAt(url);
    expect(googleScripts()).toHaveLength(0);
  });

  it.each(['/', '/login', '/register', '/login?returnTo=%2Fbuilder'])(
    'loads the script on %s',
    (url) => {
      openAt(url);
      expect(googleScripts()).toHaveLength(1);
    }
  );

  it('loads the script once the visitor leaves a token page', async () => {
    const router = openAt('/alerts/unsubscribe');
    await act(() => router.navigate('/login'));
    expect(googleScripts()).toHaveLength(1);
  });
});
