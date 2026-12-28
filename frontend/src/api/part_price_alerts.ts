/**
 * The price alert unsubscribe flow a mailed link opens. The token goes in the
 * request body, never the URL, so it stays out of access logs.
 */

import { z } from 'zod';
import { apiClient } from './client';

/** Which alert an unsubscribe link turns off. */
export interface UnsubscribePreview {
  /** The watched part's name, or null when the part is gone. */
  part_name: string | null;
}

/** Validates the preview body at the boundary. */
const UnsubscribePreviewSchema: z.ZodType<UnsubscribePreview> = z.looseObject({
  part_name: z.string().nullable(),
});

/** Previews and confirms a mailed price alert unsubscribe link. */
export const partPriceAlertsApi = {
  /**
   * Names the part whose alert a link turns off, changing nothing.
   *
   * @param token - The signed token from the link.
   * @returns The preview.
   */
  previewUnsubscribe: (token: string) =>
    apiClient.post(
      '/part-price-alerts/unsubscribe/preview',
      { token },
      { parse: UnsubscribePreviewSchema }
    ),
  /**
   * Turns off the alert a link names.
   *
   * @param token - The signed token from the link.
   * @returns The empty acknowledgement.
   */
  confirmUnsubscribe: (token: string) =>
    apiClient.post('/part-price-alerts/unsubscribe/confirm', { token }),
};
