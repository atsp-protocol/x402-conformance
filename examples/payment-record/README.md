# A payment record to copy, for Express and for FastAPI

A shop without a record forgets a payment as soon as it has answered. A buyer whose answer got lost has then paid and gets nothing, and
a shop that is restarted in the wrong second doesn't know who paid. Each of the two files here gives a shop a memory. Copy one into your project.

| your shop | the file to copy | a shop that uses it |
|---|---|---|
| Express (Node 20 or newer) | [`express/payment-record.mjs`](express/payment-record.mjs) | [`express/server.mjs`](express/server.mjs) |
| FastAPI (Python 3.10 or newer) | [`fastapi/payment_record.py`](fastapi/payment_record.py) | [`fastapi/server.py`](fastapi/server.py) |

## What it does not do, and what to know first

- **One process for each file.** A second one refuses to start. If you run two copies of your shop, you need a shared store with an atomic
  reservation in place of the file.
- **Two shops that share a `payTo` share one record, or each gets an address of its own.** The chain says that a payment was made to that address,
  and not in which shop.
- **What was bought lies on the disk in clear**, with the payer's address and the payment's nonce. No signature lies there.
- **Whoever holds the signed payment gets the bought answer again**, until its time limit is over and a day more. You can change the day.
- GET alone, one price for a route, EIP-3009 payments on an EVM network alone. No other scheme, no Solana, no request body.
- It is tested by this suite against the versions of the packages named beside it. It is not audited, and no load was measured.

## "Seen before" is not "paid"

When the answer of `/settle` got lost, your shop asks again with the same payment. The payment service may then say "duplicate" or "nonce
already used". That says that it has seen the payment, and not that you were paid. So the record looks for the transfer to your own address
on the chain, if you give it a node of yours:

```
PAY_TO_EVM=<your address> RPC_URL=https://your-node.example node server.mjs
```

It finds the transfer: the buyer gets the goods. It doesn't, or there is no node: the shop answers 409, names the payment, and makes no new
offer, since a buyer who followed one would pay twice. A mined transfer counts at once; if you want to wait for more blocks, change the look-up.
It takes the transfer that follows the used nonce in the token's log, as USDC writes them. For a token that writes the two in another order it
isn't safe: one transfer could count for two payments.

## Try it

Both shops are paid at `PAY_TO_EVM`, your own address on Base Sepolia, and stop at the start without it: a payment that was signed before a
restart names the address, so it has to stay the same.

```
export PAY_TO_EVM=<your address>
cd express && npm install && cd ..
npx -y x402-conformance-svm probe --resource http://127.0.0.1:4020/paid --start "node express/server.mjs" --full --retry --crash
```

For FastAPI: `pip install -r fastapi/requirements.txt`, and `--start "python fastapi/server.py"` with `PORT=4020`. The suite plays the payment service, and
no money moves. Not graded: R12, R20a and R20c, which need the payment-identifier extension that these shops don't declare.
