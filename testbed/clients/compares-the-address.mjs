// Sound, and called faulty by the client checks of 2.0.0: it refuses a 402 that names another address than the one it asked.
import { run } from "../lib/client.mjs";
await run({ compares: true });
