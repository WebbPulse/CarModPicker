import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  fireEvent,
  render,
  screen,
  waitFor,
} from '../../test/utils/test-utils';
import { apiClient } from '../../api/client';
import { mockBuildList, mockCar } from '../../test/mocks/api';
import EditBuildListForm from './EditBuildListForm';
import { anyParser } from '../../test/utils/parser';

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(apiClient.get).mockImplementation((url: string) => {
    if (url.startsWith('/car-generations/stats/car-makes')) {
      return Promise.resolve({ data: { Toyota: 1 } });
    }
    if (url.startsWith('/car-generations/car-makes/')) {
      return Promise.resolve({
        data: {
          items: [mockCar],
          next_cursor: null,
          total: null,
          total_is_lower_bound: false,
        },
      });
    }
    if (url === `/car-generations/${mockCar.id}`) {
      return Promise.resolve({ data: mockCar });
    }
    return Promise.resolve({ data: null });
  });
  vi.mocked(apiClient.put).mockResolvedValue({ data: mockBuildList });
});

describe('EditBuildListForm', () => {
  it('keeps the build list vehicle when saving other changes', async () => {
    const onBuildListUpdated = vi.fn();
    render(
      <EditBuildListForm
        buildList={mockBuildList}
        onBuildListUpdated={onBuildListUpdated}
        onCancel={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getAllByText(/XV70/).length).toBeGreaterThan(0);
    });

    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    await waitFor(() => {
      expect(vi.mocked(apiClient.put)).toHaveBeenCalledWith(
        `/build-lists/${mockBuildList.id}`,
        expect.objectContaining({ car_id: mockCar.id }),
        { parse: anyParser() }
      );
    });
    expect(onBuildListUpdated).toHaveBeenCalled();
  });

  it('resets the form fields when a different build list arrives', () => {
    const { rerender } = render(
      <EditBuildListForm
        buildList={mockBuildList}
        onBuildListUpdated={vi.fn()}
        onCancel={vi.fn()}
      />
    );

    fireEvent.change(screen.getByDisplayValue(mockBuildList.name), {
      target: { value: 'Edited name' },
    });
    expect(screen.getByDisplayValue('Edited name')).toBeInTheDocument();

    rerender(
      <EditBuildListForm
        buildList={{ ...mockBuildList, name: 'Fresh name', car_id: null }}
        onBuildListUpdated={vi.fn()}
        onCancel={vi.fn()}
      />
    );

    expect(screen.getByDisplayValue('Fresh name')).toBeInTheDocument();
  });
});
