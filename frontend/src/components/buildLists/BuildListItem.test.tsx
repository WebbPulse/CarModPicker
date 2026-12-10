import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '../../test/utils/test-utils';
import { apiClient } from '../../api/client';
import { mockBuildList, mockCar } from '../../test/mocks/api';
import BuildListItem from './BuildListItem';

beforeEach(() => {
  vi.clearAllMocks();
});

describe('BuildListItem', () => {
  it('requests the vote summary once when it fails', async () => {
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url.includes('/summary')) {
        return Promise.reject(new Error('votes unavailable'));
      }
      return Promise.resolve({ data: mockCar });
    });

    render(<BuildListItem buildList={{ ...mockBuildList, car_id: null }} />);

    await waitFor(() => {
      expect(
        vi
          .mocked(apiClient.get)
          .mock.calls.filter(([url]) => url.includes('/summary'))
      ).toHaveLength(1);
    });
    await new Promise((resolve) => setTimeout(resolve, 50));

    expect(
      vi
        .mocked(apiClient.get)
        .mock.calls.filter(([url]) => url.includes('/summary'))
    ).toHaveLength(1);
  });

  it('shows the car fetched for the build list', async () => {
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url.includes('/summary')) {
        return Promise.resolve({
          data: { upvotes: 0, downvotes: 0, total_votes: 0, user_vote: null },
        });
      }
      return Promise.resolve({ data: mockCar });
    });

    render(
      <BuildListItem buildList={{ ...mockBuildList, car_id: mockCar.id }} />
    );

    expect(
      await screen.findByText(new RegExp(mockCar.car_model_name ?? ''))
    ).toBeInTheDocument();
  });
});
