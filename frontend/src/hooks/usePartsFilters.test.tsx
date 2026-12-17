/**
 * Tests for usePartsFilters.
 */

import type { ReactNode } from 'react';
import { act, renderHook, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiClient } from '../api/client';
import { partsApi } from '../api/parts';
import { mockCar, mockCategory } from '../test/mocks/api';
import { readFiltersFromUrl, usePartsFilters } from './usePartsFilters';

function routerWrapper(initialEntries: string[]) {
  const Wrapper = ({ children }: { children: ReactNode }) => (
    <MemoryRouter initialEntries={initialEntries}>{children}</MemoryRouter>
  );
  return Wrapper;
}

/**
 * Returns the query params of the latest GET sent to a path.
 *
 * @param path - The request path to look for.
 * @returns The params of the latest matching call, or undefined if none.
 */
function paramsSentTo(path: string): unknown {
  const call = vi
    .mocked(apiClient.get)
    .mock.calls.filter(([url]) => url === path)
    .at(-1);
  return call?.[1]?.params;
}

beforeEach(() => {
  vi.clearAllMocks();

  vi.mocked(apiClient.get).mockImplementation((url: string) => {
    if (url === '/categories') {
      return Promise.resolve({ data: [mockCategory] });
    }
    if (url === '/part-manufacturers/') {
      return Promise.resolve({ data: [] });
    }
    if (url.startsWith('/car-generations/stats/car-makes')) {
      return Promise.resolve({ data: { Toyota: 1 } });
    }
    if (url.startsWith('/car-generations/car-makes/')) {
      return Promise.resolve({
        data: { items: [mockCar], next_cursor: null, has_next: false },
      });
    }
    if (url.startsWith('/car-generations/') && !url.includes('filter')) {
      return Promise.resolve({ data: mockCar });
    }
    if (url.startsWith('/car-generations')) {
      return Promise.resolve({
        data: { items: [mockCar], next_cursor: null, has_next: false },
      });
    }
    if (url === '/parts/filter-options') {
      return Promise.resolve({
        data: {
          category_ids: [mockCategory.id],
          part_manufacturer_ids: [],
          car_ids: [mockCar.id],
          make_names: ['Toyota'],
        },
      });
    }
    return Promise.resolve({ data: null });
  });
});

describe('usePartsFilters — initial state', () => {
  it('returns empty filters and default sort when no URL params and syncToUrl=false', async () => {
    const { result } = renderHook(() => usePartsFilters(), {
      wrapper: routerWrapper(['/parts']),
    });

    await waitFor(() => {
      expect(apiClient.get).toHaveBeenCalled();
    });

    expect(result.current.selectedCategoryIds).toEqual([]);
    expect(result.current.selectedMake).toBe('');
    expect(result.current.showUniversalParts).toBe(false);
    expect(result.current.sortParam).toBe('votes_desc');
    expect(result.current.hasActiveFilters).toBe(false);
  });

  it('exposes pagination defaults and derived params', () => {
    const { result } = renderHook(() => usePartsFilters(), {
      wrapper: routerWrapper(['/parts']),
    });

    expect(result.current.currentPage).toBe(1);
    expect(result.current.params.cursor).toBeUndefined();
    expect(result.current.params.limit).toBe(100);
    expect(result.current.params.sort).toBe('votes_desc');
  });
});

describe('usePartsFilters — setters', () => {
  it('toggleCategory adds then removes a category id', () => {
    const { result } = renderHook(() => usePartsFilters(), {
      wrapper: routerWrapper(['/parts']),
    });

    act(() => {
      result.current.toggleCategory('cat-1');
    });
    expect(result.current.selectedCategoryIds).toEqual(['cat-1']);

    act(() => {
      result.current.toggleCategory('cat-1');
    });
    expect(result.current.selectedCategoryIds).toEqual([]);
  });

  it('setSearchTerm + setPriceMin produce derived price_cents + search params', () => {
    const { result } = renderHook(() => usePartsFilters(), {
      wrapper: routerWrapper(['/parts']),
    });

    act(() => {
      result.current.setSearchTerm('intake');
      result.current.setPriceMin('25.50');
      result.current.setPriceMax('100');
    });

    expect(result.current.params.search).toBe('intake');
    expect(result.current.params.min_price_cents).toBe(2550);
    expect(result.current.params.max_price_cents).toBe(10000);
    expect(result.current.hasPriceRange).toBe(true);
  });

  it('setShowUniversalParts flips the universal param', () => {
    const { result } = renderHook(() => usePartsFilters(), {
      wrapper: routerWrapper(['/parts']),
    });

    act(() => {
      result.current.setShowUniversalParts(true);
    });

    expect(result.current.showUniversalParts).toBe(true);
    expect(result.current.params.universal).toBe(true);
  });

  it('narrows the parts request to the chosen car through car_ids', async () => {
    const { result } = renderHook(() => usePartsFilters(), {
      wrapper: routerWrapper(['/parts']),
    });

    act(() => {
      result.current.setSelectedGeneration(mockCar);
    });

    expect(result.current.params.car_ids).toEqual([mockCar.id]);
    expect(result.current.params).not.toHaveProperty('car_id');

    await partsApi.getPartsWithVotes(result.current.params);
    expect(paramsSentTo('/parts/with-votes')).toMatchObject({
      car_ids: [mockCar.id],
    });
    await waitFor(() => {
      expect(paramsSentTo('/parts/filter-options')).toMatchObject({
        car_ids: [mockCar.id],
      });
    });
  });

  it('clearAllFilters resets every user-driven filter', () => {
    const { result } = renderHook(() => usePartsFilters(), {
      wrapper: routerWrapper(['/parts']),
    });

    act(() => {
      result.current.setSearchTerm('brakes');
      result.current.setPriceMin('10');
      result.current.setShowUniversalParts(true);
      result.current.toggleCategory('cat-1');
    });
    expect(result.current.hasActiveFilters).toBe(true);

    act(() => {
      result.current.clearAllFilters();
    });

    expect(result.current.selectedCategoryIds).toEqual([]);
    expect(result.current.searchTerm).toBe('');
    expect(result.current.priceMin).toBe('');
    expect(result.current.showUniversalParts).toBe(false);
    expect(result.current.hasActiveFilters).toBe(false);
  });
});

