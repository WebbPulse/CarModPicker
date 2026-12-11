/**
 * ESLint configuration for the Chrome extension, extending the shared
 * WebbPulse react config with the WebExtension globals.
 */

import { reactConfig } from '@webbpulse/eslint-config/react';

export default reactConfig({
  project: ['./tsconfig.json'],
  tsconfigRootDir: import.meta.dirname,
  prettier: true,
  webExtension: true,
});
