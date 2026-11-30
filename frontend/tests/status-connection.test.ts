import assert from "node:assert/strict";
import test from "node:test";
import { StatusConnection } from "../src/status-connection";

class Socket {
  readyState = 0;
  onopen: ((e: any) => void) | null = null;
  onclose: ((e: any) => void) | null = null;
  onerror: ((e: any) => void) | null = null;
  onmessage: ((e: any) => void) | null = null;
  closes = 0;
  open() {
    this.readyState = 1;
    this.onopen?.({});
  }
  fail(code = 1006) {
    this.readyState = 3;
    this.onclose?.({ code });
  }
  close() {
    this.readyState = 3;
    this.closes++;
  }
}

function fixture() {
  const sockets: Socket[] = [],
    connected: boolean[] = [],
    messages: string[] = [];
  let disconnected = 0,
    rejected = 0;
  const connection = new StatusConnection(
    "ws://localhost/ws/v1/events",
    {
      connected: (again) => connected.push(again),
      disconnected: () => {
        disconnected++;
      },
      rejected: () => {
        rejected++;
      },
      message: (data) => messages.push(data),
    },
    () => {
      const socket = new Socket();
      sockets.push(socket);
      return socket as unknown as WebSocket;
    },
  );
  return {
    connection,
    sockets,
    connected,
    messages,
    counts: () => ({ disconnected, rejected }),
  };
}

test("connecting and open sockets have no elapsed-time or inactivity cutoff", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const f = fixture();
  f.connection.start();
  t.mock.timers.tick(24 * 60 * 60 * 1000);
  assert.equal(f.sockets.length, 1);
  assert.equal(f.sockets[0].closes, 0);
  f.sockets[0].open();
  t.mock.timers.tick(7 * 24 * 60 * 60 * 1000);
  f.connection.resume();
  assert.equal(f.sockets.length, 1);
  assert.equal(f.sockets[0].closes, 0);
  assert.deepEqual(f.connected, [false]);
  f.connection.stop();
});

test("abnormal close reconnects automatically and ignores events from the retired socket", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const f = fixture();
  f.connection.start();
  const first = f.sockets[0];
  first.open();
  const oldMessage = first.onmessage!,
    oldClose = first.onclose!;
  first.onerror?.({});
  assert.equal(f.sockets.length, 1);
  first.fail();
  t.mock.timers.tick(999);
  assert.equal(f.sockets.length, 1);
  t.mock.timers.tick(1);
  const second = f.sockets[1];
  oldMessage({ data: "stale" });
  oldClose({ code: 1006 });
  second.open();
  second.onmessage?.({ data: "fresh metrics" });
  assert.deepEqual(f.messages, ["fresh metrics"]);
  assert.deepEqual(f.connected, [false, true]);
  t.mock.timers.tick(60000);
  assert.equal(f.sockets.length, 2);
  f.connection.stop();
});

test("retries have bounded backoff with no retry limit, and resume retries immediately", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const f = fixture();
  f.connection.start();
  for (let i = 0; i < 30; i++) {
    f.sockets.at(-1)!.fail();
    const delay = Math.min(1000 * 2 ** Math.min(i, 4), 15000);
    t.mock.timers.tick(delay - 1);
    assert.equal(f.sockets.length, i + 1);
    t.mock.timers.tick(1);
    assert.equal(f.sockets.length, i + 2);
  }
  f.sockets.at(-1)!.fail();
  f.connection.resume();
  assert.equal(f.sockets.length, 32);
  f.connection.resume();
  assert.equal(f.sockets.length, 32);
  f.sockets.at(-1)!.open();
  f.sockets.at(-1)!.fail();
  t.mock.timers.tick(1000);
  assert.equal(f.sockets.length, 33); // Successful open resets the backoff.
  f.connection.stop();
});

test("logout or unmount cancels retry and suppresses late open, message and close callbacks", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const f = fixture();
  f.connection.start();
  const first = f.sockets[0];
  const opened = first.onopen!,
    closed = first.onclose!,
    message = first.onmessage!;
  f.connection.stop();
  opened({});
  message({ data: "stale" });
  closed({ code: 1006 });
  f.connection.resume();
  t.mock.timers.tick(60000);
  assert.deepEqual(f.connected, []);
  assert.deepEqual(f.messages, []);
  assert.equal(first.closes, 1);
  assert.equal(f.sockets.length, 1);
  const g = fixture();
  g.connection.start();
  g.sockets[0].fail();
  g.connection.stop();
  t.mock.timers.tick(60000);
  assert.equal(g.sockets.length, 1);
});

test("policy rejection stops retrying until reauthentication instead of hammering the server", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const f = fixture();
  f.connection.start();
  f.sockets[0].fail(1008);
  f.connection.resume();
  t.mock.timers.tick(60000);
  assert.equal(f.counts().rejected, 1);
  assert.equal(f.sockets.length, 1);
});

test("a socket-construction failure can recover without reloading the page", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let attempts = 0;
  const socket = new Socket();
  const connected: boolean[] = [];
  const connection = new StatusConnection(
    "ws://localhost/",
    {
      connected: (again) => connected.push(again),
      disconnected() {},
      message() {},
      rejected() {},
    },
    () => {
      if (++attempts === 1) throw new Error("temporary transport failure");
      return socket as unknown as WebSocket;
    },
  );
  connection.start();
  t.mock.timers.tick(1000);
  socket.open();
  assert.equal(attempts, 2);
  assert.deepEqual(connected, [false]);
  connection.stop();
});
