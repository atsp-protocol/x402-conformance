// Sound, and called faulty by R14, R20a, R20b and R20c of 2.1.0: who comes back within half a minute after a sale, with the same payment or with a new one under the same identifier, is told
// to wait (429 and Retry-After) and is charged nothing. After that the payment that bought the answer gets it from the record.
import { byNonce, startShop } from "../lib/shop.mjs";
await startShop({ late: "wait", nameOf: (p) => p.extensions?.["payment-identifier"]?.info?.id ?? byNonce(p),
  extensions: { "payment-identifier": { info: { required: false }, schema: { $schema: "https://json-schema.org/draft/2020-12/schema", type: "object",
    properties: { required: { type: "boolean" }, id: { type: "string", minLength: 16, maxLength: 128, pattern: "^[a-zA-Z0-9_-]+$" } }, required: ["required"] } } } });
