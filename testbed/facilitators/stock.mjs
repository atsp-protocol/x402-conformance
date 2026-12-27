// The payment service of the stock packages, at the exact versions of ts/package-lock.json, with a refusal where the package throws.
process.env.STOCK_CAUGHT = "1";
await import("../../ts/dist/example/stock-facilitator.js");
