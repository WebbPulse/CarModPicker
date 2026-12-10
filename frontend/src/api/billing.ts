/**
 * Stripe billing: hosted Checkout for new subscriptions and the Customer
 * Portal for managing an existing one.
 */

import { apiClient } from './client';

/** A Stripe-hosted page the browser is sent to. */
export interface BillingRedirect {
  url: string;
}

/** Starts Stripe Checkout and opens the Customer Portal. */
export const billingApi = {
  /**
   * Creates a Checkout session for the premium plan.
   *
   * @returns The Checkout session's redirect URL.
   */
  createCheckoutSession: () =>
    apiClient.post<BillingRedirect>('/billing/checkout-session'),
  /**
   * Creates a Customer Portal session for the signed in subscriber.
   *
   * @returns The Customer Portal session's redirect URL.
   */
  createPortalSession: () =>
    apiClient.post<BillingRedirect>('/billing/portal-session'),
};

/**
 * Creates a Checkout session and returns its Stripe URL.
 *
 * @returns The Stripe Checkout URL to send the browser to.
 */
export const createCheckoutSession = async (): Promise<string> =>
  (await billingApi.createCheckoutSession()).data.url;

/**
 * Creates a Customer Portal session and returns its Stripe URL.
 *
 * @returns The Stripe Customer Portal URL to send the browser to.
 */
export const createPortalSession = async (): Promise<string> =>
  (await billingApi.createPortalSession()).data.url;

/**
 * Sends the browser to a Stripe-hosted billing page.
 *
 * @param url - The Stripe-hosted page to navigate to.
 */
export const redirectToBilling = (url: string): void => {
  window.location.assign(url);
};
