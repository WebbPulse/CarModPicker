/**
 * Tests for the price alert unsubscribe confirm page.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '../../test/utils/test-utils';
import { partPriceAlertsApi } from '../../api/part_price_alerts';
import { buildApiError, buildResponse } from '../../test/apiResponse';
import UnsubscribeAlert from './UnsubscribeAlert';

const preview = vi.spyOn(partPriceAlertsApi, 'previewUnsubscribe');
const confirm = vi.spyOn(partPriceAlertsApi, 'confirmUnsubscribe');

/** Opens the page the way the API's redirect does. */
const arrive = (hash: string) =>
  render(<UnsubscribeAlert />, { route: `/alerts/unsubscribe${hash}` });

/** Presses the Unsubscribe button once the page offers it. */
const pressUnsubscribe = async () => {
  fireEvent.click(await screen.findByRole('button', { name: 'Unsubscribe' }));
};

beforeEach(() => {
  preview.mockReset();
  confirm.mockReset();
  preview.mockResolvedValue(buildResponse({ part_name: 'Coilovers' }));
  confirm.mockResolvedValue(buildResponse(undefined));
});

describe('UnsubscribeAlert', () => {
  it('names the part and turns nothing off until the button is pressed', async () => {
    arrive('#token=tok-1');
    expect(await screen.findByText('Coilovers')).toBeInTheDocument();
    expect(preview).toHaveBeenCalledWith('tok-1');
    expect(confirm).not.toHaveBeenCalled();
  });

  it('takes the token out of the address', async () => {
    arrive('#token=tok-1');
    await screen.findByText('Coilovers');
    expect(window.location.pathname).toBe('/alerts/unsubscribe');
    expect(window.location.href).not.toContain('tok-1');
  });

  it('keeps the other fragment parts and the token for a reload', async () => {
    const { unmount } = arrive('#a=1&token=tok-1&b=2');
    await screen.findByText('Coilovers');
    expect(window.location.hash).toBe('#a=1&b=2');
    unmount();
    preview.mockClear();
    render(<UnsubscribeAlert />);
    expect(await screen.findByText('Coilovers')).toBeInTheDocument();
    expect(preview).toHaveBeenCalledWith('tok-1');
  });

  it('reads the token index.html moved into the history state', async () => {
    window.history.replaceState(
      { usr: { linkQuery: '', linkHash: '#token=a%2Bb%3D' } },
      '',
      '/alerts/unsubscribe'
    );
    render(<UnsubscribeAlert />);
    await pressUnsubscribe();
    expect(preview).toHaveBeenCalledWith('a+b=');
    expect(confirm).toHaveBeenCalledExactlyOnceWith('a+b=');
    expect(window.location.href).not.toContain('token');
  });

  it('never writes the token to web storage', async () => {
    arrive('#token=tok-1');
    await screen.findByText('Coilovers');
    const stored = JSON.stringify([{ ...localStorage }, { ...sessionStorage }]);
    expect(stored).not.toContain('tok-1');
  });

  it('confirms with the decoded token and reports success', async () => {
    arrive('#token=a%2Bb%3D');
    await pressUnsubscribe();
    expect(await screen.findByText('Unsubscribed')).toBeInTheDocument();
    expect(confirm).toHaveBeenCalledExactlyOnceWith('a+b=');
    expect(screen.queryByRole('button', { name: 'Unsubscribe' })).toBeNull();
  });

  it('says so when the link is refused on arrival', async () => {
    preview.mockRejectedValue(buildApiError(400, null));
    arrive('#token=expired');
    expect(
      await screen.findByText('Invalid or expired link')
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Unsubscribe' })).toBeNull();
  });

  it('says so when the link is refused on confirm', async () => {
    confirm.mockRejectedValue(buildApiError(400, null));
    arrive('#token=tok-1');
    await pressUnsubscribe();
    expect(
      await screen.findByText('Invalid or expired link')
    ).toBeInTheDocument();
  });

  it.each(['', '#token='])(
    'refuses the hash "%s" before calling the server',
    (hash) => {
      arrive(hash);
      expect(screen.getByText('Invalid or expired link')).toBeInTheDocument();
      expect(preview).not.toHaveBeenCalled();
    }
  );

  it('still offers the button when the part cannot be named', async () => {
    preview.mockRejectedValue(new Error('offline'));
    arrive('#token=tok-1');
    expect(await screen.findByText('your watched part')).toBeInTheDocument();
    await pressUnsubscribe();
    expect(await screen.findByText('Unsubscribed')).toBeInTheDocument();
  });

  it('keeps the button for a retry when the confirm gets no answer', async () => {
    confirm.mockRejectedValueOnce(new Error('offline'));
    arrive('#token=tok-1');
    await pressUnsubscribe();
    expect(
      await screen.findByText(/could not reach the server/i)
    ).toBeInTheDocument();
    await pressUnsubscribe();
    expect(await screen.findByText('Unsubscribed')).toBeInTheDocument();
  });
});
