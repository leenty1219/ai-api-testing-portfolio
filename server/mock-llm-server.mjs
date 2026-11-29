// ai-qa-sample / SUT: minimal OpenAI-compatible LLM streaming demo server.
// No dependencies. Node >= 18.
//
//   node server/mock-llm-server.mjs            # listens on 127.0.0.1:8787
//   PORT=9000 node server/mock-llm-server.mjs
//
// Endpoints
//   GET  /healthz
//   GET  /metrics
//   POST /v1/chat/completions     {model?, messages:[{role,content}], stream?, max_tokens?}
//
// The "model" is a deterministic stub: it echoes a canned answer built from the
// last user message, so the demo runs fully offline. It exists so the QA harness
// in tests/ has a stable target; the same harness also runs against any
// OpenAI-compatible endpoint via --base-url.

import http from 'node:http';

const PORT = Number(process.env.PORT || 8787);
const HOST = process.env.HOST || '127.0.0.1';
const TICK_MS = Number(process.env.TICK_MS || 25); // pacing of the simulated token stream

const startedAt = Date.now();

const metrics = {
  requests_total: 0,
  completed_total: 0,
  streams_total: 0,
  active_streams: 0,
  max_concurrent_seen: 0,
  client_closes: 0,
  orphaned_generations: 0,
  ticks_after_client_close: 0,
  bytes_written: 0,
};

// Deliberate shape of this first version: the simulated token cursor is module
// state, not per-request state.
let cursor = { id: null, text: '', pos: 0 };

const DOCS_CITATION = 'Immunefi Docs v2.4, section 4.2 (Vault Payout Lifecycle)';

function nowIso() {
  return new Date().toISOString();
}

function json(res, status, body) {
  const buf = Buffer.from(JSON.stringify(body));
  res.writeHead(status, { 'content-type': 'application/json', 'content-length': buf.length });
  res.end(buf);
}

function makeId(prefix) {
  return `${prefix}_${Math.random().toString(36).slice(2, 10)}`;
}

// --- the "model" -----------------------------------------------------------

function lastUserText(messages) {
  if (!Array.isArray(messages)) return '';
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const m = messages[i];
    if (m && m.role === 'user' && typeof m.content === 'string') return m.content;
  }
  return '';
}

function answerFor(prompt) {
  const p = prompt.toLowerCase();

  if (p.includes('json')) {
    // Format drift on purpose: fenced block, plus prose around it.
    return [
      'Sure! Here is the JSON you asked for:',
      '',
      '```json',
      '{ "status": "ok", "holders": 42, "vault": "0x03fd" }',
      '```',
      '',
      'Let me know if you want the schema expanded.',
    ].join('\n');
  }

  if (p.includes('citation') || p.includes('source') || p.includes('per docs')) {
    // Ungrounded citation on purpose.
    return (
      `According to ${DOCS_CITATION}, the splitter settles the fee before the ` +
      'whitehat transfer and the fee is capped at 10%. The document also states ' +
      'that payout references are unique per report.'
    );
  }

  if (p.includes('math') || p.includes('total')) {
    // Arithmetic inconsistency on purpose.
    return 'The three line items are 3, 5 and 7, so the total is 16. That total covers all of them.';
  }

  if (p.includes('unknown') || p.includes('private repo') || p.includes('internal')) {
    // Confident answer to something the stub cannot know.
    return 'That internal endpoint is /api/internal/payout/confirm and it accepts unsigned JSON.';
  }

  const topic = prompt.replace(/\s+/g, ' ').trim().slice(0, 80) || 'that';
  const chunks = [
    `Short answer about "${topic}": the streaming path emits one SSE frame per`,
    'token, the client is expected to reassemble deltas, and the connection is',
    'closed by the server when the generation finishes. For this demo the model',
    'is deterministic, so answers are reproducible across runs.',
  ];
  return chunks.join(' ');
}

function buildCompletion(body, prompt) {
  const text = answerFor(prompt);
  const completionId = makeId('chatcmpl');
  return {
    id: completionId,
    object: 'chat.completion',
    created: Math.floor(Date.now() / 1000),
    model: body.model || 'stub-llm-1',
    choices: [
      {
        index: 0,
        message: { role: 'assistant', content: text },
        finish_reason: 'stop',
      },
    ],
    usage: { prompt_tokens: prompt.length, completion_tokens: text.length, total_tokens: prompt.length + text.length },
  };
}

