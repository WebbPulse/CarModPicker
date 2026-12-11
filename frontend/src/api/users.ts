/**
 * User profiles, account settings, and subscription state.
 */

import { apiClient } from './client';
import type {
  AdminUserUpdate,
  CursorParams,
  UserRead,
  UserUpdate,
} from '../types/Api';
import {
  AnyUserReadSchema,
  CountSchema,
  UserReadSchema,
  cursorPageSchema,
} from './schemas';

/** User profile, settings, and subscription endpoints. */
export const usersApi = {
  getMe: () => apiClient.get('/users/me', { parse: UserReadSchema }),
  getUser: (userId: string) =>
    apiClient.get(`/users/${userId}`, { parse: AnyUserReadSchema }),
  updateUser: (userId: string, data: UserUpdate) =>
    apiClient.put(`/users/${userId}`, data, { parse: UserReadSchema }),
  deleteUser: (userId: string) =>
    apiClient.delete(`/users/${userId}`, { parse: UserReadSchema }),

  uploadProfilePicture: (file: File): Promise<{ data: UserRead }> => {
    const formData = new FormData();
    formData.append('file', file);
    return apiClient.post('/users/me/profile-picture', formData, {
      headers: {
        'Content-Type': 'multipart/form-data',
      },
      parse: UserReadSchema,
    });
  },
  deleteProfilePicture: () =>
    apiClient.delete('/users/me/profile-picture', { parse: UserReadSchema }),

  listUsers: (params?: CursorParams & { search?: string }) =>
    apiClient.get('/users', {
      params,
      parse: cursorPageSchema(AnyUserReadSchema),
    }),
  countUsers: () => apiClient.get('/users/count', { parse: CountSchema }),

  getAllUsers: (params?: CursorParams & { search?: string }) =>
    apiClient.get('/users/admin/users', {
      params,
      parse: cursorPageSchema(UserReadSchema),
    }),
  adminUpdateUser: (userId: string, data: AdminUserUpdate) =>
    apiClient.put(`/users/admin/users/${userId}`, data, {
      parse: UserReadSchema,
    }),
  adminDeleteUser: (userId: string) =>
    apiClient.delete(`/users/admin/users/${userId}`, { parse: UserReadSchema }),
};
