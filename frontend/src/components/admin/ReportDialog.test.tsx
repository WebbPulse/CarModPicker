/**
 * Tests for ReportDialog.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  fireEvent,
  render,
  screen,
  waitFor,
} from '../../test/utils/test-utils';
import { apiClient } from '../../api/client';
import ReportDialog from './ReportDialog';
import { anyParser } from '../../test/utils/parser';

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(apiClient.post).mockResolvedValue({ data: {} });
});

describe('ReportDialog', () => {
  it('sends the reason value the API accepts for inappropriate content', async () => {
    const onClose = vi.fn();
    render(
      <ReportDialog
        isOpen
        onClose={onClose}
        partId="part-1"
        partName="Intake"
      />
    );

    fireEvent.change(screen.getByRole('combobox'), {
      target: { value: 'inappropriate_content' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Submit Report' }));

    await waitFor(() => {
      expect(onClose).toHaveBeenCalled();
    });
    expect(apiClient.post).toHaveBeenCalledWith(
      '/reports/part/part-1',
      {
        reason: 'inappropriate_content',
        description: null,
      },
      { parse: anyParser() }
    );
  });

  it('keeps submit disabled until a reason is chosen', () => {
    render(
      <ReportDialog
        isOpen
        onClose={vi.fn()}
        partId="part-1"
        partName="Intake"
      />
    );

    expect(
      screen.getByRole('button', { name: 'Submit Report' })
    ).toBeDisabled();
  });
});
