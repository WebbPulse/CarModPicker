/**
 * Custom render helpers that mount a component with routing, auth, and api mocks
 * already in place.
 */

import {
  render,
  type RenderOptions,
  type Screen,
} from '@testing-library/react';
import { type ReactElement } from 'react';
import { expect, vi } from 'vitest';
import type { UserRead } from '../../types/Api';
import { setupApiMocks } from '../mocks/api';
import { mockAdminUser, mockSuperuserUser, mockUseAuth } from './test-mocks';
import { AllTheProviders } from './TestWrapper';

interface CustomRenderOptions extends Omit<RenderOptions, 'wrapper'> {
  route?: string;
  initialAuthState?: {
    isAuthenticated: boolean;
    user?: UserRead | null;
    isLoading?: boolean;
  };
}

vi.mock('../../hooks/useAuth', () => ({
  useAuth: () => mockUseAuth(),
}));

const customRender = (ui: ReactElement, options: CustomRenderOptions = {}) => {
  const { route = '/', initialAuthState, ...renderOptions } = options;

  setupApiMocks();

  if (route !== '/') {
    window.history.pushState({}, 'Test page', route);
  }

  return render(ui, {
    wrapper: ({ children }) => (
      <AllTheProviders initialAuthState={initialAuthState}>
        {children}
      </AllTheProviders>
    ),
    ...renderOptions,
  });
};

// eslint-disable-next-line react-refresh/only-export-components -- test utilities re-export Testing Library next to the custom render
export * from '@testing-library/react';

export { customRender as render };

/** Builds a user fixture, overriding any field. */
export const createMockUser = (overrides = {}) => ({
  id: 1,
  username: 'testuser',
  email: 'test@example.com',
  disabled: false,
  email_verified: true,
  image_urls: ['https://example.com/user.jpg'],
  is_superuser: false,
  is_admin: false,
  ...overrides,
});

/** Builds a car generation fixture, overriding any field. */
export const createMockCar = (overrides = {}) => ({
  id: 1,
  car_make_name: 'Toyota',
  car_model_name: 'Camry',
  year: 2020,
  trim: 'SE',
  vin: '1HGBH41JXMN109186',
  image_urls: ['https://example.com/car.jpg'],
  user_id: 1,
  ...overrides,
});

/** Builds a build list fixture, overriding any field. */
export const createMockBuildList = (overrides = {}) => ({
  id: 1,
  name: 'Test Build',
  description: 'Test build description',
  car_id: 1,
  image_urls: ['https://example.com/build.jpg'],
  ...overrides,
});

/** Builds a part fixture, overriding any field. */
export const createMockPart = (overrides = {}) => ({
  id: 1,
  name: 'Test Part',
  description: 'Test part description',
  best_price_cents: 10000,
  image_urls: ['https://example.com/part.jpg'],
  category_id: 1,
  user_id: 1,
  car_ids: [],
  is_universal: false,
  part_manufacturer: 'TestPartManufacturer',
  part_number: 'TP001',
  edit_count: 0,
  created_at: '2024-01-01T00:00:00Z',
  updated_at: '2024-01-01T00:00:00Z',
  ...overrides,
});

/** Ready made auth states covering the signed out, signed in, and admin cases. */
export const testScenarios = {
  authenticated: {
    initialAuthState: {
      isAuthenticated: true,
      user: createMockUser(),
      isLoading: false,
    },
  },
  unauthenticated: {
    initialAuthState: {
      isAuthenticated: false,
      user: null,
      isLoading: false,
    },
  },
  loading: {
    initialAuthState: {
      isAuthenticated: false,
      user: null,
      isLoading: true,
    },
  },
  adminAuthenticated: {
    initialAuthState: {
      isAuthenticated: true,
      user: mockAdminUser,
      isLoading: false,
    },
  },
  superuserAuthenticated: {
    initialAuthState: {
      isAuthenticated: true,
      user: mockSuperuserUser,
      isLoading: false,
    },
  },
};

/** Asserts the element is present. */
export const expectElementToBeInDocument = (element: HTMLElement) => {
  expect(element).toBeInTheDocument();
};

/** Asserts the element carries the given text. */
export const expectElementToHaveText = (element: HTMLElement, text: string) => {
  expect(element).toHaveTextContent(text);
};

/** Asserts the element carries every given class. */
export const expectElementToHaveClass = (
  element: HTMLElement,
  className: string
) => {
  expect(element).toHaveClass(className);
};

/** Asserts the element is visible. */
export const expectElementToBeVisible = (element: HTMLElement) => {
  expect(element).toBeVisible();
};

/** Asserts the element is disabled. */
export const expectElementToBeDisabled = (element: HTMLElement) => {
  expect(element).toBeDisabled();
};

/** Asserts the element is enabled. */
export const expectElementToBeEnabled = (element: HTMLElement) => {
  expect(element).toBeEnabled();
};

/** Types a value into a labelled field. */
export const fillFormField = (screen: Screen, label: string, value: string) => {
  const field = screen.getByLabelText(label);
  if (field instanceof HTMLInputElement) {
    field.value = value;
    field.dispatchEvent(new Event('input', { bubbles: true }));
  }
  return field;
};

/** Submits the form by clicking its submit control. */
export const submitForm = (screen: Screen, submitButtonText = 'Submit') => {
  const submitButton = screen.getByRole('button', { name: submitButtonText });
  submitButton.click();
  return submitButton;
};

/** Drives the router to a path from within a test. */
export const navigateTo = (route: string) => {
  window.history.pushState({}, 'Test page', route);
};

/** Returns a bare vitest mock function. */
export const createMockFunction = () => {
  return vi.fn();
};

/** Returns a promise resolving to the given value. */
export const createMockPromise = (value: unknown, delay = 0) => {
  return new Promise((resolve) => {
    setTimeout(() => resolve(value), delay);
  });
};

/** Returns a promise rejecting with the given error. */
export const createMockRejectedPromise = (error: Error, delay = 0) => {
  return new Promise((_, reject) => {
    setTimeout(() => reject(error), delay);
  });
};
