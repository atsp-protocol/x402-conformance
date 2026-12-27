// Sound, and called faulty by R31 of 2.1.0: it listens at an IPv6 address, which the check could not reach.
import { startShop } from "../lib/shop.mjs";
await startShop({ host: "::1" });
