/**
 * Global app settings, including the premium kill switch the frontend honors
 * before rendering any premium gate or ad slot.
 */

import { apiClient } from './client';
import { z } from 'zod';

/** Global settings every client reads before rendering premium surfaces. */
export interface AppSettings {
  /** Admin kill switch: when true, the entire premium system is disconnected
   *  (ads off, no feature gates, all premium UX/messaging hidden). */
  premium_disabled: boolean;
  updated_at: string;
}

/** Validates the settings body at the boundary. */
const AppSettingsSchema: z.ZodType<AppSettings> = z.looseObject({
  premium_disabled: z.boolean(),
  updated_at: z.string(),
});

/** Editable global settings. */
export interface AppSettingsUpdate {
  premium_disabled?: boolean;
}

/** Reads global app settings and, for admins, updates them. */
export const appSettingsApi = {
  /**
   * Public: fetch global app settings (consumed by frontend to honor toggles).
   *
   * @returns The current global app settings.
   */
  get: () => apiClient.get('/app-settings/', { parse: AppSettingsSchema }),
  /**
   * Admin-only: update global app settings.
   *
   * @param body - The settings fields to change.
   * @returns The app settings after the update.
   */
  update: (body: AppSettingsUpdate) =>
    apiClient.put('/app-settings/', body, { parse: AppSettingsSchema }),
};
