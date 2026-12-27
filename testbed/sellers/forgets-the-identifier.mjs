// ONE FAULT: it declares the payment identifier and never looks at one, so a buyer who signs anew under the same identifier is charged twice.
import { startShop } from "../lib/shop.mjs";
await startShop({ extensions: { "payment-identifier": { info: { required: false }, schema: { $schema: "https://json-schema.org/draft/2020-12/schema", type: "object",
  properties: { required: { type: "boolean" }, id: { type: "string", minLength: 16, maxLength: 128, pattern: "^[a-zA-Z0-9_-]+$" } }, required: ["required"] } } } });
