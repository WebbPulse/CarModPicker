/**
 * Browser entry point. Mounts the app inside the router and the auth and
 * settings providers.
 */

import { installChunkRecovery } from '@webbpulse/app-shell';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import App from './App.tsx';
import ErrorBoundary from './components/shell/ErrorBoundary';
import GoogleSignInScript from './components/shell/GoogleSignInScript';
import { AppSettingsProvider } from './contexts/AppSettingsContext';
import { AuthProvider } from './contexts/AuthContext';
import { settleCanonicalRedirect } from './lib/canonicalRedirect';
import './index.css';

settleCanonicalRedirect();
installChunkRecovery();

const rootElement = document.getElementById('root');
if (!rootElement) {
  throw new Error('Root element not found');
}

createRoot(rootElement).render(
  <StrictMode>
    <ErrorBoundary>
      <BrowserRouter>
        <GoogleSignInScript />
        <AuthProvider>
          <AppSettingsProvider>
            <App />
          </AppSettingsProvider>
        </AuthProvider>
      </BrowserRouter>
    </ErrorBoundary>
  </StrictMode>
);
