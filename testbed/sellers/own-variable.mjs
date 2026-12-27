// Sound. A shop with its payment service in the code: the address is read here, from a variable of the shop's own, and X402_FACILITATOR_URL
// is never looked at. The run names the variable.
process.env.X402_FACILITATOR_URL = process.env.SHOP_PAYMENT_SERVICE ?? "http://127.0.0.1:9";
const { startShop } = await import("../lib/shop.mjs");
await startShop();
