import { renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiClient } from '../api/client';
import { useProductUrlDuplicateCheck } from './useProductUrlDuplicateCheck';
import { anyParser } from '../test/utils/parser';

beforeEach(() => {
  vi.clearAllMocks();
});

describe('useProductUrlDuplicateCheck', () => {
  it('reports the existing part once the check for the url settles', async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      data: { existing_part_id: 'part-1' },
    });

    const { result } = renderHook(() =>
      useProductUrlDuplicateCheck(' https://shop.example/p ', true)
    );

    expect(result.current.isCheckingUrl).toBe(true);
    await waitFor(() => {
      expect(result.current.duplicatePartId).toBe('part-1');
    });
    expect(result.current.isCheckingUrl).toBe(false);
    expect(vi.mocked(apiClient.get)).toHaveBeenCalledWith('/parts/check-url', {
      params: { product_url: 'https://shop.example/p' },
      parse: anyParser(),
    });
  });

  it('skips the check for blank, non-http and disabled urls', () => {
    const { result, rerender } = renderHook(
      ({ url, enabled }: { url: string; enabled: boolean }) =>
        useProductUrlDuplicateCheck(url, enabled),
      { initialProps: { url: '', enabled: true } }
    );
    expect(result.current).toEqual({
      duplicatePartId: null,
      isCheckingUrl: false,
    });

    rerender({ url: 'shop.example/p', enabled: true });
    expect(result.current.isCheckingUrl).toBe(false);

    rerender({ url: 'https://shop.example/p', enabled: false });
    expect(result.current.isCheckingUrl).toBe(false);
    expect(vi.mocked(apiClient.get)).not.toHaveBeenCalled();
  });

  it('drops a duplicate found for a url the user has since changed', async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      data: { existing_part_id: 'part-1' },
    });
    const { result, rerender } = renderHook(
      ({ url }: { url: string }) => useProductUrlDuplicateCheck(url, true),
      { initialProps: { url: 'https://shop.example/a' } }
    );
    await waitFor(() => {
      expect(result.current.duplicatePartId).toBe('part-1');
    });

    vi.mocked(apiClient.get).mockRejectedValue(new Error('offline'));
    rerender({ url: 'https://shop.example/b' });

    expect(result.current.duplicatePartId).toBeNull();
    expect(result.current.isCheckingUrl).toBe(true);
    await waitFor(() => {
      expect(result.current.isCheckingUrl).toBe(false);
    });
    expect(result.current.duplicatePartId).toBeNull();
  });
});
