/**
 * The `redirect_uri` the identity handoff page sends the user back to. It reads
 * the sign in code out of the URL fragment, hands it to the service worker,
 * and clears it from the address bar so it stays out of browser history.
 */

import type { ApiResponse } from './types';
import { sendMessage } from './utils/messaging';

const heading = document.getElementById('heading');
const detail = document.getElementById('detail');

/**
 * Show the outcome of the sign in on the page.
 * @param title
 * @param message
 */
function report(title: string, message: string): void {
  if (heading) heading.textContent = title;
  if (detail) detail.textContent = message;
}

/** Read the fragment and ask the service worker to finish the sign in. */
async function run(): Promise<void> {
  const fragment = new URLSearchParams(globalThis.location.hash.slice(1));
  const code = fragment.get('code') ?? '';
  const state = fragment.get('state') ?? '';

  globalThis.history.replaceState(null, '', globalThis.location.pathname);

  if (code === '') {
    report(
      'Sign in did not complete',
      'No sign in code came back. Try again from the extension.'
    );
    return;
  }

  let response: ApiResponse<unknown> | undefined;
  try {
    response = await sendMessage<unknown>({
      action: 'completeIdentityAuth',
      code,
      state,
    });
  } catch (e) {
    report(
      'Sign in did not complete',
      e instanceof Error ? e.message : String(e)
    );
    return;
  }

  if (response?.success) {
    report('Signed in', 'You can close this tab.');
    return;
  }

  report(
    'Sign in did not complete',
    response?.error ??
      'The sign in could not be completed. Try again from the extension.'
  );
}

void run();
