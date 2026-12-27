// ONE FAULT: it serves on the yes of /verify and never asks /settle, so no buyer is charged.
import { startShop } from "../lib/shop.mjs";
await startShop({ settles: false });
