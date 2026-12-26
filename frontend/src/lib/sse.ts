import { apiFetch } from './api';
import type { SSEEvent, TurnRequest } from '../types/tutor';

type StreamOptions = {
  onEvent: (event: SSEEvent) => void | Promise<void>;
  signal?: AbortSignal;
};

const EVENT_NAMES = new Set([
  'turn_started',
  'planning',
  'token',
  'block_start',
  'content_block',
  'quiz_card',
  'state_update',
  'done',
  'error',
]);

function abortError(): DOMException {
  return new DOMException('The request was aborted.', 'AbortError');
}

/** POST SSE cannot use EventSource. Decode bytes incrementally, then parse complete lines. */
export async function streamTutorTurn(
  sessionId: string,
  payload: TurnRequest,
  { onEvent, signal }: StreamOptions,
): Promise<void> {
  if (signal?.aborted) throw abortError();

  const response = await apiFetch(`/sessions/${encodeURIComponent(sessionId)}/turn`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify(payload),
    signal,
  });
  if (!response.body) throw new Error('SSE response has no body');

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let pending = '';
  let eventName = '';
  let dataLines: string[] = [];
  let reachedEnd = false;

  const throwIfAborted = () => {
    if (signal?.aborted) throw abortError();
  };

  const dispatch = async () => {
    if (!dataLines.length) {
      eventName = '';
      return;
    }
    const name = eventName;
    const data = dataLines.join('\n');
    eventName = '';
    dataLines = [];
    if (!EVENT_NAMES.has(name)) return;
    throwIfAborted();
    await onEvent({ event: name, data: JSON.parse(data) } as SSEEvent);
  };

  const consumeLine = async (line: string) => {
    if (line === '') {
      await dispatch();
      return;
    }
    if (line.startsWith(':')) return;
    const colon = line.indexOf(':');
    const field = colon < 0 ? line : line.slice(0, colon);
    let value = colon < 0 ? '' : line.slice(colon + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'event') eventName = value;
    if (field === 'data') dataLines.push(value);
  };

  const consumeText = async (text: string) => {
    pending += text;
    let newline = pending.indexOf('\n');
    while (newline !== -1) {
      const line = pending.slice(0, newline).replace(/\r$/, '');
      pending = pending.slice(newline + 1);
      await consumeLine(line);
      newline = pending.indexOf('\n');
    }
  };

  const onAbort = () => {
    void reader.cancel().catch(() => undefined);
  };
  signal?.addEventListener('abort', onAbort, { once: true });
  try {
    while (true) {
      throwIfAborted();
      const { value, done } = await reader.read();
      throwIfAborted();
      if (done) {
        reachedEnd = true;
        break;
      }
      await consumeText(decoder.decode(value, { stream: true }));
    }
    await consumeText(decoder.decode());
    if (pending) await consumeLine(pending.replace(/\r$/, ''));
    await dispatch();
  } finally {
    signal?.removeEventListener('abort', onAbort);
    if (!reachedEnd) {
      try {
        await reader.cancel();
      } catch {
        // Cancellation may already have closed the stream.
      }
    }
    reader.releaseLock();
  }
}
