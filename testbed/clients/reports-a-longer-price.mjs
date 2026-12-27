// ONE FAULT: the price it tells its caller has a digit too many, so the right number stands inside a wrong one.
import { run } from "../lib/client.mjs";
await run({ says: (amount) => `${amount}0` });
