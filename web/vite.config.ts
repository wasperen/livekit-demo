import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import type { IncomingMessage, ServerResponse } from "node:http";

import tailwindcss from "@tailwindcss/vite";
import { AccessToken } from "livekit-server-sdk";
import { defineConfig, loadEnv, type Plugin } from "vite";

// The voicemail project: its .env.local holds the LiveKit settings, the agent writes messages.jsonl there
const PROJECT = resolve(import.meta.dirname, "..");

function send(res: ServerResponse, status: number, body: unknown): void {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.end(JSON.stringify(body));
}

/** /api/token: a LiveKit token for a fresh room per call (the agent joins every new room).
 *  /api/messages: the saved messages, newest first. Dev server only: the secret never reaches the browser. */
function voicemailApi(): Plugin {
  const env = loadEnv("", PROJECT, "");
  return {
    name: "voicemail-api",
    configureServer(server) {
      server.middlewares.use("/api/token", async (_req: IncomingMessage, res: ServerResponse) => {
        const { LIVEKIT_URL: url, LIVEKIT_API_KEY: key, LIVEKIT_API_SECRET: secret } = env;
        if (!url || !key || !secret) {
          send(res, 500, { error: "LIVEKIT_URL, LIVEKIT_API_KEY en LIVEKIT_API_SECRET ontbreken in .env.local" });
          return;
        }
        const suffix = crypto.randomUUID().slice(0, 8);
        const room = `voicemail-${suffix}`;
        const token = new AccessToken(key, secret, { identity: `beller-${suffix}`, name: "Beller", ttl: "1h" });
        token.addGrant({ room, roomJoin: true, canPublish: true, canSubscribe: true, canPublishData: true });
        send(res, 200, { url, room, token: await token.toJwt() });
      });
      server.middlewares.use("/api/messages", async (_req: IncomingMessage, res: ServerResponse) => {
        let text = "";
        try {
          text = await readFile(resolve(PROJECT, "messages.jsonl"), "utf-8");
        } catch {
          // No messages saved yet
        }
        const records = text
          .split("\n")
          .filter((line) => line.trim())
          .flatMap((line) => {
            try {
              return [JSON.parse(line)];
            } catch {
              return [];
            }
          });
        send(res, 200, records.reverse().slice(0, 50));
      });
    },
  };
}

export default defineConfig({
  plugins: [tailwindcss(), voicemailApi()],
  server: { port: 5173 },
});
