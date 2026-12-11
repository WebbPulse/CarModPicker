/**
 * User-submitted content reports and the admin queue that resolves them.
 */

import { apiClient } from './client';
import type { ReportCreate, ReportUpdate } from '../types/Api';
import { z } from 'zod';
import {
  CountSchema,
  ReportReadSchema,
  ReportWithDetailsSchema,
  StringRecordSchema,
  paginatedSchema,
} from './schemas';

/** Content report submission and the admin moderation queue. */
export const reportsApi = {
  reportEntity: (
    entityType: 'build_list' | 'part',
    entityId: string,
    data: ReportCreate
  ) =>
    apiClient.post(`/reports/${entityType}/${entityId}`, data, {
      parse: ReportReadSchema,
    }),
  getReports: (params?: {
    entity_type?: 'build_list' | 'part';
    status?: string;
    skip?: number;
    limit?: number;
  }) =>
    apiClient.get('/reports/admin/list', {
      params,
      parse: z.array(ReportReadSchema),
    }),
  getReportsWithDetails: (params?: {
    entity_type?: 'build_list' | 'part';
    status?: string;
    skip?: number;
    limit?: number;
  }) =>
    apiClient.get('/reports/admin/list-with-details', {
      params,
      parse: paginatedSchema(ReportWithDetailsSchema),
    }),
  getMyReports: (params?: { status?: string; skip?: number; limit?: number }) =>
    apiClient.get('/reports/my-reports', {
      params,
      parse: z.array(ReportReadSchema),
    }),
  getReport: (reportId: string) =>
    apiClient.get(`/reports/${reportId}`, { parse: ReportWithDetailsSchema }),
  updateReport: (reportId: string, data: ReportUpdate) =>
    apiClient.put(`/reports/${reportId}`, data, { parse: ReportReadSchema }),
  deleteReport: (reportId: string) =>
    apiClient.delete(`/reports/${reportId}`, { parse: StringRecordSchema }),
  countReports: () => apiClient.get('/reports/count', { parse: CountSchema }),
};

/** Report endpoints scoped to parts. */
export const partReportsApi = {
  reportPart: (partId: string, data: ReportCreate) =>
    reportsApi.reportEntity('part', partId, {
      reason: data.reason,
      description: data.description ?? null,
    }),
  getReports: (params?: { status?: string; skip?: number; limit?: number }) =>
    reportsApi.getReports({ ...params, entity_type: 'part' }),
  getReport: (reportId: string) => reportsApi.getReport(reportId),
  updateReport: (reportId: string, data: ReportUpdate) =>
    reportsApi.updateReport(reportId, {
      status: data.status,
      admin_notes: data.admin_notes ?? null,
    }),
};