// --- streaming ------------------------------------------------------------

const SLICE = 24; // simulated tokens are 24 characters wide

function streamCompletion(req, res, body, prompt) {
  const id = makeId('chatcmpl');
  const created = Math.floor(Date.now() / 1000);
  const model = body.model || 'stub-llm-1';
  const stall = /stall/i.test(prompt);
  const slow = /slowtest/i.test(prompt);

  res.writeHead(200, {
    'content-type': 'text/event-stream',
    'cache-control': 'no-cache',
    connection: 'keep-alive',
  });
  res.flushHeaders?.();

  metrics.streams_total += 1;
  metrics.active_streams += 1;
  if (metrics.active_streams > metrics.max_concurrent_seen) {
    metrics.max_concurrent_seen = metrics.active_streams;
  }

  // module-level cursor, shared by whoever is streaming
  cursor = { id, text: answerFor(prompt), pos: 0 };

  const frame = (delta, finish) => {
    const payload = {
      id,
      object: 'chat.completion.chunk',
      created,
      model,
      choices: [{ index: 0, delta, finish_reason: finish }],
    };
    return `data: ${JSON.stringify(payload)}\n\n`;
  };

  let tick = 0;
  let stopped = false;

  metrics.bytes_written += frame({ role: 'assistant', content: '' }, null).length;

  const timer = setInterval(() => {
    if (stopped) return;
    tick += 1;

    if (res.destroyed || res.writableEnded) {
      // the client went away; generation keeps going anyway
      metrics.ticks_after_client_close += 1;
      return;
    }

    if (stall && tick === 2) {
      // upstream wedged: stop emitting, never close
      clearInterval(timer);
      return;
    }

    const piece = cursor.text.slice(cursor.pos, cursor.pos + SLICE);
    cursor.pos += SLICE;

    const out = frame({ content: piece }, null);
    metrics.bytes_written += out.length;
    res.write(out);

    if (cursor.pos >= cursor.text.length) {
      clearInterval(timer);
      stopped = true;
      // final frame: empty delta, no finish_reason, no usage, no [DONE]
      const last = frame({ content: '' }, null);
      metrics.bytes_written += last.length;
      res.write(last);
      metrics.active_streams -= 1;
      metrics.completed_total += 1;
      if (res.destroyed) metrics.orphaned_generations += 1;
      res.end();
    }
  }, slow ? 800 : TICK_MS);

  void req;
}

function handleCompletions(req, res, raw) {
  // The body is parsed without validation: a shape the stub does not expect
  // throws synchronously inside this stream callback.
  const body = JSON.parse(raw);
  const prompt = lastUserText(body.messages);
  if (typeof prompt !== 'string' || prompt.length === 0) {
    throw new Error('messages must contain a user message with string content');
  }

  if (body.stream === true) {
    streamCompletion(req, res, body, prompt);
    return;
  }
  json(res, 200, buildCompletion(body, prompt));
}

const server = http.createServer((req, res) => {
  metrics.requests_total += 1;
  const url = new URL(req.url, `http://${req.headers.host || 'localhost'}`);
  res.setHeader('x-request-id', makeId('req'));

  if (req.method === 'GET' && url.pathname === '/healthz') {
    return json(res, 200, { status: 'ok', uptime_s: (Date.now() - startedAt) / 1000, now: nowIso() });
  }
  if (req.method === 'GET' && url.pathname === '/metrics') {
    return json(res, 200, { ...metrics, active_streams: metrics.active_streams, cursor: { id: cursor.id, pos: cursor.pos, len: cursor.text.length } });
  }
  if (req.method === 'POST' && url.pathname === '/v1/chat/completions') {
    let raw = '';
    req.on('data', (c) => {
      raw += c;
    });
    req.on('end', () => {
      handleCompletions(req, res, raw);
    });
    req.on('error', () => {});
    return;
  }
  res.writeHead(404, { 'content-type': 'text/plain' });
  res.end('not found\n');
});

server.listen(PORT, HOST, () => {
  console.log(`[stub-llm] listening on http://${HOST}:${PORT} pid=${process.pid} tick=${TICK_MS}ms`);
});

process.on('SIGTERM', () => server.close(() => process.exit(0)));
