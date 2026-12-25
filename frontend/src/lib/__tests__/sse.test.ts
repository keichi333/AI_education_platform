import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch } from '../api';
import { streamTutorTurn } from '../sse';
import type { SSEEvent, TurnRequest } from '../../types/tutor';

vi.mock('../api', () => ({ apiFetch: vi.fn() }));

const payload: TurnRequest = { request_id: 'req-1', intent: 'start' };

function chunkedResponse(chunks: Uint8Array[]): Response {
  let index = 0;
  return new Response(new ReadableStream<Uint8Array>({
    pull(controller) {
      if (index < chunks.length) controller.enqueue(chunks[index++]);
      else controller.close();
    },
  }), { headers: { 'Content-Type': 'text/event-stream' } });
}

describe('streamTutorTurn', () => {
  beforeEach(() => vi.mocked(apiFetch).mockReset());

  it('decodes UTF-8 and JSON across byte chunks and dispatches all seven event types', async () => {
    const events = [
      ['turn_started', { turn_id: 'turn-1', message_id: 'msg-1', request_id: 'req-1', kp_id: 'kp-1' }],
      ['planning', { turn_id: 'turn-1', decision: { rationale: '引导' } }],
      ['token', { turn_id: 'turn-1', message_id: 'msg-1', seq: 1, delta: '中文公式 $x$' }],
      ['quiz_card', { turn_id: 'turn-1', quiz: { quiz_id: 'q-1' } }],
      ['state_update', { turn_id: 'turn-1', kp_states: [] }],
      ['done', { turn_id: 'turn-1', message_id: 'msg-1', persisted: true }],
      ['error', { turn_id: 'turn-1', phase: 'execute', code: 'E', message: '失败' }],
    ] as const;
    const wire = events.map(([name, data], index) => {
      const json = JSON.stringify(data);
      const midpoint = index === 2 ? json.indexOf(',') + 1 : json.length;
      return `event: ${name}\r\ndata: ${json.slice(0, midpoint)}\r\ndata: ${json.slice(midpoint)}\r\n\r\n`;
    }).join('');
    const bytes = new TextEncoder().encode(wire);
    const chinese = new TextEncoder().encode('中');
    const split = bytes.findIndex((byte, index) => byte === chinese[0] && bytes[index + 1] === chinese[1]);
    expect(split).toBeGreaterThan(0);
    const cuts = [1, 12, split + 1, split + 2, bytes.length - 3, bytes.length];
    let start = 0;
    const chunks = cuts.map((end) => {
      const chunk = bytes.slice(start, end);
      start = end;
      return chunk;
    });
    vi.mocked(apiFetch).mockResolvedValue(chunkedResponse(chunks));
    const received: SSEEvent[] = [];

    await streamTutorTurn('session 1', payload, { onEvent: (event) => { received.push(event); } });

    expect(received.map((event) => event.event)).toEqual(events.map(([name]) => name));
    expect(received[2]).toMatchObject({ event: 'token', data: { delta: '中文公式 $x$' } });
    expect(apiFetch).toHaveBeenCalledWith('/sessions/session%201/turn', expect.objectContaining({
      method: 'POST',
      body: JSON.stringify(payload),
    }));
  });

  it('accepts LF boundaries and a final event without a terminating blank line', async () => {
    const wire = 'event: token\ndata: {"turn_id":"t","message_id":"m",\ndata: "seq":1,"delta":"ok"}';
    vi.mocked(apiFetch).mockResolvedValue(chunkedResponse([new TextEncoder().encode(wire)]));
    const onEvent = vi.fn();
    await streamTutorTurn('s', payload, { onEvent });
    expect(onEvent).toHaveBeenCalledWith({ event: 'token', data: { turn_id: 't', message_id: 'm', seq: 1, delta: 'ok' } });
  });

  it('cancels the reader and rejects with AbortError', async () => {
    const controller = new AbortController();
    const cancel = vi.fn();
    const stream = new ReadableStream<Uint8Array>({ cancel });
    vi.mocked(apiFetch).mockResolvedValue(new Response(stream));
    const onEvent = vi.fn();
    const pending = streamTutorTurn('s', payload, { onEvent, signal: controller.signal });
    await Promise.resolve();
    controller.abort();
    await expect(pending).rejects.toMatchObject({ name: 'AbortError' });
    expect(cancel).toHaveBeenCalled();
    expect(onEvent).not.toHaveBeenCalled();
  });
});
