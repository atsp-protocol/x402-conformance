// Sound, and called faulty by R31 of 2.1.0: its error stands behind a text that is longer than the 400 characters the check read.
import { startShop } from "../lib/shop.mjs";
await startShop({ error: (e) => `${"This shop explains at length how it sells and what a buyer can do next. ".repeat(12)}${e}` });
