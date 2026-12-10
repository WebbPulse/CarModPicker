/**
 * Debounced check of whether a product url already belongs to a part.
 */

import { useEffect, useState } from 'react';
import { partsApi } from '../api/parts';

const PRODUCT_URL_PATTERN = /^https?:\/\/.+/;
const CHECK_DELAY_MS = 500;

/** The outcome of checking a product url against existing parts. */
export interface ProductUrlDuplicateCheck {
  /** Id of the part that already uses the url, or null when none does. */
  duplicatePartId: string | null;
  /** True while the current url is waiting on its check. */
  isCheckingUrl: boolean;
}

interface CheckResult {
  url: string;
  duplicatePartId: string | null;
}

/**
 * Checks, after a short pause in typing, whether a product url is already used
 * by a part. Results for urls the user has since edited away are ignored.
 *
 * @param productUrl - The url as typed.
 * @param enabled - Whether to check at all, such as only in create mode.
 * @returns The duplicate part id for the current url and whether a check is pending.
 */
export function useProductUrlDuplicateCheck(
  productUrl: string,
  enabled: boolean
): ProductUrlDuplicateCheck {
  const trimmed = enabled ? productUrl.trim() : '';
  const checkableUrl = PRODUCT_URL_PATTERN.test(trimmed) ? trimmed : '';
  const [result, setResult] = useState<CheckResult | null>(null);

  useEffect(() => {
    if (!checkableUrl) return;
    let cancelled = false;
    const timeout = window.setTimeout(() => {
      partsApi.checkProductUrl(checkableUrl).then(
        (response) => {
          if (!cancelled)
            setResult({
              url: checkableUrl,
              duplicatePartId: response.data.existing_part_id,
            });
        },
        () => {
          if (!cancelled)
            setResult({ url: checkableUrl, duplicatePartId: null });
        }
      );
    }, CHECK_DELAY_MS);
    return () => {
      cancelled = true;
      window.clearTimeout(timeout);
    };
  }, [checkableUrl]);

  const settled = result !== null && result.url === checkableUrl;
  return {
    duplicatePartId: checkableUrl && settled ? result.duplicatePartId : null,
    isCheckingUrl: checkableUrl !== '' && !settled,
  };
}