describe('usePartsFilters — user-scoped variant', () => {
  it('forwards user_id into params when the option is set', () => {
    const userId = '11111111-1111-7111-8111-111111111111';
    const { result } = renderHook(() => usePartsFilters({ user_id: userId }), {
      wrapper: routerWrapper(['/parts']),
    });

    expect(result.current.params.user_id).toBe(userId);
  });
});

describe('usePartsFilters — cursor paging', () => {
  it('sends the next cursor for page two and drops it when filters change', () => {
    const { result } = renderHook(() => usePartsFilters(), {
      wrapper: routerWrapper(['/parts']),
    });

    act(() => {
      result.current.setPaginationInfo({
        has_next: true,
        next_cursor: 'cursor-page-2',
      });
    });
    act(() => {
      result.current.setCurrentPage(2);
    });

    expect(result.current.currentPage).toBe(2);
    expect(result.current.params.cursor).toBe('cursor-page-2');

    act(() => {
      result.current.setSearchTerm('brakes');
    });

    expect(result.current.currentPage).toBe(1);
    expect(result.current.params.cursor).toBeUndefined();
  });

  it('falls back to page one when no cursor is known for the page', () => {
    const { result } = renderHook(() => usePartsFilters(), {
      wrapper: routerWrapper(['/parts']),
    });

    act(() => {
      result.current.setCurrentPage(3);
    });

    expect(result.current.currentPage).toBe(1);
    expect(result.current.params.cursor).toBeUndefined();
  });
});

describe('usePartsFilters — initialising from the URL', () => {
  it('applies make, model, search, price and sort params once options load', async () => {
    const { result } = renderHook(() => usePartsFilters({ syncToUrl: true }), {
      wrapper: routerWrapper([
        `/parts?make=Toyota&model=Camry&search=brakes&min_price=10&sort=price_asc&category_ids=${mockCategory.id}`,
      ]),
    });

    await waitFor(() => {
      expect(result.current.isInitializedFromUrl).toBe(true);
    });

    expect(result.current.selectedMake).toBe('Toyota');
    expect(result.current.selectedModel).toBe('Camry');
    expect(result.current.searchTerm).toBe('brakes');
    expect(result.current.priceMin).toBe('10');
    expect(result.current.sortParam).toBe('price_asc');
    expect(result.current.selectedCategoryIds).toEqual([mockCategory.id]);
    await waitFor(() => {
      expect(result.current.generations.map((c) => c.id)).toEqual([mockCar.id]);
    });
  });

  it('selects the generation named by car_id and keeps the other params', async () => {
    const { result } = renderHook(() => usePartsFilters({ syncToUrl: true }), {
      wrapper: routerWrapper([`/parts?car_id=${mockCar.id}&search=brakes`]),
    });

    await waitFor(() => {
      expect(result.current.isInitializedFromUrl).toBe(true);
    });

    expect(result.current.selectedGeneration?.id).toBe(mockCar.id);
    expect(result.current.selectedMake).toBe('Toyota');
    expect(result.current.selectedModel).toBe('Camry');
    expect(result.current.searchTerm).toBe('brakes');
  });

  it('leaves state untouched when syncToUrl is off', async () => {
    const { result } = renderHook(() => usePartsFilters(), {
      wrapper: routerWrapper(['/parts?make=Toyota&search=brakes']),
    });

    await waitFor(() => {
      expect(result.current.availableMakes).toEqual(['Toyota']);
    });

    expect(result.current.isInitializedFromUrl).toBe(false);
    expect(result.current.selectedMake).toBe('');
    expect(result.current.searchTerm).toBe('');
  });
});

describe('readFiltersFromUrl', () => {
  it('drops unknown ids, unknown makes and invalid numbers', () => {
    const filters = readFiltersFromUrl(
      new URLSearchParams(
        'category_ids=a&category_ids=zzz&part_manufacturer_id=m&make=Nope&model=X&min_price=-1&max_price=abc&page=0'
      ),
      new Set(['a']),
      new Set(['m']),
      new Set(['Toyota'])
    );

    expect(filters.categoryIds).toEqual(['a']);
    expect(filters.partManufacturerIds).toEqual(['m']);
    expect(filters.make).toBe('');
    expect(filters.model).toBe('');
    expect(filters.priceMin).toBe('');
    expect(filters.priceMax).toBe('');
    expect(filters.page).toBe(1);
    expect(filters.sort).toBeNull();
    expect(filters.carId).toBeNull();
  });
});
