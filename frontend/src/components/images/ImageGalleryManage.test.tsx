import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import ImageGalleryManage from './ImageGalleryManage';

const IMAGE_URLS = ['https://example.com/a.jpg', 'https://example.com/b.jpg'];

/**
 * Renders the gallery with two images and the given remove handler.
 *
 * @param onRemove - Handler invoked when a removal is confirmed.
 * @returns The mocked `onUpdated` callback.
 */
function renderGallery(onRemove: (index: number) => Promise<unknown>) {
  const onUpdated = vi.fn();
  render(
    <ImageGalleryManage
      imageUrls={IMAGE_URLS}
      altText="Build photo"
      onSetPrimary={() => Promise.resolve()}
      onRemove={onRemove}
      onUpdated={onUpdated}
    />
  );
  return onUpdated;
}

describe('ImageGalleryManage removal', () => {
  it('closes the confirmation after a successful removal', async () => {
    const user = userEvent.setup();
    const onRemove = vi.fn(() => Promise.resolve());
    const onUpdated = renderGallery(onRemove);

    await user.click(screen.getAllByRole('button', { name: 'Remove' })[0]!);
    const dialog = screen.getByRole('dialog', { name: 'Confirm Deletion' });
    await user.click(screen.getByRole('button', { name: 'Confirm Delete' }));

    await waitFor(() => expect(dialog).not.toBeInTheDocument());
    expect(onRemove).toHaveBeenCalledWith(0);
    expect(onUpdated).toHaveBeenCalledTimes(1);
  });

  it('keeps the confirmation open and shows the error when removal fails', async () => {
    const user = userEvent.setup();
    const onRemove = vi.fn(() => Promise.reject(new Error('Storage offline')));
    const onUpdated = renderGallery(onRemove);

    await user.click(screen.getAllByRole('button', { name: 'Remove' })[0]!);
    await user.click(screen.getByRole('button', { name: 'Confirm Delete' }));

    const dialog = await screen.findByRole('dialog', {
      name: 'Confirm Deletion',
    });
    expect(
      await within(dialog).findByText('Storage offline')
    ).toBeInTheDocument();
    expect(dialog).toBeInTheDocument();
    expect(onUpdated).not.toHaveBeenCalled();
  });
});
