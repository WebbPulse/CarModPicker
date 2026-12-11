/**
 * Accessor for the app settings context that fails loudly outside its provider.
 */

import { use } from 'react';
import {
  AppSettingsContext,
  type AppSettingsContextType,
} from '../contexts/AppSettingsContextDefinition';

/**
 * Returns global app settings, throwing outside an AppSettingsProvider.
 *
 * @returns The app settings context value.
 * @throws Error when called outside an `AppSettingsProvider`.
 */
export const useAppSettings = (): AppSettingsContextType => {
  const context = use(AppSettingsContext);
  if (context === undefined) {
    throw new Error(
      'useAppSettings must be used within an AppSettingsProvider'
    );
  }
  return context;
};
