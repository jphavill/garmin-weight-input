import { afterEach, expect, it, vi } from 'vitest';
import { pages, request } from './api';
afterEach(() => {
  vi.unstubAllGlobals();
});
it('uses the same-origin dashboard and preserves filters while paging', async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(Response.json({ total: 2, items: [1] }))
    .mockResolvedValueOnce(Response.json({ total: 2, items: [2] }));
  vi.stubGlobal('fetch', fetch);
  expect(await pages('sessions?grades=V4&outcome=all')).toEqual([1, 2]);
  expect(fetch).toHaveBeenLastCalledWith(
    '/api/v1/bouldering/sessions?grades=V4&outcome=all&limit=200&offset=1',
    expect.objectContaining({
      method: 'GET',
      cache: 'no-store',
    }),
  );
});
it('reports storage errors without rendering raw server errors', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(new Response('raw', { status: 503 })),
  );
  await expect(request('metadata')).rejects.toThrow(
    'Check the server storage and migrations.',
  );
});
