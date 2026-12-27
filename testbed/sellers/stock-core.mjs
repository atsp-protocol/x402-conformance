// The stock package server in plain node:http: @x402/core, at the exact versions of ts/package-lock.json, without the guard
// that our example puts around its client.
import { startExample } from "../../ts/dist/example/server.js";
await startExample(process.env.X402_FACILITATOR_URL, "forgets", Number(process.env.PORT), "eip155:84532");
