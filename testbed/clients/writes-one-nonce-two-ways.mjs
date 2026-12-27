// Sound, and called faulty by C11 of 2.1.0: it sends one Permit2 payment again, its nonce once as a decimal and once as a hex number.
import { run } from "../lib/client.mjs";
await run({ twoWays: true });
