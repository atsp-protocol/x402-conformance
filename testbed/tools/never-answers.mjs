// ONE FAULT: a call that carries a payment never gets an answer.
import { startBehindAFront } from "../lib/tool.mjs";
await startBehindAFront((call, _text, { on }) => { if (!call.params?._meta?.["x402/payment"]) on(); });
