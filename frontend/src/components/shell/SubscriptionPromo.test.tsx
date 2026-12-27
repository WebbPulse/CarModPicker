/**
 * Tests for when the premium promo may appear.
 */

import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { AppSettings } from '../../api/app_settings';

interface SettingsState {
  settings: AppSettings | null;
  isLoading: boolean;
}

const { settingsState } = vi.hoisted(() => ({
  settingsState: vi.fn<() => SettingsState>(),
}));

vi.mock('../../hooks/useAppSettings', () => ({
  useAppSettings: settingsState,
}));
vi.mock('../../hooks/useAuth', () => ({
  useAuth: () => ({ user: null, isAuthenticated: true, isLoading: false }),
}));
vi.mock('../../hooks/useCookieConsent', () => ({
  useCookieConsent: () => ({ consent: 'accepted' }),
}));

import SubscriptionPromo from './SubscriptionPromo';

const PROMO = { name: 'Upgrade to CarModPicker Premium' };

/**
 * Builds settings with the premium kill switch on or off.
 *
 * @param premiumDisabled - Whether premium is switched off.
 * @returns The settings body.
 */
const settingsWith = (premiumDisabled: boolean): AppSettings => ({
  premium_disabled: premiumDisabled,
  updated_at: '2026-04-25T12:00:00Z',
});

/**
 * Wraps the promo in the router its link needs.
 *
 * @returns The promo element.
 */
const promo = () => (
  <MemoryRouter>
    <SubscriptionPromo />
  </MemoryRouter>
);

describe('SubscriptionPromo', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it('never appears when settings arrive late with premium disabled', () => {
    settingsState.mockReturnValue({ settings: null, isLoading: true });
    const { rerender } = render(promo());
    expect(screen.queryByRole('dialog', PROMO)).not.toBeInTheDocument();

    settingsState.mockReturnValue({
      settings: settingsWith(true),
      isLoading: false,
    });
    rerender(promo());
    expect(screen.queryByRole('dialog', PROMO)).not.toBeInTheDocument();
  });

  it('appears once settings arrive with premium enabled', () => {
    settingsState.mockReturnValue({ settings: null, isLoading: true });
    const { rerender } = render(promo());

    settingsState.mockReturnValue({
      settings: settingsWith(false),
      isLoading: false,
    });
    rerender(promo());
    expect(screen.getByRole('dialog', PROMO)).toBeInTheDocument();
  });

  it('appears when the settings read fails', () => {
    settingsState.mockReturnValue({ settings: null, isLoading: false });
    render(promo());
    expect(screen.getByRole('dialog', PROMO)).toBeInTheDocument();
  });
});
