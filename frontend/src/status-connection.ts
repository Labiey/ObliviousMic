type StatusSocket = Pick<
  WebSocket,
  "readyState" | "onopen" | "onclose" | "onerror" | "onmessage" | "close"
>;

/** Monitor transport only: never apply graphs or impose an inactivity deadline. */
export class StatusConnection {
  private socket: StatusSocket | undefined;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private stopped = true;
  private attempt = 0;

  constructor(
    private url: string,
    private callbacks: {
      connected: (reconnected: boolean) => void;
      disconnected: () => void;
      message: (data: string) => void;
      rejected: () => void;
    },
    private createSocket: (url: string) => StatusSocket = (url) =>
      new WebSocket(url),
  ) {}

  private opened = false;

  start() {
    if (!this.stopped) return;
    this.stopped = false;
    this.connect();
  }

  private retry() {
    if (this.stopped || this.timer !== undefined) return;
    const delay = Math.min(1000 * 2 ** Math.min(this.attempt++, 4), 15000);
    this.timer = setTimeout(() => {
      this.timer = undefined;
      this.connect();
    }, delay);
  }

  private connect() {
    if (this.stopped || this.socket) return;
    let socket: StatusSocket;
    try {
      socket = this.createSocket(this.url);
    } catch {
      this.callbacks.disconnected();
      this.retry();
      return;
    }
    this.socket = socket;
    const current = () => !this.stopped && this.socket === socket;
    socket.onopen = () => {
      if (!current()) return;
      this.attempt = 0;
      this.callbacks.connected(this.opened);
      this.opened = true;
    };
    socket.onmessage = (event) => {
      if (current() && typeof event.data === "string")
        this.callbacks.message(event.data);
    };
    socket.onerror = () => {
      if (current()) this.callbacks.disconnected();
      // The browser follows a failed connection with close; do not race it
      // with a second socket or a client-side timeout.
    };
    socket.onclose = (event) => {
      if (!current()) return;
      this.socket = undefined;
      this.callbacks.disconnected();
      if (event.code === 1008) {
        this.stop();
        this.callbacks.rejected();
      } else this.retry();
    };
  }

  /** A returned tab or restored network can retry immediately after a close. */
  resume() {
    if (this.stopped || this.socket) return;
    clearTimeout(this.timer);
    this.timer = undefined;
    this.connect();
  }

  stop() {
    this.stopped = true;
    clearTimeout(this.timer);
    this.timer = undefined;
    const socket = this.socket;
    this.socket = undefined;
    if (socket) {
      socket.onopen = socket.onclose = socket.onerror = socket.onmessage = null;
      socket.close();
    }
  }
}
