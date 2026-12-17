/**
 * Tests for partManufacturersApi.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { parseResponse, type ResponseParser } from '@webbpulse/api-client';
import { apiClient } from './client';
import { partManufacturersApi } from './part_manufacturers';
import { mockPart } from '../test/mocks/api';
import type {
  PartManufacturerCreate,
  PartManufacturerResponse,
  PartManufacturerUpdate,
} from '../types/Api';
import { objectContaining } from '../test/matchers';
import { anyParser } from '../test/utils/parser';

const mockPartManufacturer: PartManufacturerResponse = {
  id: 'pm-1111-7111-8111-111111111111',
  name: 'TestPartManufacturer',
  description: 'Test description',
  is_active: true,
  created_at: '2024-01-01T00:00:00Z',
  updated_at: '2024-01-01T00:00:00Z',
};

/**
 * Reads the response parser out of the config an api call passed.
 *
 * @param config - The request config the mocked client received.
 * @returns The parser the call passed.
 * @throws Error when the config carries no parser.
 */
function parserOf(config: unknown): ResponseParser<unknown> {
  if (typeof config !== 'object' || config === null || !('parse' in config)) {
    throw new Error('The call passed no response parser');
  }
  const { parse } = config;
  if (typeof parse === 'function') {
    return (value: unknown): unknown =>
      Reflect.apply(parse, undefined, [value]);
  }
  if (
    typeof parse === 'object' &&
    parse !== null &&
    'parse' in parse &&
    typeof parse.parse === 'function'
  ) {
    const method = parse.parse;
    return (value: unknown): unknown => Reflect.apply(method, parse, [value]);
  }
  throw new Error('The response parser is neither a function nor a schema');
}

describe('partManufacturersApi', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('getPartManufacturers GETs /part-manufacturers/ with active_only=true default', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: [mockPartManufacturer],
    });

    await partManufacturersApi.getPartManufacturers();

    expect(apiClient.get).toHaveBeenCalledWith('/part-manufacturers/', {
      params: objectContaining({ active_only: true }),
      parse: anyParser(),
    });
  });

  it('getPartManufacturers forwards active_only=false when caller opts in', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: [mockPartManufacturer],
    });

    await partManufacturersApi.getPartManufacturers(false);

    expect(apiClient.get).toHaveBeenCalledWith('/part-manufacturers/', {
      params: objectContaining({ active_only: false }),
      parse: anyParser(),
    });
  });

  it('searchPartManufacturers GETs /part-manufacturers/search with q + pagination', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: [mockPartManufacturer],
    });

    await partManufacturersApi.searchPartManufacturers('brembo', {
      cursor: 'cursor-0',
      limit: 10,
    });

    expect(apiClient.get).toHaveBeenCalledWith('/part-manufacturers/search', {
      params: objectContaining({
        q: 'brembo',
        cursor: 'cursor-0',
        limit: 10,
      }),
      parse: anyParser(),
    });
  });

  it('searchPartManufacturers works with no pagination (q only)', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: [mockPartManufacturer],
    });

    await partManufacturersApi.searchPartManufacturers('bilstein');

    expect(apiClient.get).toHaveBeenCalledWith('/part-manufacturers/search', {
      params: objectContaining({ q: 'bilstein' }),
      parse: anyParser(),
    });
  });

  it('getPartManufacturer GETs /part-manufacturers/:id', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: mockPartManufacturer,
    });

    const result = await partManufacturersApi.getPartManufacturer(
      mockPartManufacturer.id
    );

    expect(apiClient.get).toHaveBeenCalledWith(
      `/part-manufacturers/${mockPartManufacturer.id}`,
      { parse: anyParser() }
    );
    expect(result.data).toEqual(mockPartManufacturer);
  });

  it('createPartManufacturer POSTs body to /part-manufacturers/', async () => {
    const body: PartManufacturerCreate = {
      name: 'NewPM',
      description: 'New PM description',
    };
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      data: { ...mockPartManufacturer, ...body },
    });

    await partManufacturersApi.createPartManufacturer(body);

    expect(apiClient.post).toHaveBeenCalledWith('/part-manufacturers/', body, {
      parse: anyParser(),
    });
  });

  it('updatePartManufacturer PUTs body to /part-manufacturers/:id', async () => {
    const body: PartManufacturerUpdate = { name: 'RenamedPM' };
    vi.mocked(apiClient.put).mockResolvedValueOnce({
      data: { ...mockPartManufacturer, ...body },
    });

    await partManufacturersApi.updatePartManufacturer(
      mockPartManufacturer.id,
      body
    );

    expect(apiClient.put).toHaveBeenCalledWith(
      `/part-manufacturers/${mockPartManufacturer.id}`,
      body,
      { parse: anyParser() }
    );
  });

  it('deletePartManufacturer DELETEs /part-manufacturers/:id', async () => {
    vi.mocked(apiClient.delete).mockResolvedValueOnce({
      data: { message: 'deleted' },
    });

    await partManufacturersApi.deletePartManufacturer(mockPartManufacturer.id);

    expect(apiClient.delete).toHaveBeenCalledWith(
      `/part-manufacturers/${mockPartManufacturer.id}`,
      { parse: anyParser() }
    );
  });

  it('deletePartManufacturer parses the deleted manufacturer the endpoint returns', async () => {
    const deleted: PartManufacturerResponse = {
      ...mockPartManufacturer,
      description: null,
      is_active: false,
    };
    vi.mocked(apiClient.delete).mockResolvedValueOnce({ data: deleted });

    await partManufacturersApi.deletePartManufacturer(mockPartManufacturer.id);

    const parser = parserOf(vi.mocked(apiClient.delete).mock.calls[0]?.[1]);
    expect(parseResponse(parser, deleted)).toEqual(deleted);
  });

  it('getPartsByPartManufacturer GETs /part-manufacturers/:id/parts with undefined params', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [mockPart] });

    await partManufacturersApi.getPartsByPartManufacturer(
      mockPartManufacturer.id
    );

    expect(apiClient.get).toHaveBeenCalledWith(
      `/part-manufacturers/${mockPartManufacturer.id}/parts`,
      { params: undefined, parse: anyParser() }
    );
  });

  it('getPartsByPartManufacturer forwards pagination params', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [mockPart] });

    await partManufacturersApi.getPartsByPartManufacturer(
      mockPartManufacturer.id,
      { cursor: 'cursor-5', limit: 15 }
    );

    expect(apiClient.get).toHaveBeenCalledWith(
      `/part-manufacturers/${mockPartManufacturer.id}/parts`,
      {
        params: objectContaining({ cursor: 'cursor-5', limit: 15 }),
        parse: anyParser(),
      }
    );
  });

  it('getPartManufacturerPartsCount GETs /part-manufacturers/:id/parts-count', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: { parts_count: 42 },
    });

    const result = await partManufacturersApi.getPartManufacturerPartsCount(
      mockPartManufacturer.id
    );

    expect(apiClient.get).toHaveBeenCalledWith(
      `/part-manufacturers/${mockPartManufacturer.id}/parts-count`,
      { parse: anyParser() }
    );
    expect(result.data).toEqual({ parts_count: 42 });
  });

  it('countPartManufacturers GETs /part-manufacturers/count', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: { count: 20 } });

    const result = await partManufacturersApi.countPartManufacturers();

    expect(apiClient.get).toHaveBeenCalledWith('/part-manufacturers/count', {
      parse: anyParser(),
    });
    expect(result.data).toEqual({ count: 20 });
  });
});
