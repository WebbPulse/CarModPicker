/**
 * Provider that reads global app settings through the shared polled query
 * cache and exposes a refresh. A failed load leaves settings null so callers
 * fall back to defaults.
 */

import type { ReactNode } from 'react';
import type React from 'react';
import { useCallback, useMemo } from 'react';
import {
  setPolledQueryData,
  usePolledQuery,
} from '@webbpulse/api-client/react';

import type { AppSettings } from '../api/app_settings';
import { appSettingsApi } from '../api/app_settings';
import { queryKeys, REFERENCE_INTERVAL_MS } from '../api/queryKeys';
import { AppSettingsContext } from './AppSettingsContextDefinition';

/**
 * Reads the settings once per key and returns the parsed body.
 *
 * @returns The current global app settings.
 */
const fetchAppSettings = async (): Promise<AppSettings> =>
  (await appSettingsApi.get()).data;

/**
 * Reads global app settings and keeps them refreshable.
 *
 * @returns The settings provider wrapping `children`.
 */
export const AppSettingsProvider: React.FC<{ children: ReactNode }> = ({
  children,
}) => {
  const query = usePolledQuery(fetchAppSettings, {
    queryKey: queryKeys.appSettings(),
    intervalMs: REFERENCE_INTERVAL_MS,
  });
  const { refetch } = query;

  const setSettings = useCallback((next: AppSettings) => {
    setPolledQueryData(queryKeys.appSettings(), next);
  }, []);

  const value = useMemo(
    () => ({
      settings: query.data,
      isLoading: query.isLoading,
      refresh: refetch,
      setSettings,
    }),
    [query.data, query.isLoading, refetch, setSettings]
  );

  return <AppSettingsContext value={value}>{children}</AppSettingsContext>;
};
