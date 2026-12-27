/**
 * Batch loads price history summaries for a set of parts through the shared
 * polled query cache, keyed on the sorted ids so an unchanged set does not
 * refetch.
 */

import { useMemo } from 'react';
import { usePolledQuery } from '@webbpulse/api-client/react';
import { partsApi } from '../api/parts';
import { queryKeys, REFERENCE_INTERVAL_MS } from '../api/queryKeys';
import type {
  PriceHistoryBatchRequest,
  PriceHistorySummary,
} from '../types/Api';

interface UsePartPriceSummariesResult {
  summaries: Record<string, PriceHistorySummary>;
  isLoading: boolean;
  error: string | null;
}

/**
 * The message to show for a failed summaries request.
 *
 * @param err - The value the request threw.
 * @returns The error's message, or a generic fallback.
 */
function errorMessage(err: unknown): string {
  if (err instanceof Error) return err.message;
  if (typeof err === 'string') return err;
  return 'Failed to load price history summaries';
}

const EMPTY_SUMMARIES: Record<string, PriceHistorySummary> = Object.freeze({});

/**
 * Batch loads price summaries for the given parts over a time window.
 *
 * @param partIds - The ids of the parts to load summaries for.
 * @param window - The price history window to summarize.
 * @returns The summaries keyed by part id, with loading and error state.
 */
export function usePartPriceSummaries(
  partIds: string[],
  window: PriceHistoryBatchRequest['window'] = '90d'
): UsePartPriceSummariesResult {
  const sortedKey = useMemo(
    () => (partIds.length === 0 ? '' : [...partIds].sort().join(',')),
    [partIds]
  );
  const sortedIds = useMemo(
    () => (sortedKey === '' ? [] : sortedKey.split(',')),
    [sortedKey]
  );
  const resolvedWindow = window ?? '90d';
  const enabled = sortedKey !== '';

  const query = usePolledQuery(
    async () => {
      try {
        const response = await partsApi.getBatchPriceHistorySummary({
          part_ids: sortedIds,
          window: resolvedWindow,
        });
        return response.data.summaries;
      } catch (err: unknown) {
        console.warn('[usePartPriceSummaries]', err);
        throw err;
      }
    },
    {
      queryKey: queryKeys.partPriceSummaries(sortedKey, resolvedWindow),
      intervalMs: REFERENCE_INTERVAL_MS,
      enabled,
    }
  );

  const summaries =
    enabled && query.data !== null ? query.data : EMPTY_SUMMARIES;
  const isLoading = enabled && query.isLoading;
  const error =
    enabled && query.error !== null && query.error !== undefined
      ? errorMessage(query.error)
      : null;

  return { summaries, isLoading, error };
}
