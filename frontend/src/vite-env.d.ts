/// <reference types="vite/client" />

/**
 * Vite ambient type references for this app.
 */

/** Build-time variables this app reads from `import.meta.env`. */
interface ImportMetaEnv {
  readonly VITE_STAGING_API_URL?: string;
  readonly VITE_PROD_API_URL?: string;
  readonly VITE_ALLOWED_EXTENSION_IDS?: string;
}
