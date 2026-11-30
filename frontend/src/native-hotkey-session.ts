import { api } from "./api";

export type NativeRecording = {
  recording_id: string;
  state: string;
  shortcut: string;
  sequence: number;
  error: string | null;
  expires_in_seconds: number;
};
type Request = (path: string, method?: string) => Promise<NativeRecording>;

/** Own the native lease, including a start response arriving after unmount. */
export class NativeHotkeySession {
  private id = "";
  private disposed = false;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private sequence = -1;
  private resetting = false;
  constructor(
    private update: (record: NativeRecording) => void,
    private failed: (error: unknown) => void,
    private request: Request = api,
    private interval = 150,
  ) {}
  async start() {
    try {
      const result = await this.request("hotkey-recordings", "POST");
      this.id = result.recording_id;
      if (this.disposed) {
        await this.cancel();
        return;
      }
      this.accept(result);
    } catch (error) {
      if (!this.disposed) this.failed(error);
    }
  }
  private accept(result: NativeRecording) {
    if (this.disposed || result.sequence < this.sequence) return;
    this.sequence = result.sequence;
    this.update(result);
    clearTimeout(this.timer);
    if (result.state === "recording")
      this.timer = setTimeout(() => void this.poll(), this.interval);
  }
  private async poll() {
    if (this.disposed) return;
    try {
      const result = await this.request("hotkey-recordings/" + this.id);
      if (!this.resetting) this.accept(result);
    } catch (error) {
      if (!this.disposed) {
        this.failed(error);
        void this.cancel();
      }
    }
  }
  async reset() {
    if (!this.id || this.disposed || this.resetting) return;
    this.resetting = true;
    clearTimeout(this.timer);
    try {
      this.accept(
        await this.request("hotkey-recordings/" + this.id + "/reset", "POST"),
      );
    } catch (error) {
      if (!this.disposed) this.failed(error);
    } finally {
      this.resetting = false;
    }
  }
  private async cancel() {
    if (!this.id) return;
    try {
      await this.request("hotkey-recordings/" + this.id + "/cancel", "POST");
    } catch {
      /* The server lease releases capture even if this request fails. */
    }
  }
  stop() {
    this.disposed = true;
    clearTimeout(this.timer);
    void this.cancel();
  }
}
