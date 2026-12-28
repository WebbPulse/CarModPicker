/**
 * Tests for partPriceAlertsApi.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiClient } from './client';
import { partPriceAlertsApi } from './part_price_alerts';
import { buildResponse } from '../test/apiResponse';
import { anyParser } from '../test/utils/parser';

describe('partPriceAlertsApi', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('previews with the token in the body', async () => {
    const post = vi
      .spyOn(apiClient, 'post')
      .mockResolvedValue(buildResponse({ part_name: 'Coilovers' }));
    await partPriceAlertsApi.previewUnsubscribe('tok-1');
    expect(post).toHaveBeenCalledWith(
      '/part-price-alerts/unsubscribe/preview',
      { token: 'tok-1' },
      { parse: anyParser() }
    );
  });

  it('confirms with the token in the body', async () => {
    const post = vi
      .spyOn(apiClient, 'post')
      .mockResolvedValue(buildResponse(undefined));
    await partPriceAlertsApi.confirmUnsubscribe('tok-1');
    expect(post).toHaveBeenCalledWith(
      '/part-price-alerts/unsubscribe/confirm',
      { token: 'tok-1' }
    );
  });
});
