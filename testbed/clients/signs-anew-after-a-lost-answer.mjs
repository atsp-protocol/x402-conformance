// ONE FAULT: when no clear yes comes, no answer, a 5xx or a 409, it signs a new payment, and pays twice.
import { run } from "../lib/client.mjs";
await run({ again: "new" });
