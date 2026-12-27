/**
 * Covers BetaBanner over `useDismissedUntilSignIn`: a dismissal hides it for the
 * rest of the tab's session and lapses when the session crosses a sign-in.
 */

import '@testing-library/jest-dom';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { DISMISSAL_STORAGE_PREFIX } from '@webbpulse/auth/react';
import {
  createAuthWrapper,
  createStubAuthClient,
} from '@webbpulse/auth/testing';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { TypedAuthProvider } from '../../hooks/useAuth';
import { mockUser } from '../../test/mocks/api';
import type { UserRead } from '../../types/Api';
import BetaBanner from './BetaBanner';

const STORAGE_KEY = `${DISMISSAL_STORAGE_PREFIX}beta-banner`;
const BANNER_TEXT = /CarModPicker is under active development/;

/**
 * Renders the banner inside the session providers over a stub client.
 *
 * @param signedIn - Whether the session starts signed in.
 * @returns The render result and the stub client driving the session.
 */
function renderBanner(signedIn: boolean) {
  const stub = createStubAuthClient<UserRead>(
    signedIn ? { user: mockUser } : 'signed-out'
  );
  const view = render(<BetaBanner />, {
    wrapper: createAuthWrapper(stub, { provider: TypedAuthProvider }),
  });
  return { stub, ...view };
}

describe('BetaBanner', () => {
  beforeEach(() => {
    sessionStorage.clear();
  });

  afterEach(() => {
    sessionStorage.clear();
  });

  it('renders the development notice by default', () => {
    renderBanner(false);
    expect(screen.getByText(BANNER_TEXT)).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Dismiss banner' })
    ).toBeInTheDocument();
  });

  it('hides on dismiss and stores the dismissal under the shared prefix', () => {
    renderBanner(false);
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss banner' }));
    expect(screen.queryByText(BANNER_TEXT)).not.toBeInTheDocument();
    expect(sessionStorage.getItem(STORAGE_KEY)).toBe('out');
    expect(sessionStorage.getItem('beta_banner_dismissed')).toBeNull();
  });

  it('stays dismissed across a remount in the same session', () => {
    const first = renderBanner(true);
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss banner' }));
    first.unmount();

    renderBanner(true);
    expect(screen.queryByText(BANNER_TEXT)).not.toBeInTheDocument();
  });

  it('returns on the next sign-in after an anonymous dismissal', () => {
    const { stub } = renderBanner(false);
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss banner' }));
    expect(screen.queryByText(BANNER_TEXT)).not.toBeInTheDocument();

    act(() => {
      stub.moveTo({ user: mockUser });
    });
    expect(screen.getByText(BANNER_TEXT)).toBeInTheDocument();
    expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull();
  });

  it('returns after sign-out ends the session it was dismissed in', () => {
    const { stub } = renderBanner(true);
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss banner' }));
    expect(screen.queryByText(BANNER_TEXT)).not.toBeInTheDocument();

    act(() => {
      stub.moveTo('signed-out');
    });
    expect(screen.getByText(BANNER_TEXT)).toBeInTheDocument();
  });
});
