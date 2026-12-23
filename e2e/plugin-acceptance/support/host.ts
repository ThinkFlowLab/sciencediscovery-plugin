import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const SUPPORT_DIR = path.dirname(fileURLToPath(import.meta.url));
export const WS_WS_URL = process.env.WS_WS_URL || "ws://127.0.0.1:19000/ws";
export const WS_BASE_URL = process.env.WS_BASE_URL || "http://localhost:5173";
export const WS_PYTHON = process.env.WS_PYTHON || process.env.WORKSWARM_PYTHON || "python3";
export const WS_DATA_DIR = process.env.WS_DATA_DIR || "";
export const MOCK_MCP_SCRIPT = path.join(SUPPORT_DIR, "mock_mcp_server.py");
export const OAUTH_MOCK_SCRIPT = path.join(SUPPORT_DIR, "oauth_mock.py");

export class GatewayClient {
  private readonly pending = new Map<
    string,
    { resolve: (value: any) => void; reject: (error: Error) => void; timer: NodeJS.Timeout }
  >();
  private seq = 0;

  private constructor(private readonly ws: WebSocket) {
    ws.addEventListener("message", (event) => {
      void this.onMessage(event.data);
    });
    ws.addEventListener("close", () => {
      for (const [, waiter] of this.pending) {
        clearTimeout(waiter.timer);
        waiter.reject(new Error("gateway WebSocket closed"));
      }
      this.pending.clear();
    });
  }

  static connect(url = WS_WS_URL, timeoutMs = 10_000): Promise<GatewayClient> {
    return new Promise((resolve, reject) => {
      let client: GatewayClient | undefined;
      const ws = new WebSocket(url);
      const timer = setTimeout(() => {
        ws.close();
        reject(new Error(`timed out connecting ${url}`));
      }, timeoutMs);
      ws.addEventListener("open", () => {
        clearTimeout(timer);
        client = new GatewayClient(ws);
        resolve(client);
      });
      ws.addEventListener("error", () => {
        clearTimeout(timer);
        reject(new Error(`cannot connect ${url}`));
      });
    });
  }

  private async onMessage(data: unknown): Promise<void> {
    let text: string;
    if (typeof data === "string") {
      text = data;
    } else if (data instanceof ArrayBuffer) {
      text = Buffer.from(data).toString("utf8");
    } else if (ArrayBuffer.isView(data)) {
      text = Buffer.from(data.buffer, data.byteOffset, data.byteLength).toString("utf8");
    } else if (data && typeof (data as Blob).text === "function") {
      text = await (data as Blob).text();
    } else {
      text = String(data);
    }
    let frame: any;
    try {
      frame = JSON.parse(text);
    } catch {
      return;
    }
    if (frame?.type !== "res" || typeof frame.id !== "string") return;
    const waiter = this.pending.get(frame.id);
    if (!waiter) return;
    this.pending.delete(frame.id);
    clearTimeout(waiter.timer);
    waiter.resolve(frame);
  }

  async request(method: string, params: Record<string, unknown> = {}, timeoutMs = 30_000): Promise<any> {
    const id = `req-${Date.now()}-${this.seq++}`;
    const response = await new Promise<any>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`${method} timed out after ${timeoutMs}ms`));
      }, timeoutMs);
      this.pending.set(id, { resolve, reject, timer });
      this.ws.send(JSON.stringify({ type: "req", id, method, params, is_stream: false }));
    });
    if (!response.ok) {
      throw new Error(`${method} failed: ${JSON.stringify(response.error ?? response.payload)}`);
    }
    return response.payload ?? {};
  }

  close(): void {
    this.ws.close();
  }
}

export function uniqueName(prefix: string): string {
  return `${prefix}-${crypto.randomBytes(4).toString("hex")}`;
}

export function stdioConfig(name: string, env: Record<string, string> = {}) {
  return {
    name,
    transport: "stdio",
    command: WS_PYTHON,
    args: ["-I", MOCK_MCP_SCRIPT],
    env,
    enabled: true,
  };
}

export async function registerAndConnect(
  gw: GatewayClient,
  name: string,
  env: Record<string, string> = {},
): Promise<void> {
  await gw.request("mcp.register_custom", stdioConfig(name, env));
  const connected = await gw.request("mcp.connect", { name });
  if (connected.type !== "connected") {
    throw new Error(`mcp.connect returned ${JSON.stringify(connected)}`);
  }
}

export async function deleteCustomQuietly(gw: GatewayClient, name: string): Promise<void> {
  try {
    await gw.request("mcp.delete_custom", { name });
  } catch {
    // Best-effort cleanup: the record may already be absent.
  }
}

export function stateJsonPath(dataDir = WS_DATA_DIR): string | null {
  if (!dataDir) return null;
  const candidate = path.join(dataDir, "agent", "workspace", "mcp", "state.json");
  return fs.existsSync(candidate) ? candidate : null;
}
