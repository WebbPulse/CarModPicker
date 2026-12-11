import { createAuthContext } from '@webbpulse/auth/react';
import type { UserRead } from '../types/Api';

/**
 * The auth provider and hooks typed to CarModPicker's user. The identity
 * client validates the user with `UserReadSchema` where it enters, so these
 * hooks hand back a `UserRead` without a cast.
 */
const carAuth = createAuthContext<UserRead>();

/** The typed provider; `AuthContext` mounts it around the app. */
export const TypedAuthProvider = carAuth.AuthProvider;

/** The session: the user, loading state and session actions. */
export const useAuth = carAuth.useAuth;

/** The sign-in flow's state machine, run against the typed client. */
export const useSignInFlow = carAuth.useSignInFlow;
