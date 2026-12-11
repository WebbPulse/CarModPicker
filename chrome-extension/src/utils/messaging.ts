/** Typed messaging from extension pages to the background service worker. */

import type { ApiResponse, ExtensionMessage } from '../types';

/**
 * Send one message to the background worker and resolve with its reply.
 * @param message - The request for the background worker.
 * @returns The background worker's response.
 * @throws Error when the worker cannot be reached.
 */
export function sendMessage<T>(
  message: ExtensionMessage
): Promise<ApiResponse<T>> {
  return new Promise((resolve, reject) => {
    chrome.runtime.sendMessage<ExtensionMessage, ApiResponse<T>>(
      message,
      (response) => {
        if (chrome.runtime.lastError) {
          reject(new Error(chrome.runtime.lastError.message));
        } else {
          resolve(response);
        }
      }
    );
  });
}
