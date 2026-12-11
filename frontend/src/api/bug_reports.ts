/**
 * User bug report submission plus the admin triage list.
 */

import { apiClient } from './client';
import type { BugReportCreate, BugReportUpdate } from '../types/Api';
import { z } from 'zod';
import {
  BugReportReadSchema,
  BugReportWithDetailsSchema,
  CountSchema,
  StringRecordSchema,
  paginatedSchema,
} from './schemas';

/** Bug report submission and the admin triage endpoints. */
export const bugReportsApi = {
  createBugReport: (data: BugReportCreate) =>
    apiClient.post('/bug-reports', data, { parse: BugReportReadSchema }),
  getBugReports: (params?: {
    status?: string;
    priority?: string;
    skip?: number;
    limit?: number;
  }) =>
    apiClient.get('/bug-reports/admin/list', {
      params,
      parse: z.array(BugReportReadSchema),
    }),
  getBugReportsWithDetails: (params?: {
    status?: string;
    priority?: string;
    skip?: number;
    limit?: number;
  }) =>
    apiClient.get('/bug-reports/admin/list-with-details', {
      params,
      parse: paginatedSchema(BugReportWithDetailsSchema),
    }),
  getBugReport: (bugReportId: string) =>
    apiClient.get(`/bug-reports/${bugReportId}`, {
      parse: BugReportWithDetailsSchema,
    }),
  updateBugReport: (bugReportId: string, data: BugReportUpdate) =>
    apiClient.put(`/bug-reports/${bugReportId}`, data, {
      parse: BugReportReadSchema,
    }),
  deleteBugReport: (bugReportId: string) =>
    apiClient.delete(`/bug-reports/${bugReportId}`, {
      parse: StringRecordSchema,
    }),
  countBugReports: () =>
    apiClient.get('/bug-reports/count', { parse: CountSchema }),
};
