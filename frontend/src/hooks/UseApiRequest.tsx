/**
 * Hook that runs one api call and tracks its data, error, and loading state, so
 * components do not repeat the same try and catch.
 */

import { type ApiClientResponse } from '../api/client';
import { useCallback, useState } from 'react';
import { getApiErrorMessage } from '../utils/apiError';

interface UseApiRequestReturn<TData, TPayload> {
  data: TData | null;
  error: string | null;
  isLoading: boolean;
  executeRequest: (payload?: TPayload) => Promise<TData | null>;
  setError: (message: string | null) => void;
}

const parseApiError = (err: unknown): string =>
  getApiErrorMessage(err, 'An unexpected error occurred.');

/**
 * Wraps one API call with data, error and loading state.
 *
 * @param requestFn - The API call to run, given the request payload.
 * @returns The latest data, error and loading state, the function that runs
 *   the request, and a setter for the error message.
 */
function useApiRequest<TData, TPayload = unknown>(
  requestFn: (payload: TPayload) => Promise<ApiClientResponse<TData>>
): UseApiRequestReturn<TData, TPayload> {
  const [data, setData] = useState<TData | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(false);

  const executeRequest = useCallback(
    async (payload?: TPayload): Promise<TData | null> => {
      setIsLoading(true);
      setErrorMessage(null);
      try {
        const actualPayload = (payload ?? {}) as TPayload;
        const response = await requestFn(actualPayload);
        setData(response.data);
        setIsLoading(false);
        return response.data;
      } catch (err) {
        const parsedError = parseApiError(err);
        setErrorMessage(parsedError);
        setIsLoading(false);
        return null;
      }
    },
    [requestFn]
  );

  const setError = useCallback((message: string | null) => {
    setErrorMessage(message);
  }, []);

  return { data, error: errorMessage, isLoading, executeRequest, setError };
}

export default useApiRequest;
