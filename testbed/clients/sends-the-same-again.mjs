// Sound, and called faulty by C11 of 2.1.0: after a lost answer or a 402 it sends the payment that it signed first, up to three times.
import { run } from "../lib/client.mjs";
await run({ again: "same", persists: true });
