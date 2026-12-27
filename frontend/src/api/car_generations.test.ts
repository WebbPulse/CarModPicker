/**
 * Tests for carGenerationsApi.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiClient } from './client';
import { carGenerationsApi } from './car_generations';
import { mockCar } from '../test/mocks/api';
import { objectContaining } from '../test/matchers';
import { anyParser } from '../test/utils/parser';

describe('carGenerationsApi', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('getCar GETs /car-generations/:id', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: mockCar });

    const result = await carGenerationsApi.getCar(mockCar.id);

    expect(apiClient.get).toHaveBeenCalledWith(
      `/car-generations/${mockCar.id}`,
      { parse: anyParser() }
    );
    expect(result.data).toEqual(mockCar);
  });

  it('listCars GETs /car-generations with default undefined params', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [mockCar] });

    await carGenerationsApi.listCars();

    expect(apiClient.get).toHaveBeenCalledWith('/car-generations', {
      params: undefined,
      parse: anyParser(),
    });
  });

  it('listCars GETs /car-generations forwarding cursor and limit', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: {
        items: [mockCar],
        next_cursor: null,
        total: null,
        total_is_lower_bound: false,
      },
    });

    await carGenerationsApi.listCars({ cursor: 'cursor-10', limit: 25 });

    expect(apiClient.get).toHaveBeenCalledWith('/car-generations', {
      params: objectContaining({
        cursor: 'cursor-10',
        limit: 25,
      }),
      parse: anyParser(),
    });
  });

  it('searchCars GETs /car-generations/search with q param and no pagination', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [mockCar] });

    await carGenerationsApi.searchCars('Camry');

    expect(apiClient.get).toHaveBeenCalledWith('/car-generations/search', {
      params: objectContaining({ q: 'Camry' }),
      parse: anyParser(),
    });
  });

  it('searchCars GETs /car-generations/search merging pagination params with q', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [mockCar] });

    await carGenerationsApi.searchCars('Camry', {
      cursor: 'cursor-5',
      limit: 10,
    });

    expect(apiClient.get).toHaveBeenCalledWith('/car-generations/search', {
      params: objectContaining({
        q: 'Camry',
        cursor: 'cursor-5',
        limit: 10,
      }),
      parse: anyParser(),
    });
  });

  it('getCarsByMake GETs /car-generations/car-makes/:make with encoded make', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [mockCar] });

    await carGenerationsApi.getCarsByMake('Alfa Romeo', {
      cursor: 'cursor-0',
      limit: 20,
    });

    expect(apiClient.get).toHaveBeenCalledWith(
      '/car-generations/car-makes/Alfa%20Romeo',
      {
        params: objectContaining({ cursor: 'cursor-0', limit: 20 }),
        parse: anyParser(),
      }
    );
  });

  it('getCarsByMake works with undefined pagination params', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [mockCar] });

    await carGenerationsApi.getCarsByMake('Toyota');

    expect(apiClient.get).toHaveBeenCalledWith(
      '/car-generations/car-makes/Toyota',
      { params: undefined, parse: anyParser() }
    );
  });

  it('getCarsByMakeModel GETs nested URL with both segments encoded', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [mockCar] });

    await carGenerationsApi.getCarsByMakeModel('Alfa Romeo', 'Giulia GTA', {
      cursor: 'cursor-0',
      limit: 20,
    });

    expect(apiClient.get).toHaveBeenCalledWith(
      '/car-generations/car-makes/Alfa%20Romeo/car-models/Giulia%20GTA',
      {
        params: objectContaining({ cursor: 'cursor-0', limit: 20 }),
        parse: anyParser(),
      }
    );
  });

  it('getCarsByIds GETs /car-generations/by-ids with ids array param', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [mockCar] });

    await carGenerationsApi.getCarsByIds([mockCar.id, 'another-id']);

    expect(apiClient.get).toHaveBeenCalledWith('/car-generations/by-ids', {
      params: objectContaining({
        ids: [mockCar.id, 'another-id'],
      }),
      parse: anyParser(),
    });
  });

  it('getCarMakeStats GETs /car-generations/stats/car-makes', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: { Toyota: 12, Honda: 8 },
    });

    const result = await carGenerationsApi.getCarMakeStats();

    expect(apiClient.get).toHaveBeenCalledWith(
      '/car-generations/stats/car-makes',
      { parse: anyParser() }
    );
    expect(result.data).toEqual({ Toyota: 12, Honda: 8 });
  });

  it('countCars GETs /car-generations/count', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: { count: 150 } });

    const result = await carGenerationsApi.countCars();

    expect(apiClient.get).toHaveBeenCalledWith('/car-generations/count', {
      parse: anyParser(),
    });
    expect(result.data).toEqual({ count: 150 });
  });

  it('countMakes GETs /car-generations/car-makes/count', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: { count: 30 } });

    const result = await carGenerationsApi.countMakes();

    expect(apiClient.get).toHaveBeenCalledWith(
      '/car-generations/car-makes/count',
      { parse: anyParser() }
    );
    expect(result.data).toEqual({ count: 30 });
  });

  it('countCarModels GETs /car-generations/car-models/count', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: { count: 75 } });

    const result = await carGenerationsApi.countCarModels();

    expect(apiClient.get).toHaveBeenCalledWith(
      '/car-generations/car-models/count',
      { parse: anyParser() }
    );
    expect(result.data).toEqual({ count: 75 });
  });
});
