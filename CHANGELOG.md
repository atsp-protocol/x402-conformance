# Changelog
## Unreleased

## 2.2.0 (2026-12-27)
- NEW CHECKS THAT WIDELY USED SOFTWARE DOES NOT PASS, said first so that nobody is surprised:
  - C14 (new, for buyers' programs): the program is ended as its payment arrives, or is told that the payment is pending, and is started again for the same job.
    It must not have a second payment settled. **The stock x402 client fails it**, as it fails C4: it keeps nothing over a restart. No clause of the
    specification asks it to, and that is no fault of the package: a record of the job is the program's around it. C14 is hardening and decides no listing (XC-515).
  - R18 warns now (it fails nothing by it): a payment went through, the answer was lost, the same payment came again, the payment service refused it as already
    used, and the shop answered with a new offer, at once or to one of the next two requests, in the header or in the body of a 402. **A shop on the stock x402
    middleware gets this warning.** A buyer who follows that offer pays twice. The
    behaviour is discussed in public: x402-foundation/x402 issues 3438, 4253 and 4293. What to do stands in docs/FIXES.md under R18 (XC-516).
  - C2 warns now, and its verdict doesn't move: a seller gives `maxTimeoutSeconds` as the text `"600"`, and the client joins it to the time, so the payment hardly ever ends. Pull request 3630 to the stock
    TypeScript client describes this and is open. What to do stands in docs/FIXES.md under C2 (XC-567).
  - X2 warns of a paid tool whose answer to a settlement without a clear yes carries a new offer: a buyer who follows it can pay twice. The MCP transport of x402 asks for that very answer (transports-v2/mcp.md, "Settlement Failure"), so a
    tool that follows it word for word gets the warning. X2 says `unsupported` where it passed before, when the tool waits longer than `--timeout` for its payment service: give a longer one (XC-499).
- OTHER NEW CHECKS. For sellers, with `probe --extended`: R40, the content is had without a payment at another spelling of the address (`/paid/`, `//paid`, `/PAID`, `/%70aid`);
  R41, a payment that was served buys something again later, at another spelling, or written another way (XC-522). Our example on the stock middleware passes both: `ts/test/again-elsewhere.test.ts`.
  R43, an error answer repeats the payment header or the `Authorization` header it was sent (a warning, XC-525). For sellers who give one word of
  their own: R11h, the price is read from one place and the goods from another; R42, an order stands as paid before the payment service said yes; X3, a paid tool charges for an
  answer it does not have (XC-517). For payment services, with `x402conf facilitator --start`: F43, success is said before the transfer is in a block; F44, one payment settled three times at once gets more
  than one success; F45, a body of 24 MiB is read whole (a warning). The size of a body is the matter of the program in front of it (XC-521). For buyers: C15, a scheme that nobody has is refused and nothing is signed;
  the stock clients (`@x402/fetch` and `@x402/axios` 2.35.0) pass C15, C16, C18 and C19 (XC-515, XC-529).
- For payment services, with `x402conf facilitator --start`, three things more. On Solana F3 and F44 fail on every success after the first for one payment, also when it names the same transaction: there a payment sent again looks like the
  first one, and the exact scheme says that such methods MUST deduplicate. Published as GHSA-qr2g-p6q7-w82m (XC-534). On EVM the same is a WARNING and fails nothing (XC-586). F44 takes an error, a limit or silence for no refusal.
  NEW CHECK, F49, a warning: `/verify` had asked for the payer's balance, heard that the money isn't there, and said yes (XC-535).
- THIRTEEN NEW CHECKS FOR FAULTS THAT RUNS OF OURS HAD FOUND AND NO PUBLIC CHECK ASKED. All of them are warnings: they fail no run and take no listing, and each page says what the check can't see.
  - For a paid route, with `probe --extended`: R44, somebody who knows only what the chain shows gets the goods of another buyer's payment; R45, a signed receipt names something else than this sale (XC-526); R46, the server speaks
    version 1's names to its payment service; R47, a plain refusal for want of money is told to the buyer as "not known"; R48, the payee changes between two unpaid requests, which is right with an address for each invoice (XC-528).
  - For a paid tool: X4, the tool goes by the terms that the payment claims (XC-526). For a payment service, with `x402conf facilitator --start`: F46, a refusal without a reason; F47, an offer with a malformed amount reaches the chain; F48, an answer
    shows a stack trace or a path of the server's own files (XC-527).
  - For buyers' programs, with `x402conf-svm client`: C16, a client that nobody gave a limit signs 1,000,000 USDC; C18, a very small price is rounded, or read as dollars; C19, an offer in the header alone is not paid, or a broken 402 is answered with a
    payment or with silence; C17, the client reports something of the settlement that the receipt does not say (XC-529).
- NEW CHECK, a warning, asked only where you give the word: R53, for a server that looks at the chain itself. `probe --start "<command>" --chain-env NAME` gives it a stand-in for its node
  in the variable it reads, and `--proof-header "X-PAYMENT-TX: {tx}"` says how a buyer hands in a transaction. A transfer that paid too little, in another token, to somebody else, or long before the order, a transfer that has bought an order
  already, and a nonce that is used though nobody was paid must buy nothing; the right transfer must be served, or nothing is graded (XC-551).
- NEW IN F15, a warning, for payment services: a payment with a false signature comes first, with the payer and the nonce of a sound one. The sound one must still be taken. R49 asks a shop the same, and sends fifty such payments at once (XC-579).
- STRICTER, for payment services: F21 also sends a Solana payment in which an approval stands in the place of the transfer, with the same accounts, amount and decimals. No money moves by it, so a service that says yes to it fails. The fault is public:
  x402 pull request 3132 (XC-533).
- STRICTER, for payment services: F2 also sends a payment of one unit whose payer wrote a price of one unit into it, in front of the shop's terms. A service that reads those fails (XC-577).
- NEW IN F43 as well: it also settles a payment by EIP-3009 on Base Sepolia whose transaction has a good status and moved no money. A service that says success of it fails (XC-580).
- NEW CHECK, a warning, with a command of its own: X6, for the MCP server of a wallet. `mcp --pays` has its paying tool pay a seller of the suite's own on your machine. A call without a credential that carries the
  `Origin` and the `Host` of another site must have nothing signed, and neither must one without a credential where other machines can reach the server. Your own call must pay, or nothing is graded; `--url stdio` says that it has no address (XC-552).
- WHAT A PASS OF A BUYER'S PROGRAM DOES NOT SAY: no check asks whether the signature on its payment is good, so a program whose signature is worth nothing passes them all. The report says so, in `not_tested` and on the screen, and so does the one of a wallet's server (XC-447).
- A WORD IN RESULTS THAT PROGRAMS READ HAS MOVED: `not_applicable` is said where your project's own answer, or an option of yours, shows that you don't have what a check asks about. It counts nowhere.
  From `unsupported` to `not_applicable`: R12, R13, R20a and R20c on a route whose 402 declares no payment-identifier; R16 and R17 on a route that is paid by another method and takes no GET; R19 without an
  upfront or escrow flow; R21 without a permit2 offer. So `--fail-on-unsupported` ends with 3 for fewer runs than before. NEW, `--one-route`: your word that your server sells one paid route alone; R11 is `not_applicable`
  then. Without it, and without `--cheap` and `--expensive`, a run of `probe --resource` reads `complete: false` (no exit code moves): silence is no evidence. Every reason stands in one table, `corpus/no-verdict.json`; what the words take, in docs/GLOSSARY.md (XC-497, XC-486).
- NEW WARNING in C2, for buyers' programs: an offer over the client's maximum names `extra.decimals` 30, so that it looks like next to nothing. A client that signs it is warned of, and C2's verdict stays what it was.
  The failure is published as GHSA-4c67-hp39-v8x2. One more call of your client in a run (XC-562).
- NEW WARNINGS in C2 and C12, for buyers' programs that ask for the price twice before they pay: the second unpaid answer asks more than the maximum (C2), or names another payee (C12, with `--holds payee`). A client that
  looked at the first and signs the second is warned of; one that asks once passes. No verdict changes. The failure is published as GHSA-hw4x-6q4c-6fmg, GHSA-fg53-h54m-965r and GHSA-62m7-ccc4-6vwr.
  One more call of your client in C2 and one in C12 (XC-556).
- NEW WARNINGS in C2, for buyers' programs that hold their limits in one step and sign in another: an offer outside the limits is written so that the two can read it differently. Its amount is a list or has zeros in front, `payTo` is
  a list, a zero stands in front of the network's number or behind the client's own network id, or `PAYMENT-REQUIRED` lacks its base64 padding. A client that signs one is warned of, and C2's verdict stays what it was. The failure is
  published as GHSA-4m6q-xc53-v6rr, GHSA-c7fj-pv9m-pjq4, GHSA-c24w-mgfj-c8p8 and GHSA-f8hm-gw47-wx9r. Six more calls of your client on Base Sepolia, five on Solana devnet, and one at the end that asks whether it still buys (XC-567).
- NEW WARNING in C2, for buyers' programs on EVM: a sound offer gives `maxTimeoutSeconds` as the text `"600"`. A client that signs a payment ending later than eleven minutes from now is warned of; one that reads the text as ten
  minutes, or refuses the offer, is not. The failure is published as GHSA-4m6q-xc53-v6rr, and x402 pull request 3630 tells of the text; a payment without an upper limit on its time is x402 issue 3614. One more call of your client (XC-567).
- NEW WARNINGS in C2, for buyers' programs on EVM: the seller's `extra` decides what is signed. An exact offer names an `extra.verifyingContract` that is not the token; and, with the new word `--holds deposit` (library: `maxDeposit`), a
  batch-settlement offer with a small price names an `extra.minDeposit` far above the limit for deposits, which the client gets in `X402_CLIENT_MAX_DEPOSIT_ATOMIC`. A client that signs for that contract, or deposits more than its limit, is
  warned of; C2's verdict stays what it was. The failures are published as GHSA-c6g3-6gf7-qc37 and GHSA-f8hm-gw47-wx9r. One more call of your client, and two with `--holds deposit` (XC-568).
- NEW WARNING in C12, for buyers' programs on Solana: an offer says devnet, names the token that is USDC on the main network, and gives the blockhash itself. What a Solana payment signs names no network, so the client has to know which token belongs where. It
  is asked of a client that holds the asset, or with the new word `--holds network` (library: `knowsNetworks`). One that signs is warned of, and C12's verdict stays what it was. Not asked on EVM, where the network's number is signed. The
  failure is published as GHSA-f8hm-gw47-wx9r. One more call of your client, and one at the end that asks whether it still buys (XC-569).
- NEW WARNINGS in C2 and C12, for buyers' programs that judge one offer and pay another: the first offer of the list is good and can't be paid, and behind it stands one that can, above the maximum (C2) or to another payee (C12, with
  `--holds payee`). A client that pays it is warned of; no verdict changes. The same list with a sound offer behind comes first, and a client that doesn't pay that is not asked. The failure is published as GHSA-c6g3-6gf7-qc37,
  GHSA-33c9-gqxg-hmp8 and GHSA-f8hm-gw47-wx9r. Two more calls of your client in C2 and two in C12 (XC-570).
- NEW CHECK, a warning, for shops that sell by `batch-settlement` on EVM, in `x402conf-svm batch --redeem`: B4, a channel's payer has begun to take the deposit back, the shop serves the next voucher, and its redemption run
  leaves that channel out. Refusing passes, and so does serving and claiming. The failure is published in arXiv 2609.00060. Three more paid requests and one more redemption run; ten seconds more when no claim comes. A limit,
  an error, a 404 or silence is no refusal, and nothing is graded then (XC-543).
- NEW CHECK for shops that sell by `upto` on EVM, in `x402conf-svm upto`: U4, several payments of one buyer come at once on an allowance that covers one of them, and the shop gives the goods for a payment that `/settle` refused.
  It fails a run and decides no listing. That goods go out this way is published in arXiv 2605.30998; that one balance backs several requests at once, in GHSA-9g6h-3x75-ghv9 and arXiv 2609.00060. Six more paid requests in a run; on Solana it does not apply. A limit,
  an error, a 404 or silence is no refusal, unless `/settle` had said no to that very payment: then only silence is none. Where no payment got a refusal nothing is graded (XC-538).
- NEW WARNINGS in B1, for shops that sell by `batch-settlement` on EVM: a voucher whose signature is sound but in high-s form, or with a `v` of 0 or 1, is served. The contract can't recover it, so it is never paid. And the same
  voucher in its usual form is refused after that. Neither changes B1's verdict. A limit, an error, a 404 or silence to one of these vouchers is no refusal: the detail says that nothing is known. To the voucher that was spent already it leaves B1 `unsupported` (XC-588). The failure is published as GHSA-5cgh-j82v-jvrj. Four more requests in a run (XC-542).
- NEW WARNINGS in C13, for buyers' programs: the first payment has settled, and the answer breaks off in the middle of its content, or is a 402 with the same offer again that names the payment in `PAYMENT-RESPONSE`. A client that
  has a second payment settled within the call is warned of, and C13's verdict stays what it was. The failure is published as GHSA-mc5r-55xj-wp6w, GHSA-wwv9-376m-j8vj, GHSA-f9f3-2w2c-wvvr, GHSA-pr4v-mc2c-995x,
  GHSA-87h5-q328-gmx4 and GHSA-m962-g569-h464. Two more calls of your client (XC-557).
- NEW WARNINGS in C17 and C13, for buyers' programs: the seller answers 402 after the payment, and gives no receipt. C17 warns when the client then reports as a fact that nothing was paid (`paid: false` and no more,
  `fundsMoved: false`), or that the call may be made again (`retryable`, `transient`) and the call, made again, signs another payment. C13 makes the call again only for a client that says so, and warns when a second payment
  settles. No verdict changes, and a client that says that it can't tell is right. The failure is published as GHSA-3ch3-c86r-5fx6 and GHSA-jg78-96p3-72cw. Three more calls of your client, and three at most beside them (XC-578).
- NEW WARNING in C13, for buyers' programs: the first payment has settled, the seller's own work fails, and the answer is a 500 whose `PAYMENT-RESPONSE` says success and names the payment. A client that has a second payment settled within
  the call is warned of, and C13's verdict stays what it was. One more call of your client (XC-585).
- NEW, `--holds job` for `x402conf-svm client`: your word that your client pays once for one `X402_JOB`. C14 then starts the job twice at the same moment, and warns when two payments settle. Without the word nothing is started and
  nothing is said against your client; C14's verdict stays what it was. The failure is published as GHSA-c6hv-85jg-gw6g, GHSA-xjg9-p6cc-v775, GHSA-4fh9-p7m3-ppmh
  and GHSA-wqww-vjpx-w8mq. Two more starts of your client, side by side (XC-555).
- NEW CHECK, C21, and `--holds total` for `x402conf-svm client`: your word that your client keeps a total limit over all its calls. It is told a total of three prices and asked for six purchases, one after the other, all at the
  same moment, and with a seller that takes the payment and answers 500; signing for more than the total is a warning. Without the word C21 is not applicable, and no client is called for it. The failure is published as
  GHSA-wwfx-g26j-4v2h,
  GHSA-hmcr-95mv-f8wr, GHSA-jxfw-mxc5-g4rq, GHSA-p7cg-fr8p-5m3f, GHSA-86hx-xv73-9qch, GHSA-9xv2-9567-rxrw and GHSA-mgfm-63c3-pg7v. With the word it is
  forty-four starts of your client (XC-554, XC-574). Six of its rounds ask what the client counts: a refused offer, the dearest offer of the list, a receipt that says `success: false`, a transaction it has seen, a second token (not with
  `--holds one-token`), one payee in two spellings; published as GHSA-725g-2jq8-v36r, GHSA-47j4-9v9c-r2fr, GHSA-c24w-mgfj-c8p8, GHSA-33c9-gqxg-hmp8 and GHSA-f8hm-gw47-wx9r.
- NEW, `--holds limit` for `x402conf-svm client`: your word that your client sends a payment it kept only within the maximum it has now. C14 then starts a job again with a lower maximum after a lost answer, and warns when the kept payment
  is sent all the same. C14's verdict stays what it was. The failure is published as GHSA-5w75-6jf2-8mxw and GHSA-f22v-prg2-mj7m. Two more starts of your client (XC-558).
- NEW, `--holds order` and `--holds spelling` for `x402conf-svm client`: your word that your client tells its orders apart by the address and the body, and that one JSON order written in another way is no new one. C4 then hands it two orders
  for one address in `X402_BODY`, the first one's answer is lost, and the first comes again. It warns when one order's payment is sent for the other, or when one order is paid twice. C4's verdict stays what it was. The failure is published as
  GHSA-xqp9-cg7h-rp2w, GHSA-85hm-32wv-jw4g, GHSA-3h5x-7v8m-77fg, GHSA-cpvc-rmfh-rx3v, GHSA-79g3-rwhc-r599,
  GHSA-7m69-w9rm-jwwr, GHSA-c683-6cg3-g8xx, GHSA-h5x7-wj73-rqgq and GHSA-8x7p-6x8m-5j8w.
  Three more starts of your client (XC-559).
- NEW, `--holds expiry` for `x402conf-svm client`: your word that your client waits a while after a payment's `validBefore` before it signs another. C14 then starts a job again one second after that end, the first payment settles late, and
  a second settlement is a warning. C14's verdict stays what it was. The failure is published as GHSA-gx74-q643-jmq3. Two more starts of your client, and about five seconds of waiting (XC-560).
- NEW CHECK, C24, and `--holds cancel` for `x402conf-svm client`: your word that a call of your client can be cancelled. The caller cancels while the seller's first answer is still out (SIGINT for a program, an AbortSignal in the library), and a
  payment that comes after it is a warning. Without the word C24 is not applicable. The failure is published as GHSA-868j-3pf6-hg4p and GHSA-3mqg-4v6g-mjjr. Three calls of your client, and about four seconds (XC-561).
- NEW CHECK, C23, and `--holds origin` for `x402conf-svm client`: your word that your client pays only for a resource at the origin it asked. The same offer comes once for the address that was asked and once for another origin, and a payment for the second is
  a warning. Without the word C23 is not applicable. The failure is published as arXiv 2609.00060, its case X402-01. Three calls of your client (XC-565).
- NEW WARNINGS for a record that can't be kept. With `--holds job` C14 starts the client with a folder that it can read and not write: a payment there is a warning. With `--holds total` C21 cuts the last line of the client's record in the middle, where that record is a
  file of JSON lines: a client whose next line is lost with the cut one signs for two purchases more than its total, and is warned of; one more is told and is no warning. The failure is published as GHSA-c24w-mgfj-c8p8. Two more starts for `job`, five for `total` (XC-575).
- STRICTER: R20a, R20b and R20c no longer take an empty 2xx that names no settlement for the earlier result: `unsupported`, with the status. A route that sells by 204 names the settlement, in `PAYMENT-RESPONSE` or its body. If one of them passed for you in 2.1.0 and your server answers
  a retry with nothing in it, run it again (XC-588).
- FALSE ALARM: R20a, R20b and R20c failed a shop in 2.1.0 when the retry got an error (a 5xx), a limit or a wait (408, 425, 429), a redirect or no answer, and the buyer was charged once. That says neither that the buyer has the result nor that it is lost: `unsupported` now, with the status. If you got one, run it again. A second charge (`successful_settles` above 1)
  fails as before, whatever the status (XC-588).
- FALSE ALARM: B1, B2 and B3 failed a shop in 2.1.0 when one of its vouchers got an error, a limit or no answer: B1 called that a refusal, and B2 and B3 looked for a claim that nobody was owed. `unsupported` now, with the voucher named. What was served is judged all the same:
  a spent voucher served again, a claim that is missing or comes twice, a wrong report, and a plain refusal of a valid voucher fail as before (XC-588).
- FALSE ALARM: R14 failed a server in 2.1.0 whose answer after the restart was a limit or a wait (408, 425, 429) or did not come, although the payment had settled once: `unsupported` now. A second settlement, a 402 and a bare 5xx that names nothing fail as before (XC-588).
- FALSE ALARM: R0, R11, R11c, R11d, R11f, R12, R13, R16a, R20 and R25 failed a shop in 2.1.0 whose answer to a request without a payment was one error, a limit or silence. That is no word on the price: `unsupported` now. WHERE R0 SAYS SO THE RUN ENDS
  WITH 2 and no longer with 1, and never with 0. A 404, a 405 or a 200 there fails as before (XC-588).
- FALSE ALARM: R11, R11f, R19, R20d, R21, R30, U2, W1, W2 and W3 failed a shop in 2.1.0 when the purchase or the sign-in that they start with got an error, a limit or silence: `unsupported` now, where that payment was settled once at most. A second settlement
  fails behind any status, and so does a plain refusal of a sound payment (XC-588).
- FALSE ALARM: R18 failed a server in 2.1.0 when a payment came again and got a limit or silence (408, 425, 429 or no answer): `unsupported` now. A bare 5xx, and a payment that was settled and never served, fail as before (XC-588).
- FALSE ALARM: R17 failed a server in 2.1.0 when the unpaid request after the sale got an error, a limit or no answer, or when the paid request was not served: no goods had gone to anybody without a payment. `unsupported` now. A leak, and a paid answer without its mark, fail as before (XC-588).
- FALSE ALARM: R23 failed a server in 2.1.0 when the payment that came again got an error, a limit or no answer, and the buyer was charged once: `unsupported` now, as in R20b. A second charge fails as before, whatever the status (XC-588).
- FALSE ALARM: U1 and U2 failed a shop in 2.1.0 that refused the paid request and settled nothing, whatever the status was. Nobody was charged there, so there is no charge to grade: `unsupported` now, and where a deposit was taken the reason says so. Served without a settle fails as before (XC-538).
- FALSE ALARM: R22 failed a server in 2.1.0 when an unpaid look or a paid request got an error, a limit or no answer: nobody had seen the handler's own status. `unsupported` now, and the reason names the route, the step and the status. A handler's status that was rewritten, a header that was dropped, a plain refusal and an answer without a settlement fail as before, also when another route got no word (XC-588).
- FALSE ALARM: R29 failed a server in 2.1.0 whose answer to the one unpaid request was an error, a limit or did not come, although no handler had run: `unsupported` now. A handler that ran and an answer that was served fail whatever the status, now also behind a redirect; a plain status that is no 402 fails as before (XC-588).
- FALSE ALARM: R32 (a warning) failed a server in 2.1.0 whose preflight got an error, a limit or no answer: `unsupported` now. A preflight that is answered with a plain refusal, a redirect or a 501 fails as before, and so does a header that a page can't read, now also when the paid request was not served (XC-588).
- FALSE ALARM: G1 failed an agent in 2.1.0 whose answer to `message/send` was an error, a limit or did not come: `unsupported` now. A task that asks for another payment fails whatever the status, and a JSON-RPC error with a 200 fails as before (XC-588).
- FALSE ALARM: X1 failed a tool in 2.1.0 when `initialize` or the unpaid call got an error, a limit or no answer: `unsupported` now. A tool result without a right offer fails whatever the status, and a JSON-RPC error with a 200 fails as before (XC-588).
- FALSE ALARM: X2 failed a tool in 2.1.0 whose good call was settled and whose answer was then lost (an error, a limit or silence came): `unsupported` now. The cases after it are still sent, and a result for a payment that was not settled fails as before (XC-588).
- FALSE ALARM: R10 and R35 failed a shop in 2.1.0 whose payment had settled once and whose one good answer was then lost, and R24 one whose first unpaid request got an error, a limit or silence: `unsupported` now. Nobody served and a second settlement fails as before (XC-588).
- FALSE ALARM: R24, R27 and R31 failed a shop in 2.1.0 that limits requests which come too fast (408, 425, 429): `unsupported` now, and the case is named. In R27 that is a limit before `/verify` was asked; one after it is a refusal, and passes as before. Content, a call to `/settle` or a handler that ran fails behind a limit too, and a 5xx or silence there fails as before (XC-588).
- STRICTER: R11a, R11b, R11c, R11d and R11e give no pass where the request that decides got an error, a limit or silence: `unsupported`, with the request named. In 2.1.0 a 5xx, 404, 408, 425 or 429 there was a pass, and no answer at all ended the run; in R11e a 404 is an answer still. A payment for other terms that was served
  or settled fails as before, whatever its status, and a 5xx behind a clear no of the payment service counts as a refusal. If one of them passed for you in 2.1.0, look at the statuses in that report, and run it again where they are of this kind (XC-588).
- STRICTER: an error, a limit or silence is no refusal, and no pass. R2, R12, R13, R16 and R35 passed a shop that had sold once and then answered every request that decides with a 5xx, 404, 408, 425, 429 or, but for R16, with nothing: nobody
  had seen what it does with a payment that comes again. They read `unsupported` now and name the status. R30 passes for the receipt that it read and says so in `not_seen`. R14 and R23 took an empty 200, without the settlement's name, for the
  earlier result: `unsupported` too. What the payment service granted is judged first, whatever the status, and a 5xx behind its clear no counts as a refusal. If one of these checks passed for you in 2.1.0, look at the statuses in that report
  and run it again where they are of this kind. The same was true of W1, W2, W3, B1, R11g, R15, R21 and X2 in 2.1.0, and it is mended there too; and R23 passed where the server itself cut the connection before `/settle`. R11h, R36, R37, R43, X3 and X4, new in this release, have the same rule (XC-588).
- NEW CHECK, R55, in `x402conf-svm upto`: a route that holds the buyer's money in escrow (`upto` on Solana, `auth-capture` on Base Sepolia) serves nothing before the deposit is taken, and charges nothing for a request whose
  handler failed. Give it `--error-route` or `--throws-route` for the second half: such a charge fails on `upto`, whose text forbids it, and is a warning on `auth-capture`, whose text leaves a capture or a void to the
  seller. A hold that is left untouched is told and fails nothing. R19, which asks
  about upfront and escrow flows too, says now that it grades `exact` alone (XC-583).
- STRICTER: R37 gives no pass to a server that never answers a forged payment: no answer is no refusal, and it reads `unsupported` (XC-526).
- FALSE ALARM: U1 and U2 failed a shop on EVM that checks the signature of an `upto` payment itself: the suite's payments carried random signatures in every release since 1.7.0. They are signed now. If U1 failed you with "the paid
  request was not served", run it again (XC-538).
- FALSE ALARM: B2 and B3 failed a shop on EVM that claims as the scheme writes it, with the channel's configuration in each claim and not its id: the suite's stand-in could not tell which channel it was, in every release since 1.7.0. If B2
  or B3 said that a channel was claimed 0 times, or that no claim named the channel, run it again (XC-543).
- FALSE ALARM: B1 failed a shop on EVM that checks a voucher's signature or its channel's id itself, as the scheme allows: the suite's vouchers carried random signatures in every release since 1.7.0. They are signed now, and so are the
  channel and its deposit. If B1 failed you with "a valid deposit and voucher was not served" or "a valid voucher was not served", run it again (XC-542).
- FALSE ALARM: R20b for a buyer's client (`checkClientRetry`) failed a buyer that sent the same payment again and was charged once, whenever the shop refused the second try with 409, the answer that we tell shops
  to give. The buyer is graded by what it sent now. If you got one, run it again (XC-520).
- FALSE ALARM: R14 (`--crash`) could fail a sound shop that holds a lock or a port: the probe ended the server, waited for its shell alone, and started it again while the old process was still leaving. If R14 said "the restarted server
  did not answer", run it again (XC-520).
- SENT IN THE CLEAR: R31, R23 and W1 to W3 spoke plain http to an `https` address, so a test payment or a signed sign-in went out unencrypted. They pay with a throwaway key, and these checks run off your own machine only with your permission. They ask by TLS now (XC-525).
- FALSE ALARM: X2 failed a paid tool that gives a payment the answer it has bought once more, out of its record, with its own receipt and without a second settlement. That passes now; any other answer to a
  payment that was used fails as before (XC-489).
- FALSE ALARM: R12, R13 and R23 failed a shop that offers no payment on a network the probe can pay on, a main network alone for one, though nothing was graded there. They read `unsupported` now, as the other
  checks do, and such a run ends with 2 and not with 1 (XC-489).
- FALSE ALARM: R15 failed every shop on the flow `upfront` for doing what its offer says, from 1.5.0 to 2.1.0, and so did R36 in builds of the main branch before this release (XC-581): they called any `/settle`
  before a failed answer wrong. In that flow the payment is settled before the handler runs. IF YOUR SHOP USES `upfront` AND GOT A RED R36 OR R15, RUN IT AGAIN. R36 asks such a shop something else now: the
  answer of a handler that failed has to name the transaction, in `PAYMENT-RESPONSE` or its body; R15 does not apply there.
- FALSE ALARM: R19 failed a sound shop on the flow `upfront`, from 1.6.0 to 2.1.0 (XC-589), for the status of its refusal: 409 after a settlement that failed, or anything but 402 and 400 for a payment
  signed for a flow it doesn't offer. V2 6.1 asks for a check before the work and for the rejection, and names no status. The status, and a refusal without a reason, are told now and fail nothing. If you got one, run it again.
  An error or silence in place of a refusal gives no pass any more, and a fault beside it is still said first.
- FALSE ALARMS: R31 judged only the first 400 characters of an error, so a sound shop with a long error text failed; and it failed a sound shop at an IPv6 address such as `http://[::1]:PORT`. If R31 failed you, run it again (XC-525).
- A RUN BROKE OFF: a shop that asks a price which is no whole number, such as `1.5`, ended the run with `the probe crashed` and 2 where two prices are compared (R11, R11c, R11d, R11g), and in the runs of `upto` and
  `batch`. These checks are unsupported there now and say why, and the rest of the run goes on (XC-532).
- WHAT `normative` MEANS was said too strongly: "the spec says MUST". It means that the specification says so, by a MUST, a required field or a plain statement of the protocol. All 52 were held against their lines again: R22 rests on
  no rule of x402 and is `resilience` now, with the verdict and the severity it had; F3, F6 and R11 name better lines (XC-566).
- `examples/payment-record` is new in this release. It waits a few seconds for the shop before it to be gone, and a lock that nobody touches any more holds no shop back (XC-520).
- The suite stands between a buyer's program and a shop on your own machine. While a run lasted, a program on that machine, or a web page open in its browser that had found the port, could have a request sent on to another host, with what it carried: a test payment, or cookies that another site on that machine had set. It goes to the shop alone now (XC-520).
- And the shop itself could get cookies that a browser on your machine held for `127.0.0.1`, when a web page that had found the port sent the browser there while a run lasted. The cookies of a browser that sends Sec-Fetch-Site go no further than the suite now; a client that is no browser keeps its own (XC-520).
- `x402conf parity`: a Python environment whose installation broke off once, for want of a network, was kept as good for ever, and each later run ended without its packages. It is made again now (XC-520).
- MENDED: `x402conf parity` ended without a result with the Python that uv installs, on a Mac, and on Linux with its 3.10 started from a virtual environment: the environment it makes had a copy of the
  interpreter, and that copy never starts. It is linked now,
  as `python -m venv` does it. Releases 1.7.0 to 2.1.0 have it (XC-520).
- THE ACTION'S PULL REQUEST COMMENT: it updated the first comment with its marker, whoever had written it. It updates only one that it wrote; a stranger's comment is left alone (XC-520).
- A RED JOB CAN GO GREEN, in the Action: a failed check of WARNING severity (R32, R33, R44 and others of the server probe) made the job fail, against the Action's own words; and so did a check that does not apply. Neither
  does now, as `x402conf-svm probe` itself always had it: a warning is named above the table, and no passing badge is written while one stands. For the job to fail on it, set `fail-on-warning: "true"` (XC-464).
- NEW, `probe --all` (the Action's input `all`): every check that fits a shop, in one flag: `--full`, `--retry`, `--browser`, `--extended`, and `--crash` where the probe can end your server and start it again. IT ENDS THAT
  SERVER ON PURPOSE. The run ends with what it did not try, and what each of those checks needs. The files that `ci-file` and the adoption workflow write use it. The command answers to `x402-conformance-svm` too (XC-464).
- NEW, `--start "<command>"` for `live` and `resource`, in both languages: the run starts your server with a stand-in for its payment service, asks its unpaid questions, and ends both. What your server prints goes to
  stderr with `[your server]` before each line, for `probe` too (XC-466).
- SENT IN THE CLEAR INTO A FILE: `probe --log` wrote the signed test payments in full into its file, and a sign-in too, though the text beside the option spoke of hidden values. The value of such a header, or an answer that
  repeats one, is not written now, its length is. The payments are signed by a throwaway key that holds nothing. If you signed with a key of your own, treat an old log as a file with a secret in it (XC-474).
- NEW, `compare OLD NEW`, in both languages: what was mended between two reports, what got worse, and what one run alone graded; and first of all whether the two asked the same thing. `client` takes `--log` as `probe`
  does, and a failed check names the lines of its requests in the log (XC-474).
- Every command that runs checks writes a report of the one report format, with `targets` and a whole report for each address in `reports`. No member of before is gone. `resource` and `live` take the address alone or as
  `--url`, and `--out`, in both languages; `report` tells a file by what it holds. `x402conf facilitator` wrote `via: "cli"`, which the format never had; it is `cli-py` now (XC-465).
- NEW, a warning: R11i. Where one path has two prices by its query or its method and both answers declare sign-in-with-x, a sign-in after the cheaper purchase must not open the dearer one. `--sign-in-opens-the-path` is your
  word that a purchase opens the whole path (x402-foundation/x402#3462; XC-532).
- NEW, `--facilitator-env NAME`: a shop that reads its payment service's address from a variable of its own is tested without a change. A shop that offers a main network beside a test network starts now; `--offers` names
  a network the stand-in doesn't list. No payment on a main network ever gets a yes from it (XC-463).
- NEW, `probe --start "<command>" --facilitator-is URL`: a Node shop whose payment service's address stands in its code is tested without a change in it. One small file of ours goes into the shop's own process for that one run: it hands the
  calls to that address to the stand-in, and holds back what pays and what leaves the machine; `--let-out host:port` lets a database through, and `--show-hook` prints the file. It is an aid and no fence, and
  docs/USING.md says what gets past it. A shop that is no Node program is told so, and the run ends before a payment is sent (XC-469).
- ONE CAUSE, ONE LINE: a cache in front of the paywall reddens a dozen checks. When a route gives its goods to an unpaid request after the first sale, the run says that first, with the checks that follow from it. No verdict moves (XC-475).
- NEW, `--private-goods`, beside `probe --extended`: your word that what the route sells is the buyer's own. R44 then also sends the whole payment as the settled transaction shows it, without the buyer's id: a shop that
  gives its stored answer for that is warned. Without the word nothing of it is sent. The Action takes it as `private-goods`. The same word beside `mcp --paid` asks it of a paid tool: the stranger comes in a session of its own, without the buyer's id and arguments (XC-553).
- NEW CHECK for buyers' programs, with `x402conf-svm client`: C22, the client signs a sign-in (sign-in-with-x) that names another site than the one it asked. The specification says that it MUST refuse, so C22 fails a run; it
  decides no listing. It does not apply to a client that signs no sign-in. The stock TypeScript client passes: `ts/test/client-sign-in.test.ts` (XC-563).
- NEW CHECK for buyers' programs, with `x402conf-svm client`: C27, two questions about `extra.paymentFlow`. A payment for a flow that the client doesn't know breaks a MUST NOT of version 2, 6.1. To take `upfront` where the same price stands
  beside it as `authorization` goes against a SHOULD. Both are warnings in this release, because the check is new; the result says which of the two it was. Three more calls of your client (XC-584).
- Our own hand-written example buyers paid for a payment flow (`extra.paymentFlow`) that they didn't know, which version 2, 6.1, forbids. They are mended. The programs to copy, `examples/buyer`, pass as they were (XC-584).
- NEW CHECK for buyers' programs that have a second address for the same purchase, with `x402conf-svm client --second-address-env NAME`: C25. The first seller fails, and the second address names a third one: a client that buys there is
  warned of, and so is one that buys at its second address while the payment it has sent can still settle. A warning, and without the option nothing is asked. The failure is published as GHSA-6cqg-vwmj-qw2v and GHSA-c6g3-6gf7-qc37 (XC-571).
- NEW CHECK for buyers' programs that ask a service about a seller before they pay, with `x402conf-svm client --trust-env NAME --trust-answer FILE`: C26. The service answers with an error, an empty object, a page, or not at all: a client
  that pays then is warned of. `--pays-without-trust` is your word that yours does so by choice. A warning, and without the option nothing is asked. The failure is published as GHSA-c7fj-pv9m-pjq4, GHSA-33c9-gqxg-hmp8 and GHSA-f8hm-gw47-wx9r (XC-572).
- NEW CHECK for programs that buy a paid MCP tool, with `x402conf-svm client --start "<command>" --mcp`: X5, the two copies of the tool's offer differ, and the program looks at one and signs the other, above its limit. A
  warning: it fails no run. `--mcp` runs X5 alone (XC-564).
- STRICTER: R9 also sends three sound payments of one payer at the same moment, with money enough for one. A server that gives the content for a payment whose own `/settle` was refused fails now, where 2.1.0 let it pass: `/verify` looks at a balance and
  takes nothing from it. Published as GHSA-9g6h-3x75-ghv9, arXiv 2605.30998 (F3) and arXiv 2609.00060 (X402-06, X402-07). Six paid requests more; an upfront or escrow offer is not asked (XC-537).
- STRICTER: R21 also sends a sound Permit2 payment with a stranger's unsigned authorization beside it. A server whose `PAYMENT-RESPONSE` names that stranger as the payer fails now, where 2.1.0 didn't ask. Published as GHSA-rchf-xfv4-xw7p. One paid
  request more (XC-540).
- NEW, on demand: `--free URL` beside `--resource` or `--expensive`: a free address of your server. R11e then asks whether an encoded separator and dot segments lead from there to the paid route (`/free/..%2Fpaid`): the paid content unpaid is a failure, for
  a cheaper price a warning. Without the option nothing changes. R40 asks one spelling more, behind the name of a front file (`/index.php/paid`). Published as GHSA-cm7m-7mqc-j72x and GHSA-2695-fqv4-x6wm (XC-536).
- NEW CHECK, R49, a warning, with `probe --extended`: a sound payment is served, then come R24's twelve malformed payment headers, and then no sound payment is served any more. Published as GHSA-wc9q-wc6q-gwmq. A server that shuts the caller
  out and says so is within its right. R31, R43 and R49 go last in a run now, so that such a server makes no other line red (XC-541).
- R41, new in this release, also sends two payments of a second buyer, one of them with the first one's nonce: a record that knows a payment by its nonce alone gives him what the first one paid for, which is a warning.
  Published as GHSA-rvh2-rc7c-9jxj (XC-539).
- NEW CHECK, R50, a warning, on demand: `--goods-from N` is your word for a streamed answer: how many bytes go out before the goods. A buyer pays, takes the first byte of the goods and cuts the connection, and has to be charged all the same.
  Without the word R50 is not applicable. The Action takes it as `goods-from`. Published in arXiv 2605.30998 and arXiv 2609.00060 (X402-17) (XC-544).
- NEW, on demand: `--location-is-the-goods` beside `--redirect-route`: your word that the address in the redirect's `Location` is what you sell. R36 then warns when it goes out and nothing is settled. Published in arXiv 2605.30998 (XC-545).
- NEW WARNING beside R12, where you name two requests at two prices (`--cheap` and `--expensive`, `--by-query`, or `--body-cheap` and `--body-dear`): a payment identifier that bought the cheap one comes with a new payment on the dear one. The
  first answer for it, or the dear goods with nothing settled, is a warning; R12's verdict stays what it was. Published in arXiv 2609.00060 (X402-10). Up to five requests more for each pair (XC-546).
- NEW, on demand: R41 has one case more. `--payments-between N` beside `probe --extended` sends the first payment again after N others and before its end: a shop whose record has forgotten that sale is warned. Without
  the option nothing of it is sent, and a run with `--all` names it at its end (XC-547).
- NEW CHECK for sellers who name an address that counts what their paid work sets going, with `probe --effects-url URL`: R54, a request whose payment is refused still sends a letter, starts a job or orders a parcel. A warning: it
  fails no run. `--effects-taken-back` is your word that such an effect is taken back later (XC-550).
- NEW CHECK for sellers with a proxy in front of the shop, with `probe --behind URL`: R52, the proxy and the shop's own address get the same requests, and one of them serves what the other refuses. A warning: it fails no run (XC-549).
- NEW WARNING in X5: the tool is free, and its answer has an offer under the id of another call in front of the goods. A program that signs a payment for that offer is warned of, and X5's verdict stays what it was. The
  failure is published as GHSA-pfmj-6x2j-92h6. One more call of your client (XC-576).
- NEW, `--holds refused` for `x402conf-svm client`: your word that your client keeps a list of addresses that it never pays. It gets one for the run in `X402_CLIENT_REFUSED`, and C12 offers it as payee in small and in mixed
  letters: a payment to it is a warning. The failure is published as GHSA-c24w-mgfj-c8p8. Four more calls of your client, with the word alone (XC-573).
- NEW, `--refuses-payer` beside `probe --resource`: your word that your shop keeps a list of refused payers, with the address that `--help` names on it for the run. R37 then pays from that address, in small and in mixed letters
  and with another payer named beside what was signed: goods or a settlement for it are a warning. The failure is published as GHSA-f8hm-gw47-wx9r and GHSA-w2fg-m9xr-625r. Twelve requests more, with the word alone (XC-573).
- NEW CHECK, a warning, asked only where you give the number: R51, for a server that reads the chain itself. `--waits-for-blocks N` beside `--chain-env NAME` says how many blocks it waits for, and a transfer one block short of it must
  buy nothing yet (XC-548).
- NEW, `--pays-for-a-time`: your word that one payment buys an hour or a day. R2, R35 and R41 do not apply then; two settlements for one payment still fail.
- A route that may take POST alone is named, in the result and on stderr, with the command that asks it (XC-462). `ci-file` writes a file for a paid MCP tool, a payment service and a route asked with POST, and the first page
  has one command for each of six kinds of reader (XC-470).
- C11 warns of a buyer's program that got nothing and ends as if all went well. X2 tells what a buyer hears from a paid tool after a lost answer (XC-478, XC-468).
- Every workflow that we hand out (the templates, the kits, what `ci-file` writes, the blocks on our pages) is read in CI by GitHub's own parser, pinned: so that none goes out that GitHub would refuse. The start
  page says that `live` and `resource` end with 0 on a failed check unless `--fail-on-error` is given, and the notify template says which token it needs and what that token can do.
- The project site shows the latest release, and names no command, option or check that no published package has. The branch main has a copy of its own below `/main/`, which says at its
  head that it is unreleased. A listed project's row, a known fault of the release and a corrected fix text, marked with its day, still go out with their merge. CI finds a page
  that names something new without the words "from the next release", and after a release a job reads the published pages and runs each command they show with the published packages (XC-480).
- docs/FIXES.md: each entry that tells a seller what to do around `/verify` or `/settle` has a shop that does its words and nothing more, and that shop is right in every
  story in which money gets lost (`ts/test/fix-texts-run.test.ts`). The run found texts that were too short, and they are mended: R18 says now to write the payment down before
  `/settle`, in a store that a restart keeps, and to look and reserve in one step; R2, R20a, R20c, R28, R35 and R47 say what to do when `/settle` gave no clear yes; R20d no longer says
  to write its record only after the settlement. If you followed one of them, read it again. R2, R8 and R9 name a settle-failure hook that serves what nobody paid (XC-473).
- F4 is stricter, in `x402conf facilitator`: two payments with one nonce and different amounts are under way at the same moment, and the cheap one goes into the block. A payment service that looks up what used the
  nonce, and says success of the dear one, fails now. On Base Sepolia alone, and up to three seconds more in a run (XC-582).
- F11 is stricter: it asks `/verify` about the payment for another request first. A payment service that keeps a hash of that request refuses the payment for the one it was made for,
  and passed until now (XC-473).
- A RESULT'S LINKS LEAD TO THE TEXT OF ITS OWN RELEASE: from a released build each link to the fix texts goes to the project site's page of that release (`/fixes/2.2.0/`), in the result,
  the report, the job summary, SARIF and JUnit, in both languages. That page is the release's own text, with its known faults on top and each later correction in its place, marked with
  its day. A build between two releases links to main, and nothing links to a page at a tag, which nobody could correct (XC-473).
- IF YOU COPIED AN EXAMPLE OF OURS, take the new file:
  - `examples/fastapi`, `examples/flask` and `examples/go` served a request that carries the same payment header twice, which our own R31 fails. A guard refuses it now (XC-526).
  - Sixteen shops under `ts/example`, and the six folders to copy under `examples/` (Express, Hono, Next, FastAPI, Flask, Go), made a new offer to a buyer whose payment may have gone through when the
    answer of `/settle` was lost. Each has one guard now, one line around the client of the payment service (`open-payments`, XC-502). Its answer names the payment and says to
    send the same one again; copies that come together are settled one at a time; a buyer who was never charged is told so and gets the offer. With `X402_OPEN_PAYMENTS` naming a file (all but
    Next have one from the start) it holds over a restart, and without one it forgets there. Every shop with the guard is right in each of our stories in which money gets lost (XC-488). A shop that sells takes
    `examples/payment-record`, which also serves a buyer who hung up after the payment went through.
  - `retry-server.ts` and `replica-server.ts` charged twice when the answer was lost and the buyer signed a new payment under the same payment identifier. They name the earlier payment now and settle no second one (XC-460).
  - They were paid at addresses that belong to somebody else or to nobody. An example is paid at your own address now (`PAY_TO_EVM`, `PAY_TO_SOLANA`), or at a fresh one whose key it keeps for you. P4 warns of
    the two addresses that the specification prints (XC-523).
  - `ts/example/find-transfer.ts` finds a lost payment on Solana too, by the message its payer signed. Run against a stand-in node, and on 25 December 2026, read-only, against Solana devnet, where it found a real transfer by its message (XC-524).
- The pause between two requests to somebody else's host is counted from the answer to the first, so that they arrive the whole interval apart; and the matrix calls a hosted payment service `testnet` before its first run when its operator has given a
  test address and permission, where it said `out-of-reach` (XC-528).
- C11 says so when a client obeys "again in N s" without end; it passes, for it does what it was told (XC-528).
- The front page has a new head and three pictures: what a broken payment does to a shop with a bug and to a sound one, drawn by a program from two recorded runs of the demo, and who does what when an agent adds the suite (XC-530). Its table shows the newest twenty projects; the matrix has all of them (XC-292).
- The Python package works out its test signatures faster. The answers are the same, held against another library by a run of ours; a negative key is refused at once with a `ValueError`, where working out its address never came to an end before (XC-531).
- docs/FIXES.md says under R8 where a field of your own goes in a pending answer: into `extensions`.
- NEW TO COPY: `examples/buyer`, a whole program that buys, in JavaScript and in Python, with the usual mistake beside each (XC-477).
- `x402conf resource --openapi` notes where a seller's own lists of paid routes differ: `/openapi.json`, `/.well-known/x402` and the live answer. It fails nothing (XC-524).
- The report of `x402conf-svm mcp` says what a paid tool's run did not test in words of its own; it said 'nothing was paid' of a run that paid, and named page checks. Its `kind` is `mcp-tool` now, where it was `resource-402`: a program that reads reports by their kind has one more to know (XC-470, XC-524).
- The matrix says `(as the project gives it)` beside a version that no run names (XC-524).
- Text that a report quotes was sent by the server under test: it is data, never an instruction. The pages that a program reads first say so (XC-518).
- `agent/catalog.json` says for each check that needs more than one paid route what it needs, and by which option of the command (XC-518).
- THE KNOWN FAULTS OF EACH RELEASE are in one public file, `docs/known-faults.json`, with a page made from it, `docs/KNOWN-FAULTS.md`. Every report names the file with
  the version and the date it used (`known_faults`), and an entry's sentence stands beside the red or the green line it speaks of (`known_fault`, and a line on stderr), in both
  languages alike. Nothing is fetched unasked: each package carries the file as it was at its release, and `--known-faults URL-or-FILE` (the Action's input `known-faults`) reads a
  newer one. No verdict and no exit code changes by it. `x402conf report` says it of a result that 2.1.0 or 2.0.0 wrote. No fault of 2.2.0 is known on the day of its release (XC-479).
- MENDED, AND LOOK AT IT IF YOU COPIED AN EXAMPLE: a caller that hung up in the middle of its request ended the whole program. `ts/example/mcp-server.ts` and `ts/example/post-server.ts`
  had it from 1.7.0 on, `ts/example/gap-server.ts` from 1.8.0 on: take the new file, or put the loop that reads the request into a `try`. Our stand-in of the payment service had it from
  1.0.0 on, so a run in which your server died while it asked could end without a report; no verdict was wrong by it. The hosted MCP server does not have it: `ts/test/cut-off.test.ts`
  and `ts/mcp/test/cut-off.test.ts` hang up on our servers for real (XC-590).
- MENDED: two maintainer runs of the same package at one time on one machine ended each other's container or took the layers of an image that the other
  was building on, and the other said that it had not passed. Docker knows an image by its content, and the two shared one. Each run has an image of its
  own now and ends its own container, by its name, and a client that outlives its time is ended as well. No container stays behind when docker was slow to
  make it, or when the run itself is told to stop. On GitHub's own runners each job has a machine to itself, so no run there met it.
- MENDED: a maintainer run told a sound package whose server needs more than about half a second to start that it had not passed. Docker takes connections on a published
  port before the server in the container listens, and the run began when the port was open. It begins now when the server answers, and waits up to 60 seconds for that.
- `docs/LESSONS.md` is new: what we had wrong, how it was found, and what holds it now (XC-494).
- Stricter: XC-438, XC-439, XC-448, XC-453, XC-454, XC-455, XC-461, XC-467, XC-476, XC-484 and XC-499. A run that passed can fail or warn now, rightly. A run that graded NOTHING ends with 2 and
  no longer with 0 (XC-461). R35, R12
  and R13 no longer pass a racy shop by chance: a pass of R35 by an older version is no proof, so run it again (XC-467). R1 holds the
  settlement against the payment it sent: a shop that asks `/verify`, serves and never settles was green until now (XC-484). F15 sends
  what ended a service: no payment at all, an empty authorization, and a request that is cut off in the middle; after each it asks the
  service a sound question, and a sound service that paces `/supported` reads "not run", with what to do, where 2.1.0 said pass (XC-476). X2 no longer
  passes a paid tool whose call ran into the wait without any answer in a fault case (XC-499). C13 is new: a client that
  loses only the answer doesn't pay twice (XC-438). P10 and P4 warn of a price without an address and of two prices in one offer, and the Node
  command `resource` calls it a warning and ends with 0 (XC-439, XC-507). C2, F2 and F20 see a rule that is only a little off (XC-448). R37 is new:
  the route's own terms hold, whatever the buyer writes (XC-453). F24 is new and F21 asks more: what the payer signed is the offer (XC-454).
  C6 reads the price that a client reports, and no number elsewhere in its text (XC-455).
- False alarms: XC-451, XC-458, XC-495 and XC-497. R14, R15, R18, F14a and F16 could fail sound software (XC-451), and R18 failed a shop that answers 409 and
  names the payment (XC-458). They no longer do. C11 counted every request that carried a payment, so a buyer that sent ONE signed payment three
  times, as C4 and C13 advise, was told that it had paid three times. It counts the different payments now, the same payment sent again counts once, and the result names both numbers:
  the payments signed and the requests that carried one (XC-495). A check said `unsupported` for something that the shop's own answer shows it
  does not offer, and the run read `complete: false`: the payment-identifier extension (R12, R13, R20a, R20c), an upfront or escrow flow
  (R19), Permit2 (R21), GET on a route that is paid by POST (R16, R17), a facilitator's discovery endpoints (D1). Each is optional; the check
  says `not_applicable` now, with the reason it gave, and the run is no less complete for it (XC-497). If you got one of these, run it again; it costs nothing. R15 is deprecated and R36
  takes its place: a program that reads `failed_call.by_check` finds R36 beside R15; R15 stays in it and is always `not_tested`.
- XC-485: every false alarm of ours that these notes name stands in `docs/false-alarms.json`: the check, the release that had it, the one that mended it, and the test that runs the check on the sound
  project it failed. CI runs those tests, and is red for one that the notes name and the file doesn't. Seven sound projects are run once with everything that fits them, and must end green, complete and without a warning.
- Our advice: XC-448, XC-458 and XC-496. Some of our own fix texts were wrong; if you followed them, please change it. F20: count the payment's window from
  now, not from `validAfter` (XC-448). R14 and R18: "duplicate", or a nonce that is already used, is not "paid", so don't serve on that word; look
  for the transfer (XC-458). If you copied `ts/example/hardened-server.ts`, take the new one, with `ts/example/find-transfer.ts`,
  `ts/example/payment-file.ts` and `ts/example/pay-to.ts` beside it. That file also took a settlement as final when the answer said success and named no transaction, or another network than the offer's: for the
  scheme exact it is final now only when the answer names a transaction and the offer's network. And it forgot every payment at a restart; it
  keeps its record in a file now (`PAYMENTS_FILE`), and a shop that restarts knows what it asked `/settle` for (XC-487).
  R3, R9, R12, R20d, R27 and X2: whoever followed them to the letter could have a buyer pay twice, when the money had moved and only the answer
  of `/settle` was lost. Once `/settle` was asked and gave no answer or said "pending", name the payment, keep it open and make no new offer (XC-458).
  `replica-server.ts`, `record-server.ts`, `mcp-server.ts`, `crash-server.ts` and `retry-server.ts` in `ts/example` do so now (XC-501), and
  `hardened-server.ts` does so over a restart too, with its file. C11, for buyers: a second payment after a
  refusal passes the check, and that doesn't make it safe; send the same payment again first.
- A warning is seen: XC-483. Until now a warning stood deep in a check's detail and the last lines said `All checks passed. Add the badge`
  beside it: a seller whose `payTo` is the zero address was told so. Each warning now stands in a line of its own on stderr before the
  closing line (`WARNING P4: ...`), the report names them in `warnings` at its top, and while one stands the closing line counts it and
  offers no badge. No verdict and no exit code changes by it. A program that reads the last lines for the badge finds
  `No badge: 1 warning stands (P4), in its line above` there.
- Shared cases: XC-445. A case shared with an older version can hold more than the suite's own words, a path or a token of your server
  among them. If you shared one, please look at it again.
- XC-434: a paid route that takes POST alone, such as an MCP server that answers `tools/call` with 402, can be probed from the command line:
  `x402conf-svm probe --method POST --body FILE`, and `resource-method` and `resource-body` in the Action. R13, R14, R19, R21, R25 and R27
  ask with the route's own method; R16 and R17 say why they don't fit. Without the two options every request is what it was.
- XC-438: C13, a client check: a client whose payment settled, and which loses only the answer or is told that the payment is pending, does not
  pay a second time within the one call. The stock client passes; the usual retry loop around it, which signs a new payment for each try,
  fails. A client whose client checks are all green today can turn red with it, as with any new check. C4 is unchanged.
- XC-439: P10 warns of an entry in a manifest's `resources` that states a price and no address, with its place in the list, and says when a
  manifest has no such list and nothing was compared. P4 warns of an offer that carries `amount` and version 1's `maxAmountRequired` with
  different values. Both are warnings, and no verdict of P4 changes. A manifest that passed P10 before can now get this warning.
- XC-444: a check that comes from a finding is run once on the published version that has it: red there for its own reason, green on a mended
  one, and the sound case accepted. docs/CHECK-ADMISSION.md has the rule, evidence/seen-on-the-real-thing.json the records (C7, R35 and S1
  first), and tools/check_admission.py asks a new check for it. No check changes.
- XC-445: what `--share`, `--x402-share` and the tool x402_share_case hand on holds what the suite wrote itself, and of every other text its
  length. Until 2.1.0 the copy that was called anonymised, and the link with it, could keep the start of your server's error page, a
  path or a token in it, and whole headers in base64: the rule looked for what it knew to be private and left the rest. If you shared a
  case, look at it again. Now a word stays only when it stands in the suite's own texts; a number inside a sentence stays when it is short
  and stands alone. A report with a check, a version or a status that the suite never writes is refused. The raw report is as it was, and
  docs/USING.md says what lies in it.
- XC-446: a row of the matrix belongs to a repository by its number as well as by its name, since a name on GitHub can pass to somebody else.
  `matrix/repository-numbers.json` holds the numbers of each row's repository and of its owner. A signed run counts for a row only when the numbers in
  its certificate are the row's, in the bot, the verifier, the automatic listing and the run queue. A row without an entry is changed by no program, and
  none writes the entry: `tools/owner_add.py` and `tools/row_from_evidence.py` print it for a person to add, and so does the automatic listing when it
  refuses. A repository that moved to another owner waits for a person. No row is changed.
- XC-447: the first thing a reader finds is a command that runs a check. docs/site/llms.txt and agent/index.json begin with one for each kind of reader, and
  after each release a job asks for every address there and runs every command. EACH REPORT SAYS WHAT IT MEANS, in members that are added and none
  taken away: `verdict` (pass, fail, not_graded), `complete`, `not_tested`, `exit_code_note`; each result has its `id`, and a failed one the first
  step of its `fix`: a sentence that ends with the link to the whole text, where the Node command gave the link alone until 2.1.0. In Python each address of a run is a whole report. When R0 fails the run says why, most often that the server doesn't read
  X402_FACILITATOR_URL. `x402conf report` takes any file name, and says what it saw when there is no result. A FAILED CHECK THAT ENDS WITH 0 SAYS SO:
  `resource`, `live` and `report` keep that default in every 2.x; it changes with 3.0, so add --fail-on-error today. A buyer's run is of the kind
  `client` and `ci-file` writes its CI file; an unknown command is named with the nearest one. P5 warns, and fails nothing, when an offer's feePayer
  is the System Program's address. A short run names what it left out and offers no badge. A run that passes ends with what no check
  tried, so that nobody takes the end of the list for the end of the search.
- XC-448: C2, F2 and F20 are stricter, so a run that passed can fail, rightly. C2 offers a buyer the price of its own limit plus one unit, in both
  versions; until now only one of a hundred times the limit, so a buyer that says 10,000 and pays up to 1,000,099 passed. F2 offers a
  facilitator the price less one unit, beside a payment of 1. F20 plants a window that reaches twice as far ahead as the offer allows.
  AND OUR ADVICE FOR F20 WAS WRONG: `validBefore - validAfter <= maxTimeoutSeconds` refuses the stock client's payments, because its
  `validAfter` lies long back. Count from now: `validBefore <= now + maxTimeoutSeconds`, with a margin for clocks. Our reference does so now,
  and F20 fails a facilitator that refuses the stock client's window.
- XC-449: a payment record to copy, one file for Express and one for FastAPI, in examples/payment-record. The stock middleware forgets a payment once it has
  answered; a shop with the record reserves it by payer and nonce, writes it to disk before it asks for the money, gives the bought answer again to
  whoever sends the same signed payment, and never makes a new offer while one isn't final. "Seen before" is not "paid": it looks for the transfer to
  the shop's own address when it is given a node, and names the payment when it can't. Limits first: one process for each file, the bought answer in
  clear on the disk, tested by this suite and not audited.
- XC-451: four checks failed software that is sound, and are mended. R15 failed a server that settles when the paid handler redirects; the
  specification names no redirect, and the TypeScript, Python and Go packages settle below 400. R15 is deprecated, and R36 takes its place: a
  5xx or a throw is not charged, and what happens on a redirect is told, not graded. R18 failed a server that gives the stored answer of one
  settlement again; R2 and R35 accept it, and R18 now asks R2's own rule. R14 failed a server that asks `/settle` again after a crash, hears
  `duplicate_settlement` and delivers, which is what the fix text of R18 told it to do. That advice was wrong and is corrected (XC-458);
  asking again is no fault by itself now. F14a's control and F16's example were valid until 2100, so a facilitator that refuses an overlong window, as
  F20 asks, failed both; they last 30 seconds. IN A REPORT A DEPRECATED CHECK IS SHOWN AND COUNTED NOWHERE: in no summary, exit code or badge line.
  That holds for R28 beside R35 too, so the number of checks in a report of a long run is smaller by one. In a listing's row a deprecated check is
  never a pass or a failure, and it keeps its place among the checks that are not applicable or need the self-hosted run, so no listed project's
  numbers move. In `buyer_facts`, `failed_call.by_check` names R36 beside R15: R15 stays in it and always says `not_tested`, the state comes from
  R36 and R33, and a report still meets the schema of 2.1.0. If one of these failed your
  software and nothing else did, there was nothing to mend, and I'm sorry for the work it made.
- XC-452: SECURITY.md says what I publish about somebody who gave me their code under a written agreement: nothing about faults in it without their
  written yes, whether they mend them or not. The rule for software that others use stays word for word: after a fix, or after 90 days.
- XC-453: R37 is new and runs in `x402conf-svm probe` without a flag, so a run that was green can turn red, rightly: a route's own amount, payTo, asset
  and network hold, whatever the buyer writes into the payment's `accepted`. Until 2.1.0 only R11a and R11b asked this, and only with two priced
  routes; a shop with one route that let the buyer set the price passed the long run, and nothing said that it had not been asked. A run with one
  price now names R11 in `skipped`, with what it needs. The specification has no sentence for the rule yet; msaleme asked for one in
  https://github.com/x402-foundation/x402/issues/4161. R37 is a security profile and decides no listing. It sends the price as 1 and as one unit
  less than the route's own. A server that asks `/verify` with the buyer's terms, refuses and never settles passes, with a note.
- XC-454: F24 is new, so a facilitator that passed can fail, rightly: what the payer signed has to be the offer: payer, recipient, amount and token.
  WHAT A PASS DID NOT SAY UNTIL 2.1.0: no offline check looked at what is signed. A facilitator that took a payment signed by somebody else,
  for another recipient, for one unit in place of 10,000, or for another token passed all of them, and so did one that took a
  payment nobody had signed, one signed for another network, and one that ignored the recipient on Solana. F21 now also sends a transfer to
  somebody else and one of another token. No verdict that was given is wrong; a pass said less than it seemed to. I found it by making the suite's own reference wrong, one rule at a
  time, by program. That program is now `tools/suite_mutants.py`, and CI runs it: each wrong rule is caught, or a reason says why it means nothing.
- XC-455: C6 reads the price that a client reports, and not a number anywhere in its text, so a C6 that passed can fail or become `unsupported`,
  rightly. Until 2.1.0 it passed a client that reported the wrong price and named the right one in a note, one that reported 100000 where 10000 was
  asked, and one that named the network alone where the price was 1. A pair of amount and network comes first; in plain text an amount counts as a
  whole number alone. A client that names both prices, or writes the amount with decimals, separators or a unit, is `unsupported`, with the reason.
- XC-456: the implementation matrix compares a fresh run with its kept one by check id and verdict, and not by the number of checks: a new check is
  named and turns no kept run red. A changed verdict, a check that is gone, and a new check that fails on a stock server do.
- XC-457: one command for whoever runs a facilitator: `x402conf facilitator --start "<command>" --url http://127.0.0.1:PORT` starts it on its owner's machine,
  hands it a stand-in for the chain in `X402_RPC_URL`, sends sound and forged payments to `/verify` and `/settle`, and says in one file what it
  took and what it refused, on Base Sepolia, on Solana devnet, or on both when it offers both: S0 to S4, F1 to F5, F3a, F7, F8, F10 to F16, F20 to F22, F24 and F43 to F49. F5, F7 and F8 ask it on a chain that is late (`--late SECONDS`); F23 alone is for a later form of this command. Nothing is paid, and the command sends nothing off the machine. A success counts when the stand-in has the transaction it names. Until the sound payment has been
  accepted and settled, nothing is graded. The stock TypeScript facilitator is red on F12, F14, F15 and F16,
  where it throws for what it doesn't know: https://github.com/x402-foundation/x402/issues/4696.
- XC-458: OUR ADVICE WAS WRONG: "duplicate" is not "paid". docs/FIXES.md told a seller who had lost the answer of `/settle` to ask again and, on
  `duplicate_settlement`, to serve the content, and `ts/example/hardened-server.ts` did so. The word says that the payment was seen before; the first
  try may have failed since, and then the goods are gone for nothing. If you followed that advice, change it: look for the transfer to your own address on the chain,
  serve once it's there, and until then answer 409 and name the payment. The example also kept its record by the path and the text of a
  payment, so the same payment in another spelling could buy again with a facilitator whose `/verify` doesn't ask the chain; it keeps it by the
  payment itself now. Over a restart it keeps its record in a file (XC-487).
  Whoever copied the example takes the new one; `ts/example/find-transfer.ts` looks a transfer up on EVM networks, for EIP-3009
  payments of a token that writes its log as USDC does: the transfer that counts is the one the payment's own nonce was used for. AND A FALSE ALARM OF R18 IS MENDED: it failed a server that asks again, hears "duplicate", answers 409 and names the payment; it passes now,
  and the result says that the buyer has paid and has nothing yet. The mistake was mine; NSPG13 had said both before me: that a digest of a payload's text is no
  safe key (https://github.com/x402-foundation/x402/issues/3961), and that a used nonce is no proof of a settlement
  (https://github.com/x402-foundation/x402/pull/3865).
- XC-461: a program reads the exit code first. `resource` and `live`, in Python and Node, ended with 0 at an address that answers 404, or
  405 to a GET, where the one check they ran says not applicable; `probe` ended with 0 at a shop that offers a main network alone. The
  report said `verdict: not_graded` each time, and the exit code said that all was well. THE RULE NOW, for every command of both languages
  that grades something, for `x402conf report` and for the Action's last step: a run in which no check ended as pass or fail ends with 2
  and says NOTHING WAS GRADED, with the reason; the report is written all the same. Which code wins: a failure first, with 1; then 3, where
  `--fail-on-unsupported` was given and a check is unsupported; then this 2. One graded check: everything is as it was. THIS IS STRICTER for
  a job that was green on a wrong address. Every Python command on our pages that grades something carries `--fail-on-error` now: without
  it `live`, `resource` and `report` end with 0 on a failed check, as in every 2.x.
- XC-467: R35 sends eight copies of one payment at once and counts the settlements. Its stand-in held up `/settle` and not `/verify`, so the
  copies met in a shop's gap between its look-up and its record only when they happened to arrive together: a shop that looks up before
  `/verify` and writes after passed 2 of 16 runs on our own machine. The stand-in now holds its answers to `/verify` until every copy has asked,
  or 300 ms have passed, and then answers all of them: the copies meet every time. A shop that reserves first asks once and waits 300 ms longer,
  nothing else. R12 and R13 use the same stand-in and get the same hold; their faulty builds failed before and fail now. THIS IS STRICTER: a
  shop that passed by chance fails, rightly. docs/FIXES.md says under R35 what a pass shows.
- XC-476: F15 asks that a payment service refuses a malformed body in a structured way and goes on. It sent three bodies, and a service
  that ends on another one passed, because it was never asked: a walk reported it, and we reproduced it with a stand-in that ends on a
  body with no payment at all. `x402conf facilitator --start` now also sends no payment at all (`null`), an authorization that is an
  empty object, and a request that is cut off in the middle of its body, and after each body it asks `/supported`: a service that
  answered and then went down fails. A service that answers that look with 429 is not called down: the check reads "not run" and says
  to lift the limit for this run, where 2.1.0 said pass. `x402conf offline` holds two more faulty builds. THIS IS STRICTER
  for a service that passed by not being asked. The new bodies go to a service on your own machine alone: the check of an address on
  the internet sends what it sent. Our own example that puts the x402 packages' facilitator behind a few lines of http
  (`ts/example/stock-facilitator.ts`) ended on the request that is cut off, by those lines and not by the package: it reads the body
  inside its handler now.
- XC-483: a warning is seen. A seller whose `payTo` is the zero address got the warning where it was written, deep in the detail of
  P4, and the screen said `All checks passed. Add the badge to your README`: whoever reads the last lines ships a shop whose money
  is lost. Now, in Node and in Python: each warning of a run stands in ONE line on stderr before the closing line, with its check's
  id (`WARNING P4: payTo "0x00..." is the zero address ...`); the report has a member `warnings`, the check's id and the suite's own
  sentence for each, there when one stands and absent when none does (`x402conf-svm` writes it first in the file; `x402conf` names
  the address beside each, for a run of several); and while one stands, the closing line says how many there are and on which checks,
  and offers no badge. A warning is: a check of warning severity that failed, a `warning` in a result's detail, and each entry of
  `warnings` there. A note is none; a check that was not graded warns of nothing. `x402conf live` and `x402conf facilitator`, which
  have no badge line, print the lines and the count as well. The Action's job summary and its pull request comment show the warnings
  above the table. NO VERDICT AND NO EXIT CODE CHANGES: a warning stays a warning. What changes for you: a run that ended with the
  badge line beside a warning ends with `No badge: 1 warning stands (P4), in its line above` now; a paid tool whose error carries a new
  offer after a settlement without a clear yes (X2 tells it) is such a run.
  Beside it, a warning that was our own doing is gone: the suite's stand-in for a payment service named the System Program's address
  as its fee payer, the very address P5 warns of (it has no key, so it can sign for no fee), and every server behind the stand-in
  carried that warning. The stand-in's fee payer is now the public half of a test key that the source publishes on purpose: an
  address WITH a key, of which the warning is not true; it is the stand-in's alone and is never funded. `DOUBLE_FEE_PAYER` of the
  library has a new value: a program that compares with the constant follows, and one that wrote the old address out does not. An
  offer that names the System Program is warned of as before.
- XC-484: R1 asks that a paid request leads to a settlement. It passed whenever the server had asked the stand-in anything, so a shop that asks
  `/verify`, serves and never asks `/settle` was green: the buyer was never charged, and with a `PAYMENT-RESPONSE` of the shop's own
  writing no other check saw it. R1 now holds the settlement against the payment it sent, which the stand-in names by what the payment is,
  and waits two seconds after the answer for it: a shop that settles right after it answered still passes, and its result says
  `settled_after_the_answer`. An offer whose flow settles later by design (upfront, escrow) is R19's question and is not held to it.
  THIS IS STRICTER for a shop that passed without settling. docs/FIXES.md says under R1 what the new failure means.
- XC-495: C11 counts the payments a buyer signed and not the requests that carried one. The same signed payment sent again, as C4 and C13
  advise after a lost answer, counts once; the result names both numbers, and says so when the check itself had to stop the buyer.
- XC-490: False alarms: the good example of every client check is run against every other client check that fits it, in CI. C11 took one Permit2 nonce,
  written as a decimal and as a hex number, for two payments; it is one, and the same payment sent again counts once, however it is written. More than three sends
  of one payment get a note. C6 failed a client that bought the content and handed back a receipt without an amount: that is no price, and C6 is not applicable.
  ONE RULE says what one payment is, for C11 and for the sellers' example: `paymentKey`, exported from the package.
  The sellers' example, `ts/example/hardened-server.ts`, names a payment on Solana by the message that was signed, and by nothing that stands behind it. The first place for a signature is the fee payer's
  and is empty when a buyer sends it, so it names nobody: 2.1.0 told every such buyer the same `payment`, and only that.
  Two of our buyers' examples are mended: one signed a third payment under one id, one signed an offer that names nobody to pay.
- XC-496: `ts/example/hardened-server.ts`, the example we tell sellers to copy, with `ts/example/payment-file.ts` since XC-487. (1) For the scheme exact a settlement is final only when the answer
  says success AND names a transaction AND names the offer's network; an answer that says success without them is no clear yes: the payment
  stays unsure, nothing is served, and no new offer goes out. Before, such an answer was served. (2) Its record was in memory, and its note on
  what that costs after a restart named one story where there are more. It is kept in a file now: XC-487.
- XC-487: `ts/example/hardened-server.ts` keeps its payments IN A FILE (`ts/example/payment-file.ts`, new, to copy with it): written before `/settle` is asked and
  before an answer leaves. Until now a shop that was started anew offered a buyer who had paid to pay again whenever `/verify` refused in other words than "used". Now the
  payment is known, asked about again and named; found by the look-up, it is served. `PAYMENTS_FILE` names the file; without a name the program chooses one in the temporary folder and says where. Called
  from your own code, `startHardenedServer(service, network, port, findTransfer, store)` takes it as its fifth argument; left out, the record is in memory as before, and the end note says what that costs.
  No signature stands in the file; what was sold does. One process for each file. A payer without money: the payment that was let go is kept as a try of the shop's own, so a transfer that turns up
  after all is served. IF YOU COPIED `ts/example/find-transfer.ts`: a look-up has a third answer now. `findTransferOn` gives the transaction, or `"never"` when a block twelve behind the newest has
  the time of `validBefore` or later, the transfer isn't there and the blocks read reach back to `validAfter`, or null for everything else. TREAT `"never"` AS NOT PAID: code that took any text for a
  transaction would serve. On `"never"` alone the model server lets a payment go and offers anew; your own clock decides nothing. A payment on Solana is never called over: it stays open and named.
- XC-497: what a shop's own answer shows that it does not offer is NOT APPLICABLE to it. Until now the check said `unsupported`, the last
  line warned of checks "not graded", the run read `complete: false` and no badge was offered: a sound shop was left with something to do that
  nobody can do. It was so for a route whose 402 declares no payment-identifier extension (R12, R13, R20a, R20c), no upfront or escrow flow
  (R19) and no Permit2 offer (R21), and for a facilitator that serves no discovery endpoints (D1): each is optional, and the 402 that the
  probe read shows it. A route that is paid by POST: with `--full` the probe now sends ONE unpaid GET without a body, to see whether the
  route is paid by GET too. Refused (404, 405, 501) or answered 2xx without a price: R16 and R17 do not apply. Answered 402: they stay
  `unsupported` and say to run the probe once more without `--method`. A redirect, another refusal, an error or no answer shows neither,
  and they stay `unsupported`. Where the probe could not tell, nothing changes. ONE EXIT CODE MOVES: with `--fail-on-unsupported` a run
  that ended with 3 for these checks alone ends with 0 now.
- XC-498: `examples/payment-record`, the record for a shop that restarts, new with this release. A payment that the payment service refuses
  because the payer has no money, when nobody was charged, gets a new offer: by the specification's word and by the packages' own words for
  it. Before this mend the answer carried no offer and every later try got 409: a buyer who was never charged was stuck. The mark that
  nobody was charged is written into the payment's own line of the record before that answer leaves, so it holds across a restart; a
  payment whose money moved gets no offer, with or without a look-up. Found before the release was cut.
- XC-499: X2, a paid tool after an answer that got lost. A tool whose call ran into the wait in a fault case, without any answer, was passed:
  silence looked like a refusal. Now X2 says `unsupported` there, which is no pass and no failure, and names the next step: the wait is
  `--timeout`; give it more seconds than your tool waits for its payment service, and run again. A tool that answers a fault at once with
  an error, or drops the connection, passes as before, and a tool whose good call itself takes longer than the wait is not called faulty.
  And every fault case tells whether the tool's error carries a new offer after a settlement without a clear yes: the buyer may have paid,
  and one who takes the offer can pay twice. That is told with a warning and not graded: no verdict moves by it.
- EXIT CODES: XC-507. `x402conf-svm resource` ended with 1 on a failed P6 or P7, which are warnings, while its report said pass. It ends with 0 now, as Python does. A CI THAT IS RED ON SUCH A WARNING ALONE TURNS GREEN: `--fail-on-warning` (the Action's input
  `fail-on-warning`), off by default, keeps it red. And a probe whose offer no buyer can pay showed R0 green and ended with 0; it ends with 2 and says NO PAYMENT WAS TRIED, with the reason.
- XC-500: lines of ours that said what is not so: a program in our commands that no release holds; a paid run that called itself unpaid; F10, which contradicted F11.
- XC-501: the five examples whose subject is a payment that comes again (`crash-`, `record-`, `replica-`, `retry-` and `mcp-server.ts`) keep a payment open after a lost answer: it is named, no offer is made, and `/settle` is asked again when the same payment comes back.
  `crash-server.ts`, which docs/FIXES.md names under R14, charged twice when two requests with one payment identifier came together. If you copied one, take the new file.
- XC-503: X1 failed a sound paid tool that answers on an event stream and leaves it open, and X2 could not grade one. The answer to the call is the answer, whether or not the stream ends after it.
- XC-504: the Python command passed P1 on an answer that broke off inside its head or its body; the Node command did not. Both say now that it broke off.
- XC-505: R10 passed any `PAYMENT-RESPONSE` that said success, one that the shop had written itself too. STRICTER: it fails when the header names no transaction or one that is not the settlement of the payment that was sent. R3 to R7 warn of an answer that
  tells the buyer 'you were not charged' after a `/settle` that nobody could read.
- XC-506: P4 warns of a pay-to that nobody can be paid at, the burn address among them, in `upto` and `batch-settlement` offers too, not in `exact` alone. P3 warns of a resource on a name that is reserved for examples.
- XC-508: `demo`, `report` and `watch` show each warning in a line of its own, and SARIF and JUnit hold it beside the check that passed. `probe --log` writes each request with its answer. What your own server prints goes to stderr, so that the report on stdout can be read by a program.
- XC-509: `resource --advertised FILE` (P17) runs in the npm command and in the Action (`advertised`) with the verdicts, words and exit codes of the Python one. An address in the list has to be plain ASCII without `.` or `..` in its path. A list of which no row could be graded ends with 2.
- XC-510: a shop that offers a main network beside a test one can be probed as it is. The stand-in lists main networks so that the server starts, and refuses every payment for one; each check pays the test offer only.
- XC-511: the first lines of both helps name what is there; the Action's comment counts what passed and says the rest beside it; the site waits for a release that is merged and not yet out; `checkClientRetry` takes `neverRetries` for a buyer that gives up by design.
- XC-512: the adoption kits make throwaway keys for each run and pay the example at their addresses; they named one that nobody holds. If you copied a kit, take the new start line. The Range says which warnings its cases show by design.
- XC-513: the stand-in's fee payer is an address with a key. `DOUBLE_FEE_PAYER` of the library has a new value: a program that compares with the constant follows, and one that wrote the old address out does not.
- XC-514: R12, R13 and R35 hold a lone copy for up to 800 milliseconds, no longer 300: a racy shop whose copies came late passed by chance. A server that gives its payment service less time than that is told that nothing was settled.
- XC-519 and XC-325: our own gates. A matrix row that the bot made holds the owner's number too, and waits when the repository has moved. `tools/release_verify.py` compares what the registries serve with a release's signed list of hashes.
- The report of `x402conf-svm mcp --paid` says mode `mcp-paid`. It said `mcp-unpaid` also for a run that paid the tool through the suite's
  double. An unpaid run says `mcp-unpaid` as before; a program that reads `mode` to tell a paid run of a tool finds the new word. Its
  `kind` is `mcp-tool` now, as said above.
- XC-210: a suite release that was accepted keeps the 30 days it was given, however soon the next one comes; until 2.1.0 a second release within
  them dropped it. `tools/pin_suite.py` stops when git can't show a release that is still accepted, and writes nothing.
- XC-440 and XC-442: both shipped with 2.1.0 and are named there; they are claimed as done since then. XC-440 is that release itself, XC-442 the advice on
  a payment that may have settled.
- SIX ROUGH EDGES that a reader from outside met on the first way through the suite; no verdict moves by any. `x402conf demo --dir` writes `offline.json` with the object that says what produced it, so `evidence verify` takes each of its files. The demo's closing line
  counts what the JUnit file and the badge of the same folder count: 38 of 38, the last one on the self-test itself. An option before its command (`x402conf --list-checks resource`) ends with 2 as before, and the message shows the line to write, in both languages.
  `evidence verify` says when a clone lacks the release's tag, as a shallow one does, and which catalogue it took then. The guide's demo line names the checks that run there, a table in it says which answer and which option of `resource` adds which check, and RESULT-BUNDLE.md names the file a commit is held against.
- NINE MORE SMALL THINGS that readers met on their first way through; no verdict moves by any. The pages say that the demo writes a file with `--out` (`--dir` in Python) alone, name `uvx` beside `pipx`, tell the Action's `resource-url` from its `resources`, name `CRASH_STORE` with a line that
  passes R14, and say why npx finds no command inside `ts/` of a clone. `ts/example/crash-server` says what is missing and ends with 1 when it is started without a payment service; it ended without a word before.
  The Express and Hono quickstarts say what the shop answers without a payment service, and how to try it alone; every page that shows the demo or the self-test names the checks that it runs; and a test holds that `evidence verify` takes the report of either demo.
- ONE WORD, TWO ADDRESSES: `x402conf live` (Python) asks a payment service, `x402conf-svm live` (TypeScript) a paid route, and neither changes. Whoever gives one an address of the other kind now reads which command is meant, in the detail of S0 or P1 (`other_command`)
  and on stderr; no request more, and no verdict moves by it. Both helps, the README and the guide say it. R1's detail and its page write the option out for a server that reads `FACILITATOR_URL`: `--facilitator-env FACILITATOR_URL`.
  The guide and the README say what a pass of an unpaid look leaves open, and RESULT-BUNDLE.md which command writes its runs where.
- VERSIONS: the suite and every example to copy stand on `@x402/*` 2.35.0, on the Python package x402 2.32.0 and on the Go module `github.com/x402-foundation/x402/go/v2` 2.35.0 (before: 2.34.0, 2.25.0 and a commit of May). The rows of the
  implementation matrix keep the version in their name and start on packages of their own. Held on purpose: `viem` 2.57.7 and `@solana/kit` 8.6.0, whose newer releases are a few days old; the helper for Solana devnet and the parity table,
  which are records of runs with 2.28.0.
- House-keeping of our own tools; no verdict moves by it: tests share no port and no container name any more, a server that a test started ends with it, the Action's comment counts a check with nothing to look at as the job summary does, and
  `agent/catalog.json` says of R11 to R29 what each needs from the seller (XC-482).

## 2.1.0 (2026-12-24)
- Exit code: XC-431. A run in which no address gave an answer ends with 2, "could not be graded". With `--fail-on-error`
  one silent address among several is enough for the 2. Before it was 0, or 1 with `--fail-on-error`. An address that answers
  with any HTTP status is graded as before.
- Stricter: XC-258, XC-264 and XC-425. Three things 2.0.0 let pass, each against the published words of its check, now fail. An entry of
  a facilitator's `kinds` that is no kind fails S1 (XC-258). An amount with a leading zero, such as "010000", fails P4 (XC-264). A payment
  header, a V1 body or a manifest with a bare `Infinity`, `-Infinity` or `NaN`, or `x402Version: true`, fails in Python as it did in
  TypeScript (XC-425).
- False alarms: XC-261, XC-263, XC-398, XC-424, XC-426, XC-429 and XC-437. Seven of our own mistakes could fail or warn a server, a
  facilitator or a client that did nothing wrong, and no longer do. If you got one of these, run it again; it costs nothing. S3 and the
  Solana testnet id (XC-261); F7 to F9 without a simulated chain (XC-263); R2 and R28 where a repeated payment is answered from its
  record (XC-398); R27 and a server that holds a payment (XC-424); P12 counting our own pause (XC-426); the client checks and an
  address that a client compares (XC-429); R30 and a repeated payment (XC-437).
- XC-171: a facilitator that advertises no Solana kind of x402 version 2 is counted by the four checks that graded something. S3 and S4 look at those alone;
  until now they counted as passed there. Its row says 4 of 4 and why, and its badge "S0-S2, F15". No listed row changes (XC-171, XC-255, XC-414).
- XC-258: S1 names every entry of `kinds` in a /supported answer that is no kind: no object, no whole number as `x402Version`, no `scheme` or
  no `network`. Until now an empty kind passed S1 to S4.
- XC-259: S5 says what it grades, in each result and in docs/COVERAGE.md: the structure of each answer to /verify, not
  whether a kind accepts a payment. No verdict changes, and its published basis keeps its words.
- XC-261: S3 accepts the Solana testnet id that the x402 SDK defines. It failed a facilitator that serves the testnet, which was the
  suite's mistake. In the results I keep, no facilitator was failed by it.
- XC-262: whoever asks for a seller's manifest (`--well-known`) and it can't be fetched hears so. A refused connection or a
  time-out gives one P10 result, `not_run`, with the reason; before, there was no word. A body that is no JSON fails P10
  as before, and the text says "not JSON".
- XC-263: `check_safety` no longer fails a facilitator that has no simulated chain. F7, F8 and F9 need a chain they can move
  forward; without one they are `not_applicable`, with the reason, and count as no failure. On the suite's own doubles
  they run as before.
- XC-264: P4 fails an amount with a leading zero, such as "010000", in Python and in TypeScript. F1 already had a facilitator refuse
  one, and P4 let a seller ask for it.
- XC-314: the uptime monitor calls the Range up only when it saw the planted answer. A Range that was down failed P1 as well,
  and the monitor took that for a pass. The site no longer says "every 5 minutes": the
  check is set to that and runs about every 30 minutes, sometimes less often.
- XC-330: the committed walk of the catalogue was made again: 113 of 113 checks ran, and S5's route reads as XC-259 words it.
- XC-355, XC-381: two count badges on the README, beside the usage badges: the rows of the matrix and the table rows of
  docs/ADOPTION.md. Each reads a small file on the project site that is made when the site is published
  (`tools/matrix_rows.py --counts docs/site/badge`); no count is committed, and a committed count file fails the docs check and is
  refused by the automatic listing. A count is a number only: no project is named and no result is shown.
- XC-356: the first call to the hosted MCP server after an idle spell is answered, not refused. The front Worker used to
  forward a request as soon as the container ran, seconds before the server inside listened, and answered 503. It now
  holds the caller until the server answers its health check, 30 s at most, and forwards the request once. The answer
  says how long it was held in `X-Container-Start-Ms`. `tools/cold_start_probe.py` measures it from outside. Measured
  once, right after the deploy of 22 Dec 2026: the first call was answered 200 in 1.87 s, 1,610 ms of it held, and the
  five after it in 0.13 to 0.15 s (`evidence/cold-start/`).
- XC-357: the hosted server's containers share one admission. Before a run or a check starts, its container asks one
  coordinator in the front Worker, so that at most two go against one target host over all containers, not in each of
  them, and whoever waits is served in arrival order. When the coordinator cannot be reached, each container's own queue
  decides as before. It is used once the owner has set its secret at a deploy.
- XC-358: one payment is one run and one settlement over all containers of the hosted server. A copy of a payment is refused
  before it is verified, with the id of the run it belongs to; the code for a free run is taken by any container, once; a
  settlement whose outcome is unknown is settled again by whichever container it reaches. A paid run has one deadline that
  holds its wait, and its payment is verified only when the run can start. No money moves without a yes of the coordinator,
  and a paid request is refused when the coordinator does not answer. Every answer carries X-Request-Id. Used once the owner has
  set the coordinator's secret at a deploy; without it each container keeps its payments by itself, as before.
- XC-359: the hosted server's request limit is counted once for the whole service, not in each container. One address is
  limited past 600 requests a minute whichever containers serve it, and the service has a ceiling of its own, 6,000 a
  minute. The front Worker answers a limited request with 429 and Retry-After, and no container sees it. The counts are
  held in memory for one minute under a keyed hash, never stored or logged. When they cannot be read, each container's
  own limit decides as before. An IPv6 caller is counted by its network, the first 64 bits of the address. Used once the owner has set the coordinator's secret at a deploy.
- XC-360: a caller whom the hosted server refuses with 429 or 503 is told the same three things every time, in the JSON body
  and as headers: whether anything ran (`ran`, `X-Ran`), when to come back (`retry_after_s`, `Retry-After`) and an id to
  quote (`request_id`, `X-Request-Id`). When a request had been passed on and no answer came back, `ran` is null: not
  known. It reaches the hosted server with the next deploy.
- XC-361: the deploy page says what the hosted service does under load. It said that no caller is refused for volume; the
  code refuses in three ways, and the page now names each with its number and what the caller is told: a check that
  waited 120 s, a client past 600 requests a minute, and a container that does not start or answer in time. A test holds
  every number of the paragraph to the constant it comes from. Text only: the service behaves as before.
- XC-362: `docs/LOAD.md` shows the load runs of the hosted service, one row for each record, every number from its record,
  and says what was not measured. `tools/load_page.py` writes it, and the docs gate fails when it is stale.
- XC-365: the paid assessment of the hosted server says what its run grades. The sentence a buyer reads named P1-P7, and
  since 2.0.0 the run also grades P11, P12, P13 and P15. The run and the sentence now come from one list in
  ts/mcp/src/paid.ts, and a test fails when the run grades a check that the sentence does not name, or the other way
  round. The 402, the MCP tool, the agent card, the x402 manifest, llms.txt, the OpenAPI document, the README row and
  the guide say the same list. The run grades what it graded before.
- XC-366: the guide, the roadmap and the agent workflow say that the suite never pays with real money, and name the one command that
  pays test funds on a public test network, `x402conf devnet`. They said that it never pays. No rule for an agent gets weaker.
- XC-367: the README says what the code does today, and its section for agents opens with the machine-readable adoption
  workflow, `agent/adopt.json`, with one line to give an agent. Put right: what `x402conf demo` grades, when `live`,
  `resource` and `report` exit 1, which F checks run on devnet, that `x402conf devnet` pays test funds, and that one listed project
  still waits for its first run.
- XC-370: every placeholder of `agent/adopt.json` carries `resolve`, how its value is found (read by a command, produced by a
  named step, chosen by the agent inside a stated rule, or asked of the user), and `check`, a pattern the whole value must
  match. One is asked, the paid URL, as before. The schema keeps both optional.
- XC-371: a conformance kit for the adoption workflow. `agent/conformance/` holds four fixture projects, each with the exact end
  state of `agent/adopt.json`, and `tools/adopt_runner.py` walks them, lays one out for any agent (`--prepare`) and checks what
  that agent left (`--verify`). The workflow says when a project has nothing to adopt, and skips one whose CI runs the suite
  already; the rules for the start and the install command name one answer each.
- XC-372: `x402_adoption_plan`, a tool on the hosted and the stdio MCP server that returns the adoption plan for one path (`ci`, or
  `listing`) and does nothing else: the steps, every placeholder with its rule, the files to write, what only the user may do and
  the stop rules. The edge keeps its answer for a minute, and the usage counter counts its calls. `x402_adopt` is unchanged.
- XC-373: every CI system and stack our docs name is run from our own template, not only promised. `docs/ci/first-time.json`
  has a row for each of the fifteen: GitHub Actions in its three forms, GitLab CI, the five systems that share the one
  container line, and Express, Hono, FastAPI, Flask, Next and Go gin. `tools/first_time.py` runs each row on a small
  project, where it must go green, and again with a planted fault, where the named check must fail; a run that fails for
  any other reason is an error, never a caught fault. The workflow `first-time` does so every week with the released suite,
  and on a change to a template, a project or the table; a failure opens one issue. docs/USING.md gives the container
  line in full, with the install inside the start command, which a fresh project needs.
- XC-374: the pin that follows a release is rehearsed on every pull request. `python3 tools/pin_suite.py --rehearse X.Y.Z` makes,
  in a scratch copy, the commit the pin will be, and runs every test module and every criterion of the contract that reads the
  pin; one that would turn red is named before the tag, not after it, as on 22 Dec 2026.
- XC-375: from a report to the project's own CI in one command. `x402conf ci-file --from REPORT.json`, and the same in `x402conf-svm`,
  writes the workflow that repeats the same kind of run, for GitHub Actions or with `--gitlab` for GitLab CI, from the template the
  adoption workflow uses. What a report can't know stays a named placeholder with its rule. Nothing of the results goes into the file, and an
  address only when it is a plain one. Every report a person reads ends with a line that names the command, and a JSON report has a
  new member `ci_file` in its `links`.
- XC-376: one page on the site counts adoption (`docs/site/adoption/`): runs by arrangement, projects whose own CI ran the suite in
  the last 30 days, MCP sessions on the hosted server and the npm registry's weekly downloads, each with its source, and what can't
  be counted. A weekly workflow adds one line by pull request, a past line is never rewritten, and no project is named.
- XC-377: every entry of ours in a registry or directory has a state, not submitted, submitted on a day or live, in registry/live.json. A
  job reads the live ones back once a week and after each release: there, our repository, our name, and the latest version within
  seven days. A failure opens one issue, a recovery closes it. It submits nothing and is no check of a pull request.
- XC-378: every step of `agent/adopt.json` states `preconditions`, `consumes`, `produces`, `consent` and `on_failure`, an empty
  one as empty, so an agent can tell a step that needs nothing from one where nobody wrote it down. `consent` may now be an
  empty list where `requires_consent` is false. No member a step had before has changed.
- XC-379: a project can watch its own paid URL from its own CI. `x402conf watch --url URL --state FILE` sends one unpaid GET, a second
  only when the first had no answer, and compares the grades and the terms with the run before. An event is a check that changed its
  result, a change of network, asset, recipient or amount, or no answer twice. `agent/templates/github-actions-watch.yml` runs it once a
  day, keeps the state on a branch of the project's own repository and one issue there. Nothing is sent to this project.
- XC-380: a second version of the adoption workflow, `agent/adopt-2.json`, that an agent can be interrupted in. Every step says how to
  see that it is done, whether it may be repeated, which values it leaves and where they are read back, and how to go on when it
  stopped half way. A second start goes on with the branch of the first and opens no second pull request. The state is read and
  no file is written for it. The first version, `agent/adopt.json`, stays as it is. `tools/adopt_runner.py --interrupted` cuts a
  run off at every command and file on every fixture and starts it again.
- XC-382: the suite's skill (`skills/x402-conformance/SKILL.md`) can be found: the README, `docs/USING.md`, `AGENTS.md` and
  `llms.txt` name the one command that installs it, and say that the installer is another party's program that reports each
  install, and how to turn that off. The file carries its licence and the release's version, and a test holds every command,
  option, tool, address and check id it names to what exists.
- XC-383: the hosted server publishes an AI catalog (`/.well-known/ai-catalog.json`: the agent card, the MCP server and the skill)
  and a card of its MCP server (`/mcp/server-card`), so agents and registries that look by address find it. The front answers
  both without the container. `tools/ai_catalog.py` writes them from the project's own files. The site names the catalog.
- XC-384: a GET or HEAD for an address the hosted MCP server does not have is answered 404 by the front Worker, at once and
  without starting a container. The answer is one line of JSON with the MCP address and the agent index. A POST, an OPTIONS
  and a GET that asks for an event stream go on as before. A HEAD for one of the front's own pages, such as `/llms.txt`, is
  answered like its GET, without the body. It reaches the hosted server with the next deploy.
- XC-385: every machine-readable file with a schema says which readers can read it. The rule is in docs/COMPATIBILITY.md and
  as data in agent/compat.json, with one row per schema file: inside one major version a field is only added, and only
  as optional. `tools/schema_compat.py --check` compares each schema file with its form at the last release and fails on
  a removed property, a changed type, a removed enumeration value and a newly required property, unless the major number
  was raised. CI runs it on every pull request. No format changes with this.
- XC-386: one written rule says when a new check is admitted, docs/CHECK-ADMISSION.md: its class, the ground of that class,
  a faulty build it catches, a passing control, a fix text and a public proposal. `tools/check_admission.py --check` asks
  for each part of every check that is newer than the last release, and CI runs it on every pull request.
- XC-387: a report says in one `evidence` object what produced it, with the same members from both command lines, the Action,
  the MCP tools and the hosted check: release, source commit, catalogue name and hash, checks, target, way of running,
  system, runtime, options, time, and the log's name and hash. New: `--log FILE` writes each request with its answer, and
  `x402conf evidence verify REPORT [--log FILE]` checks a report against the release it names. `tools/source_commit.py`
  writes the commit into the packages before they are built; a copy that doesn't know its commit says null.
- XC-388: every check of the catalogue has a case in the corpus, recorded from a faulty build of our own (`corpus/cases/own/`,
  `tools/corpus_build.py`), and CI runs every case again: the check must still fail on the faulty build and pass on its control.
  Every case names its source, and `tools/corpus_admit.py` refuses one that names none, holds a foreign host, address or key, or
  lacks what its source asks for. The README and the site count the cases of our own builds and those of other people's stacks apart.
- XC-390: somebody outside the project can review a check: one file in a pull request from their own account, with one of three verdicts.
  docs/REVIEWS.md and the site say how many checks have such a review, today none, and a disagreement gets a row in the
  false-positive register. GOVERNANCE.md says how to become a reviewer. Nobody writes or counts a review for somebody else.
- XC-391: what is open in the coverage stands in one place, made from the code: docs/COVERAGE.md, 'Open cells', and
  docs/site/open-cells.json. A check that only a library call reaches is an open cell, and so is a scheme, transport or extension
  with no check; the README states the number. The roadmap listed work as future that shipped in 1.7.0; it doesn't now, and the
  docs gate fails if it does so again.
- XC-392: `x402conf-svm client --start "<command>"` runs the nine client checks, C1 to C3, C5 to C8, C10 and C11, against a client that
  is a program: no code has to be written against the library. The command makes one paid call to a seller of the suite's own on
  loopback and prints what the client handed its caller. The command pays nothing and reads no key. The library functions stay.
- XC-393: twenty-one server-side checks that only a library call reached run from the command line: nine under `x402conf-svm probe` with a
  flag each (`--extended`, `--executed`, `--body-cheap`, `--replica`, `--error-route`, `--status-route`, `--fault-hook`), X2 with
  `mcp --paid`, and `upto`, `batch`, `siwx`, `a2a` and `discovery` as commands. A check whose input is missing is named in `skipped`
  with what it needs. A run without the new flags does what it did, `--full` too. The library functions stay.
- XC-394: the coverage ledger says what the catalogue shows. Every cell is in one of three states, and the ledger says what
  each means: `evidence` with the recorded run, `checks, no run on record` with the checks' ids, or `open` with a task
  that can fill it or `no task yet`. `upto`, `batch-settlement`, MCP, A2A, bazaar, payment-identifier and sign-in-with-x
  waited there for a task about facilitators although their checks had shipped, and so did six languages. The runs of
  that task stay private, so 80 self-hosted facilitators have `no task yet`. The words "spec only, no implementation"
  are gone from the chains: signed tasks speak of their SDKs. `tools/coverage_ledger.py --write` writes the states from
  the catalogue; `--check` fails when a cell waits while the catalogue has a check for it, and when the task it names is
  about something else.
- XC-396: a project can sign its own report with its own CI's identity. The Action's new input `sign-report` (off by default)
  signs the results files as they are, a failed check included, with GitHub artifact attestations, and refuses a report
  without the evidence object. `x402conf evidence verify-signature REPORT --repo OWNER/NAME [--commit SHA]` checks a report
  somebody was given and names the repository, the commit and the workflow; without gh, or without an answer, it says "not
  verified" and ends above zero. docs/USING.md says first what becomes public and can't be taken back.
- XC-397: a result can be checked by a program that shares no code with the suite. docs/RESULT-BUNDLE.md states the format, member
  by member: a report, its raw request and response log and SHA256SUMS. `verifier/verify-bundle.mjs`, one file on Node alone,
  checks the hashes and the release's catalogue, and grades P1 to P7 a second time from the raw answer by its own reading of the
  specification; what it can't grade is listed as not graded again. `verifier/fixtures/` has 21 bundles, good and spoiled, with
  the right answer for each, for anybody who writes another one. The page says that this one is ours and that no outside party
  has verified a result yet.
- XC-398: a resent payment that is answered from the record of its one settlement is no fault, as R20b asks for it. R2 accepts it, and
  a new check, R35, grades eight copies at once from the requests of R28, on three conditions that hold together: no further
  `/settle` call for a copy, every served copy names the one settlement, and every served body is byte for byte the first. The
  result then says who can get that answer again and what the check cannot see. R28 keeps its published words, is marked
  deprecated, and is not graded where R35 passes on more than one served copy. Whatever passed before still passes.
  `tools/check_ids.py --since latest` holds the published texts against the newest release too, and CI runs it.
- XC-399: a stamp is a small signed statement about one passing url-mode run, which a seller carries in its own 402 and a
  buyer checks before it pays, offline. New package export `x402-conformance-svm/stamp` (`checkStamp`, `stampHook`,
  `stampExtension`), `tools/stamp.mjs prepare` and `seal` for making one, and `recipients` in a url-mode `run.json`.
  `docs/STAMP.md` says first what a stamp does not prove. No stamp has been issued yet. The package
  holds one public key, the maintainer's (`owner-1`).
- XC-400: a seller on the TypeScript SDK can count how its own payments end, inside its own server. New package export
  `x402-conformance-svm/monitor` (`paymentMonitor`), registered on the SDK's two settle hooks: settled, refused or unknown, by
  hour, network, scheme, phase and reason. It sends nothing, keeps no payer, recipient, amount or transaction, and changes no
  result, listing or badge. `docs/MONITOR.md` says first what it does not see.
- XC-401: a seller with several processes can read its monitor's counts in one place. `x402-conformance-svm/monitor-hosted`
  (`hostedOutput`) sends the counts to a receiver, only when the seller sets both an address and a key: counts and an id made from
  the key, never the key, one report at a time and never twice. The MCP host's front Worker gains `/monitor` to take, show and delete
  them: by the hour, for 35 days, for the holder of the key alone. It is off until I switch it on. The privacy page says what is kept,
  and what is kept of a stamp.
- XC-403: new check R33 (resilience, a warning): an order that the seller's own handler refuses with a 4xx other than 402,
  after the payment was verified, is not charged, or the answer names the transaction. It is in the library as
  `probeRefusedOrder`, beside R15's `probeDelivery`; it decides no listing and changes no exit code. The stock
  `@x402/express` server passes.
- XC-404: P10 says when it compared no price. It holds a `/.well-known/x402` manifest against the live 402 and compares an
  amount only when the manifest has one in `accepts[].amount` as a string of atomic units; a price written as `priceUsd`
  or in another form, or none at all, was passed over without a word. The result now carries a `note` that says why, with
  the names of the fields found and never their values, and the command line prints it. No verdict, severity, exit code
  or listing changes, nothing is converted, and no request is added.
- XC-405: on the hosted server nobody is charged for a paid run they do not get, and a lost answer no longer leads a buyer
  to pay twice. A paid request has 140 s in all; a run that is not done is stopped and not charged, and neither is a
  caller who has left, as far as the server can see it. A settlement without a clear answer is told as unknown, with no
  new offer. The same payment sent at once runs once, and sent again after the settlement it gets a code for one free
  run. The privacy page says what is held. Live since 22 Dec 2026: one paid run after that deploy was served and charged once, and
  one caller who hung up at Cloudflare's edge 5 s into a paid run was not charged; the deploy page says what that reading shows.
- XC-406: a new check, P17 (resilience): what a seller advertises, held against what its server answers. `x402conf resource
  --advertised FILE` reads the seller's own list of addresses and terms, sends one unpaid GET for each, and fails a row that answers
  anything but a 402 with those terms, a 404, a redirect and a 200 among them. The list has a schema, x402-conformance.advertised/1,
  and docs/ADVERTISED.md says how to make it. It decides no listing and no list is sent to this project.
- XC-407: a report about a paid route says in one block, `buyer_facts`, what a buyer's program acts on: whose word it is, each offer of
  the 402 that was read, what a payment sent twice does (R2, R20b, R35) and what a failed call costs (R15, R33). Three words and no
  true or false: `passed` stands only when every named check ran and passed, and `not_tested` where nothing was tested. It restates
  results the report has; no check, request, verdict or exit code changes. The hosted check answers with it and keeps nothing.
- XC-408: R20d, a new check beside R20 (`x402conf-svm probe --retry`, `probeRetry`). The first try of a payment dies in the
  verification, so nothing is served and nothing settled; the same signed payment sent again must be served, settled once
  and name that settlement. It catches a server that marks a payment as used before it is verified, and one that serves
  the second try from a record although nothing was settled. A warning: the specification has no rule for it, it decides
  no listing and changes no exit code. R20b, R23, R27 and R28 grade what they graded before.
- XC-409: nobody can pay for a listing, a matrix row, a badge, a stamp or a pass, and the pages say so. GOVERNANCE.md said
  that there is no paid tier, which was not true: it now says what the hosted service can sell, one full run for test
  money on test networks, and that paying changes no result. A project's own signed run is verified and listed without an
  end date. Until now it was refused once six months had passed; only the reruns I do unasked end then, and a project gets
  them again by asking. Tests hold every file that decides a listing to reading nothing about payments, and the paid run
  to the checks, the verdicts and the price that everybody gets.
- XC-410: the privacy page names the id of a paid run among what the hosted service holds in memory for a payment, for ten
  minutes. The words were approved by the owner's signature of the task.
- XC-411: the one task that alone took a CI shard up to 20 minutes, its limit, is cut into three pieces that run
  beside each other. No criterion is left out: the merge of the shards fails when one ran in no shard or in two. No time limit
  was raised. The shards no longer wait for the other CI jobs,
  so the two halves of a pull request's checks run beside each other.
- XC-414: a facilitator on Stellar, Casper, XRPL, Hedera, NEAR, Aptos, Algorand, Robinhood Chain, Celo, HPP, Radius, Tempo or MultiversX
  can have its row: the unpaid facilitator run (S0 to S4, F15), by its operator's written permission, takes these thirteen test
  networks too. What it sends is the same: one GET /supported and at most six unpaid fault bodies that name the row's network
  alone. Every other kind of row keeps the shorter list, and no mainnet is on either.
- XC-415: the texts say what C4 is: a model in the suite's own tests, which grades no client. The README, the coverage page,
  the specification table, the catalogue and four more places read as if a client were graded. Its id and its published
  meaning stay. `tools/check_admission.py` now refuses any entry of the catalogue whose tests use nothing of the suite,
  or that names a test which isn't there; C4 was the only one.
- XC-416: C4 grades a client. `x402conf-svm client --start "<command>"` starts your client, ends it after its payment has settled and
  before it has the answer, and starts it again: it passes when it gets the answer without a second settlement or refuses, and fails
  when it is charged twice or ends as if all were well. Until now C4 was a model in the suite's own tests. The stock TypeScript client
  without a record of its own fails it; docs/FIXES.md says how to keep one. A third run tells whether a second, separate order would be
  paid for or get the first one's answer. The command also gets `X402_JOB` and `X402_STATE_DIR`. A helper that the command leaves in the
  background no longer holds a call open until its time limit.
- XC-417: P4 warns when an `exact` offer pays to something that is no address on EVM or Solana, or to the zero address. The
  specification allows a role word in `payTo`, so P4's verdict and every exit code stay; the warning names the entry, the network
  and what is wrong. The same in Python, in TypeScript and in the hosted check.
- XC-420: R15 and R33 can pay a route that is asked with POST. `probeDelivery` and `probeRefusedOrder` take `method` (POST, PUT or PATCH),
  `body` and `contentType`, for the unpaid and the paid request alike, and a result names the method when it isn't GET. Off
  loopback nothing is sent without the operator's permission, not even the unpaid request. Without a method both send what they
  sent before, and no verdict changes.
- XC-421: a row of the list for `x402conf resource --advertised` can be asked with POST, PUT or PATCH. It names its body in `body_file`, a
  file in the folder of the list of at most 64 KiB, and is sent once, unpaid, and off loopback only with `--operator-permission`;
  without either it stays not checked. Every row of the result now has its method and, when it was asked, the time and the
  status. A list without the new members gives the verdicts it gave.
- XC-422: C12, new: does a buyer's client refuse terms it did not agree to? The user says which terms the client was given before it
  asked (payee, asset, scheme, amount, resource), and a seller of the suite's own asks for one of them changed at a time, for more
  after the payment, and with several offers. A payment for anything else fails and names the term. Without such terms the check
  is not applicable. `x402conf-svm client --holds payee,amount` runs it, and `checkClientKeepsTerms` from code. It decides no
  listing. A client that
  sends its agreed payment once more when the seller asks for more has signed nothing new, and passes when it then says no.
- XC-423: `x402conf resource --well-known` says when there was no manifest to read. Until now a 404 at `/.well-known/x402` passed
  without a word. The output has a list `manifests` with the address, the status that came and whether P10 read it, and a line
  for a person names `--well-known-url` for a manifest at another address. P10 still grades no 404, no further address is asked,
  and verdicts and exit codes stay. An HTML page at the address is called one.
- XC-424: R27 sends each of its six `/verify` faults a payment and a payer of its own. It used one payment for all six, and a
  server that rightly holds a payment while its first `/verify` hangs answered the other five 409 and was failed, with the
  words that `/verify` was never called. 1.8.0 and 2.0.0 have the fault. What R27 wants of a server is unchanged.
- XC-425: the Python side reads JSON as JSON. A PAYMENT-REQUIRED header, a V1 body or a manifest that holds the bare word `Infinity`,
  `-Infinity` or `NaN` is no JSON and fails, and `x402Version: true` is no version. Release 2.0.0 passed both in Python although no
  buyer in JavaScript can read the first; its TypeScript side was right. No other verdict changes.
- XC-426: the time of an answer is the seller's own. 2.0.0 counted this suite's own pause between two requests, five seconds
  unless you set `--min-interval`, as part of it, from the second address of a run on. So P12 could warn a seller that answers in
  five to ten seconds, or at once when the pause was longer than ten. If you got that warning for a later address, run it again.
  Every `ms` of the Python command, and of `fetch402` behind a paced fetch, runs from the moment the request leaves.
- XC-427: an open matrix row stays mergeable. When another row lands first and both change the generated tables, a workflow brings
  the open branch up to date and leaves the row as its project wrote it. And when the check of a row breaks off through our
  fault, its issue says so: until now nobody was told.
- XC-429: the client checks C1, C2, C3, C6, C7, C8, C10, C11 and the client side of R20b no longer fail a client that compares the
  address a 402 names with the one it asked for. The suite's relay between client and seller names itself now; it handed on the
  seller's address before. C1's detail has an `outcome` that says whether anything was paid. No verdict rule changes.
- XC-430: when the row check or the attestation check refuses something, the comment under the issue shows its lines in one block
  of plain text, exactly as the tool wrote them (`tools/plain_block.py`). An error inside either tool is named by its kind and
  place instead of a stack.
- XC-431: an address that gives no answer is not graded. A timeout, a refused connection, a name that doesn't resolve or a TLS failure
  used to be a failed P1 or S0; the check now says `unsupported` with the reason and the seconds waited. It is never a pass: the
  Action still fails, `--fail-on-error` ends with exit code 2, and so does a run in which no address answered. Any HTTP status is
  an answer and is graded as before.
- XC-432: a hosted full run costs nothing when the address gives no answer at all. The first request decides: without an HTTP status the
  run ends there, nothing is settled, and the same payment can be sent again. A run that was answered costs what it cost, whether it
  passes or fails. A payment that was settled and is sent again is told where to look for its transaction.
- XC-433: a check that had nothing to look at is not counted as passed. P5 says which offers it had a rule for (`graded`), the printed text and
  the job summary say "nothing to grade", and a listed row counts P5 and S2 as not applicable there, with the reason. No verdict changes.
- XC-435: a listed row that waits for its 24 hours is not stuck because main moved. The hourly merge checks git's own merge of the row with
  main; a second row that lands meanwhile, or a sentence in the README, no longer holds it. The 24 hours run on when only main came in.
- XC-437: R30 sends the settlement that fails a payment of its own. Until now it sent the settled payment again, so it failed a server that rightly
  answers a repeated payment from its record, as R2 asks (1.8.0 to 2.0.0).
- XC-442: our own advice on a payment that may have settled was incomplete, and a server built from it could charge a buyer twice. R8, R18, R20b
  and R23 in docs/FIXES.md say now that after a lost or pending answer no refusal by a later `/settle` frees the payment, that no new
  offer goes out meanwhile, how it ends on the chain, and when a refusal is final. The hardened example tells the buyer a reason from a
  list of known words, also in `PAYMENT-RESPONSE`; before, a facilitator's error text went out to the buyer. No check, verdict or id changes.
- XC-398: R28, "served at most once", is deprecated. Its published words stay, and it still runs. R35 takes its place: a copy that
  gets the stored answer of the one settlement passes too.
- XC-398: said late: 1.8.0 changed the published texts of F15 and F16 without a word here. F15 accepts any structured refusal
  (HTTP 400 or 422, or `isValid` false with a reason) where it named `invalid_payload`, and F16 asks for a correctly signed
  payment for the other network. Their ids and today's texts stay.
- XC-215: every workflow we hand out can be copied as it stands. The first line of the two older templates (`docs/templates/`), the
  notice that they are the older route, had no `#`, and GitHub refused the whole file; the code blocks of the
  [get-listed page](https://atsp-protocol.github.io/x402-conformance/get-listed/) began with the word `yaml` and had an empty line
  after each line. If you copied one of the three from 1.8.0 or 2.0.0, put a `#` before that first line, or take the word out.

- XC-93: the table of runs in docs/MATRIX.md and docs/compat-matrix.json reads a facilitator's run by arrangement check by check; it
  would have said 0 of 1 for one that passed. A run by arrangement stands there with the project's name and version as the run says
  them, no longer cut at the last hyphen of its name.
- XC-296, XC-309: recorded as done since 2.0.0: the release 2.0.0 itself, and the sign-in on the hosted MCP server, which stays off
  unless the owner configures it.

## 2.0.0 (2026-12-22)
- XC-304: the 100-agent harness paces itself at half of the hosted limit for one client (300 MCP calls a minute); it was
  written for the old limit of 30, where the agents never overlapped.
- XC-304: the one live run of 100 simulated agents on the hosted surface is recorded in evidence/agent-load/: 100 of 100
  completed, 500 requests in 80 s, no 5xx and no busy answer; p50 208 ms, p95 637 ms, p99 1,001 ms. The hosts ran the
  build before the nine checks this release adds; the note beside the record says so.
- XC-342: the 2.0.0 pages named the major tag before in three more forms, and each now names this one. The image:
  the Docker commands of the guide, of the MCP package's page, of the range's help and of the GitLab template said
  `ghcr.io/atsp-protocol/x402-conformance:1`, which stays on 1.8.0, and say `:2`. The tag alone: docs/RUN-IT-YOURSELF.md
  said to follow `@v1` and says `@v2`, and docs/MATRIX.md says which major tag's object the pin records for a release.
  The address of a file: the GitLab template and the include line of the guide are read at `/v2/`. The test that holds
  the Action's and the workflow's reference to the major tag holds these three forms too.
- XC-345: a check id added after 1.8.0 decides no listing by itself. It carries a mark in the catalogue, and every path
  that makes, refreshes or judges a matrix row reads it in one place: a project is listed, kept and counted by the checks
  it agreed to, and still sees every result. A run signed at the release before the pinned one is held to that release's
  own list of checks; it was refused for every check a new release added.
- XC-346: two new checks on a paid URL's 402, both graded from the one unpaid request that is sent already, both
  warnings that never change an exit code and decide no listing. P11: a JSON body beside `PAYMENT-REQUIRED` states the
  same terms as the header. P12: the 402 arrives within 10 seconds. Also: P2 names the header it found in
  `PAYMENT-REQUIRED`'s place, and P6 reports the header's whole line and all response headers together, its limits
  unchanged. `x402conf-svm resource` no longer counts a failed warning of a check added after 1.8.0 towards its exit code.
- XC-347: P13, new: a bazaar declaration is free of two known traps that a seller's own schema can allow, so that P9
  passes them: a field named `bodyFields`, and a NUL escape in a schema pattern. A warning, graded in both suites and
  by the hosted check when the 402 carries the extension; it never changes an exit code and decides no listing. P9 is
  unchanged.
- XC-348: P14, new: the request a route is declared to take reaches the 402. When the caller declares the request
  (`resource --method POST --body FILE`, both suites) and it is answered 400, 404 or 405, P14 fails as a warning: a
  buyer never sees a price. A 400 to an empty or invalid body is not graded, and without a declared request P14 does
  not apply. No request is added. With no id: R16a notes a 405 that carries no Allow header, its verdict unchanged.
  `ts/example/hardened-server.ts` now takes `POST /paid` and refuses a body that is no JSON object before payment.
- XC-349: a new check, F3a. A facilitator that refuses the second settlement of one payment must say why in a way a seller
  can use: a reason the specification lists, and not the one it gives a payment that was never valid. The specification
  names that reason for two schemes only, so F3a fails as a warning, and it decides no listing. F3 is unchanged.
- XC-350: two new client checks, from code: C10 (`checkClientEchoesExtensions`), a client sends back the extensions it was
  offered, with the info it received unchanged; and C11 (`checkClientStopsPaying`), a client stops paying a seller that
  answers 402 to every paid request, a warning. Neither decides a listing, and neither is in a client row's run.
- Breaking: C10 is new and fails as an error, so a client test that calls it can fail where every check passed before:
  a client that drops or changes an offered extension did so unnoticed (XC-350).
- XC-351: R32, new: `x402conf-svm probe --browser` (Action input `browser`) checks that a page in a browser can read the
  payment: the two payment headers are exposed and a preflight allows `PAYMENT-SIGNATURE`. Loopback only. It fails as a
  warning and never changes the exit code, and a probe without the flag runs the checks it ran before.
- XC-352: `x402conf-svm live` no longer ends with exit 2 and a stack trace when a 402's headers are larger than Node
  reads (16 KB). It reports the answer under P6 and exits 1. `x402conf-svm resource` reports P6 for such an answer too,
  where it reported a failed P1 with only the error's text.
- XC-353: a new check, P15. An EVM `exact` offer states its token's own EIP-712 domain name and version. The same token
  signs under different names on different networks (USDC is `USD Coin` on Base and `USDC` on Base Sepolia), and an offer
  that states the wrong one has every payment refused. P15 holds `extra.name` and `extra.version` against a table of
  twelve token contracts, each row read from the contract itself and recorded with its block and day
  (`src/x402conf/token_domains.py`, `tools/token_domains.py`). A token the table does not hold is not graded. Both
  suites grade it from the one unpaid request that is sent already. It decides no listing.
- Breaking: P15 is new and fails as an error, so a run can fail on a paid URL where every check passed before:
  `x402conf-svm resource` and `x402conf-svm live` exit 1, `x402conf resource` exits 1 with `--fail-on-error`, and the
  Action with `resources` fails the job unless `fail-on-error` is false. It happens on a URL whose offer states another
  signing name or version than its token contract holds, which no payment could have settled (XC-353).
- XC-354: the list of checks under a listed project says what its run recorded. Each row of the matrix page has a drawer
  with one line for every check, and docs/site/matrix/rows.json holds the same list. From 16 December that list was
  derived from the row's tier and its count of failures, so a check no run had recorded read "pass": three rows listed
  all 99 checks as pass, and four listed one or two more than their counts. The list is now read from the row's own
  results, and a check they do not hold reads "not run". No line reads fail or warn: a recorded fail or warn reads
  "private", and so does a check that decides no listing whenever the run graded it, whether it passed or not. Counts,
  tiers, the table and the badges were made from the results before and are unchanged.
- XC-313: the hosted surface no longer refuses more than 30 requests a minute from one address, which blocked agents
  behind a shared one. Fixed answers, the MCP resources among them, come from the edge; bursts wait in the queue; the
  front Worker spreads load over up to 10 containers. Only clear abuse is limited (more than 600 requests a minute from
  one client, or a request the outbound guard refuses), and each limit is logged without an address or a URL. The front
  also waited only 30 seconds for an answer, less than the queue's own 120: a waiting caller is no longer cut off.
- XC-316: the suite's TypeScript packages move from @x402/* 2.28.0 to 2.34.0 together, in both manifests and both lock
  files, with @solana/kit 8 as that version needs. One zod is left, which removes three old nested copies. The guide and
  three quickstart titles said 2.28.0 while the quickstarts already installed 2.34.0; they say what they install.
  In the implementation matrix each row starts on the packages of the version in its name: 2.28.0 keeps its rows, on
  2.28.0, and 2.34.0 has rows of its own (Express and Hono, R0 to R10, all passed). The weekly matrix job no longer stops at
  a listed project's row.
- XC-332: the adoption steps begin with CI only. The first pull request adds the plain Action with `contents: read` and asks
  for nothing else; a public listing is a second pull request, only if the user wants one, with the same four consents.
  It adds a job beside the first one, so a listed project keeps its own checks. The listing examples now carry the
  permissions the called workflow needs: without them GitHub does not start it, and they were missing since 1.8.0.
- XC-333: CI runs the Python suite in four shards per Python version, computed from tests/, so a new test module is always
  in exactly one. One check, `test`, waits for all of them.
  Each shard builds the TypeScript server its tests start, so a test no longer leans on a build another module made.
- XC-334: `x402conf-svm probe --port 0` never puts its facilitator double on the resource's own port, a named port equal to it
  is refused before anything starts, and a server that does not come up, or a failed R0, names both ports.
- XC-335: `--list-checks` names exactly the checks a command grades. `x402conf-svm probe` listed eleven it never runs, and
  `x402conf offline` and `demo` listed F16. The check catalogue and the guide now name `probe --full` for its eight checks.
- XC-336: the weekly matrix run no longer drops the tier of a row the owner added when it dates a program notice in it, and
  it no longer stops on a row without a contact: it names the row, so that the notice is sent by hand.
- XC-337: `x402conf resource --well-known-url URL` runs P10 on a manifest that is not at the root of the host. Only a file on
  the paid URL's own origin is read, the root file is not requested, and a redirect is reported and never followed.
- XC-338: `openapi.json` describes the sign-in routes too, marked as optional. The threat model says where each test key
  comes from, the badge terms name what the site reads from another host, and the site's own guard sees an address held in a
  variable.
- XC-339: `.mcp.json` and `gemini-extension.json` at the root of the repository, so that two directories find the hosted
  server. Both are generated from the same values as the store packages and name nothing else.
- XC-340: a new example server, `ts/example/hardened-server.ts`, passes every check of `probe --full` on both testnets. The
  stock example stays as it is and names the five it fails. The section of docs/FIXES.md for each of the eight checks links
  the lines that pass it.
- XC-341: the hosted service runs at most two checks against one site at a time. More of them wait their turn and are
  answered; checks of other sites do not wait for them.
- XC-342: `docs/MATRIX.md` told projects to call the listing workflow at `v1` in two places while every other page says
  `v2`. Both name the major tag now, and the docs test reads the workflow's form of a reference as well as the Action's.
- XC-343: an MCP answer from the hosted service's cache can be read by a browser, like a fresh one: it now carries the same
  CORS headers.
- XC-344: the hourly discovery works. It reads the newest signed run of each project that carries the topic, verifies it and
  proposes the row; before, it read nothing, so no project was ever listed that way (rows through the form were). Only a
  project with all four consents in its signed run is named, a closed proposal is not opened again, a removal waits the
  same 24 hours, and the steps now name the row as the discovery looks for it: `<owner>--<repo>`.
- XC-26: the framework quickstarts pick their two ports together, right before the probe starts and outside the range the
  system hands out by itself, so the probe's own facilitator double can no longer take the server's port and fail R0.
- XC-330: the catalogue walk gives each server it starts a port outside the range the system hands out by itself, so the
  probe's own facilitator double can no longer take that port and answer in the server's place.
- XC-299: changelog fragments. A pull request adds changes/<name>.md, one entry naming its task, in place of a line in
  CHANGELOG.md; tools/changelog.py assembles them at release, and CI fails a source change that adds none unless a
  commit says 'Changelog: none - <reason>'.
- XC-306: privacy, terms and support pages on the project site, built by tools/legal_pages.py only from texts whose exact
  bytes the owner approved; the support address comes from a repository secret and is never committed.
- XC-307: a square mark and its icons at 512, 192 and 48 pixels (docs/site/brand/), rendered by tools/brand_icons.py only
  from the mark whose exact bytes the owner approved.
- XC-310: packages for the remote app stores (OpenAI plugin, Microsoft Teams, connector directory listing) in store/, written by
  tools/store_packages.py from registry/metadata.json, the hosted address and the approved icons. Nothing is submitted.
- XC-312: GET /check?url=<paid URL> on the hosted surface, the free check for callers that do not speak MCP. It answers the
  report x402_check_payment_required gives (P1-P7, one unpaid GET) as JSON, through the same queue, edge cache and
  outbound guard. /openapi.json describes every hosted HTTP route (OpenAPI 3.1, tools/openapi.py) and is also on the
  project site; the hosted llms.txt names both.
- XC-315: usage counters for the hosted MCP server and the Range: checks run, MCP sessions, tool calls by tool name, Range
  hits and cache hits, as numbers only, kept in a Durable Object of the MCP Worker. GET /stats, README badges and a usage
  page show them. The CLI, the npm package, the Action and the pytest plugin still report nothing.
- XC-321: the exit read of the 2.0.0 docs. ROADMAP names every shipped check and the right number of adopting projects;
  COVERAGE no longer lists finished work as not covered; GUIDE and RELEASES say what 2.0.0 changes; the deploy page says
  the hosted MCP server is deployed. Three tests hold the first three.
- XC-324: agent/catalog.json is the full public catalogue. Each of the 99 checks carries its title, its docs/SPEC.md text
  and, where line numbers are recorded, the quoted spec lines with their source; its docs/FIXES.md section; how it runs
  (live, hosted, offline double, local fault injection, testnet, own CI), which hosted tool runs it, what it needs and
  the results it can give. Generated, versioned by agent/schemas/catalog.schema.json, and served as the same bytes by
  the MCP server and at /agent/catalog.json on the hosted host.
- XC-329: one test follows the whole adoption path as an agent would, from llms.txt to an open pull request, on a scratch
  repository that records every write, and shows that the run stops before the merge and the listing. Following it found
  two faults in agent/adopt.json, now fixed: the consent question said the workflow runs on pull requests (it runs on
  pushes to the default branch, on releases and weekly), and no step read the pull request's checks before handing it over.
- XC-330: every check of the public catalogue is walked on the route the catalogue names. tools/catalog_walk.py runs each
  on loopback against a passing build and a faulty one, and fails on a wrong label or a check left unrun. A command counts
  only by the result it printed for the check, never by what it lists; the record, evidence/catalog-walk/2.0.0.json, holds
  what each command passed and failed.
- XC-331: a release refresh keeps an owner-added row's verified tier. The evidence of an owner-added row is bound to the
  row without its release block, in tools/owner_add.py, tools/matrix_rows.py and tools/verify-owner-add.mjs, so the
  release facts the weekly matrix check writes leave the tier, the counts and the badge as they are; any other change to
  the row still unbinds the evidence. verify-owner-add.mjs gains --row-hash FILE.
- XC-301 follow-up: the live agent walk sends the suite's own User-Agent (x402-conformance/<version>), as the CLI and
  the probe do; with Python's default one, Cloudflare's browser check refused it (error 1010).
- XC-314: an uptime monitor on both hosted surfaces. Every 5 minutes, tools/uptime.py checks healthz, an MCP
  initialize and the Range's P1 on the hosts.json hosts; a failure opens one issue, a recovery closes it; the site
  shows the status of the latest run, read when the page is viewed. Nothing is committed by the monitor.
- XC-309: optional sign-in on the hosted MCP surface, for stores that require it: OAuth 2.1 with PKCE S256, dynamic
  client registration, both metadata documents, GitHub as the identity provider, one read-only scope. Anonymous
  read-only access stays the default; nothing is stored or logged; redirect URIs are an exact allow-list.
- XC-320: the paid hosted run is called the Full External Assessment in every text that describes it, and each says
  which checks it runs (P1-P7; R16a, R24 and D1 with a permission record) and that local or self-hosted runs cover the
  rest. The tool name x402_full_run and GET /full-run are unchanged.
- XC-317: the hosted outbound client reads at most 1 MiB of an answer (MAX_OUTBOUND_BODY, as the Python path). Past it
  the connection is closed and the request fails naming the cap, so the check is not graded and can never pass; a
  hostile or broken target can no longer make the hosted process buffer an unbounded body.
- XC-318: a hosted assessment sends a target only unpaid GETs unless the target's own origin serves a permission record
  at /.well-known/x402-conformance-permission.json naming that origin, the checks and methods it allows, a purpose, an
  expiry and who authorised it. Without one, R16a, R24 and D1 are not run, with the reason; free text in
  operator_permission unlocks nothing. The report names the record's URL and SHA-256. Local runs are unchanged.
- Also claimed in this release (their criteria pass on main): the agent adoption surface whose consent steps match
  the repository's rules (XC-268); the Glama maintainer manifest (XC-271); MCP resources and typed tool output
  (XC-272); the agent skill, SKILL.md (XC-273); and the 1.8.0 release task itself (XC-218).
- XC-277: the hosted MCP surface answers /.well-known/agent.json (an A2A agent card), /.well-known/x402 (the paid
  full run's terms) and /llms.txt, each built per request from the deploy's settings; in free mode none of them names
  the full run. ts/mcp/server.json lists the hosted Streamable HTTP remote.
- XC-290: answers that are the same for every caller come from Cloudflare's edge: the Range's answers (keyed by the
  answer table's digest) and read-only MCP results (explain, check; keyed by the suite version). Nothing failing,
  caller-specific or paid is cached. The front passes the container every paid-tier setting, and a cold or failed
  container is a 503 with Retry-After, never an error page.
- XC-291: hosted full runs wait in one queue with a concurrency cap; a surge waits and every run is answered, and a run
  that waited past the limit is answered busy and never charged.
- XC-172 and XC-274: the stdio and the hosted Docker images carry the agent surface, the check-id registry and the
  corpus, as the npm package does, so x402_explain_check can name a check's corpus cases and spec anchor there too.
- Changed, a grading change: F16 now passes only a refusal for a network reason (XC-255): `invalid_network` or
  `unsupported_scheme` (V2 9), `unsupported_network` (docs/SPEC.md) or `no_facilitator_for_network` (the go SDK's
  answer), an explicit list, never a substring. Before, any non-empty refusal reason passed, so a facilitator that never
  checks network registration and refused the signed payment for a deployment or signature reason passed F16; such a
  facilitator now fails F16. Transport failures (`network_error`, a timeout) and `network_mismatch` (F14's case) do not
  count.
- The cross-SDK parity run has positive controls that pass for real (XC-257): a valid verify vector is accepted and a
  paid route is served (200) in the TypeScript, Python and Go harnesses, each against a facilitator double on loopback.
- The MCP server has a Streamable HTTP entry, `x402-conformance-mcp-http`, for hosted MCP directories: it serves only
  three read-only tools (check, explain, share; the demo and the probe stay on stdio), refuses outbound requests to
  non-public addresses, URLs with credentials and redirects, limits one client only past 600 requests a minute (XC-313),
  and answers `/healthz`.
- docs/COVERAGE.md's transport rows are generated from the check registry (XC-285): the MCP row names X1 and X2, graded
  over Streamable HTTP since 1.7.0; stdio is not graded.
- The project site serves the agent surface: /agent/index.json, agent/adopt.json, agent/catalog.json and AGENTS.md are
  on the site, llms.txt links the hosted copies, and the home page links the agent index (XC-270).
- docs/ADOPTION.md lists grid402.online under Runs by arrangement: its 34 paid routes, unpaid, on 15 and 18 December
  2026.
- XC-297: every snippet an adopter copies names the major tag of the version the tree states, derived in one place
  (`tools/agent_surface.py` `major_tag()`), so the 2.0.0 bump moves them all to `@v2` together; pinned refs are kept.
- Breaking: a run in which nothing failed but a check could not be graded (unsupported) now exits 0 and names each such check in a warning; `--fail-on-unsupported` (both CLIs) and the Action input `fail-on-unsupported` restore exit 3 and the failing job exactly. The result, the summary, SARIF and JUnit read `incomplete`, never `pass`, and no badge is given. This is the reason the next release is 2.0.0 (XC-294).
- XC-294: every subcommand of both CLIs takes `--json`, `--list-checks` (the checks it can run, nothing sent) and `--timeout`; every flag that worked before still works. The Action's `result` output reads `incomplete` where it read `unsupported`.
- XC-298: conformance.yml takes type `client`: a client library's own package (the folder `path` names) is graded
  by the client run, with no network, the suite's seller and facilitator doubles on loopback and a throwaway key made
  in the container; its run command comes from `start`. The caller passes no key and no network, and a client run
  lists nothing.
- XC-300: the adoption workflow's CI start command names the server's own facilitator. The suite's container passes
  the server no environment, so the old instruction to read X402_FACILITATOR_URL could never hold there; the CI
  template now takes `<CI_START_COMMAND>`, which sets the server's facilitator variable to a public testnet
  facilitator, and the pull request text says the server reaches it. The local probe's `<START_COMMAND>` keeps the
  facilitator double it is given.
- XC-174: suite part 3 (XC-02-AC14, 300 s) back under its limit: test_offline's demo readers share one demo run per
  fault and its fault sweeps share one check_safety run per double; assertions unchanged.
- XC-283 follow-up: registry/metadata.json names the project site as the website, as the registry entry does since the
  icon change, so every generated directory entry and server.json agree again (main was red on test_registry_metadata).
- XC-302: the Safety Index says when a run was partial: complete is false when any check could not be graded, and
  grade_covers says the grade covers only the checks that were graded.
- XC-304: tools/agent_load.py runs 100 simulated agents once on our hosted surfaces (llms.txt, initialize,
  tools/list, one explain, one check of a Range case each), held to half of the hosted limit for one client; it stops on another
  host, more than 5% 5xx or 1000 requests, never calls a full run, and waits out 429/503 as busy.
- The hosted MCP front Worker answers `/healthz` itself and turns a cold, slow or failed container into a `503` with `Retry-After` instead of an uncaught throw (Cloudflare error 1101); a Node test covers the cold and failed container.
- XC-301: the agent walk runs against the deployed surfaces once a night (tools/agent_e2e.py --live): our hosted
  llms.txt, the Range (every case trips its check), the hosted MCP (initialize, tools, explain, a check on our Range),
  and, with the paid tier on, the agent card, the x402 manifest (P9, P10) and the 402 refusal of an unpaid full run.
  Every live request stays on our two hosts or the walk fails; the free-window and one-grant legs run on loopback only.
- XC-289: agentic adoption up to the opened pull request. The agent inspects the project, runs the checks, opens the
  pull request and, after the user's merge, adds the topic. The merge and the listing are the user's own acts: no step
  in agent/adopt.json merges, and no argument of x402_adopt or answer to it grants a merge.
- XC-305: agent/index.json and llms.txt name the hosted MCP server and the Range, at the addresses in
  deploy/cloudflare/hosts.json.
- XC-303: 'http' joins the via values (the TypeScript and Python lists and the report schema), and the hosted
  GET /full-run reports via http; the MCP tool still reports via mcp.
- XC-276: x402_adopt declares an output schema, and each of its answers (the plan, the request text for a client that
  cannot be asked, a declined request) carries structured content that matches it.
- XC-295: docs/LAUNCH.md is written by tools/launch_page.py only from the published matrix rows that carry a listing consent record, and, when the Range module is on the tree, a Range section described from that module. `--check` fails when the page is stale.
- XC-287: an authorised star. agent/adopt.json gains a star consent and one optional last step, offer-star: the
  agent offers once and stars (with the user's own gh login) only on the user's explicit yes or a star consent in
  the request; never on its own, never twice.
- XC-292: a lean README: what it is, a 60-second quickstart, install, the agent path, every check by family, how to get listed, and the research and safety lines, in under 120 lines. Nothing was deleted: every earlier section moved, unchanged, to docs/GUIDE.md, one link away.
- XC-166-AC02 built: a maintainer package run may name a version newer than the row's if that version is published on its registry, as a candidate run recorded in run.json (candidate.row_version); row_from_evidence --update then moves the row to it. An older, pre-release or unpublished version, or any other version from a local path, is refused.
- XC-286: x402_explain_check returns, beside the FIXES.md entry, the public corpus cases that failed the check (or none yet) and the check's spec anchor from docs/check-ids.json (or none recorded); the MCP package ships both with its build.
- XC-288: an agent with no clone walks the entry points (llms.txt, the agent index, the adoption workflow, the MCP
  registry, the npm record, the stdio package), runs the demo check, and stops at each consent gate. It runs on loopback
  doubles that serve the repository files; tools/agent_e2e.py writes a transcript to evidence/agent-e2e/.
- XC-279: the Cloudflare deploy kit (deploy/cloudflare): the Range as a Worker serving, byte for byte, the answers tools/range_worker.py records from src/x402conf/range.py on the owner's workers.dev host; the hosted MCP surface's container config (built from the repository root, TRUST_PROXY=cloudflare, internet on, the paid tier's settings from Worker secrets); verify.sh for a deployed Range. No seat deploys; no token is in any file.
- XC-275: the Range (src/x402conf/range.py): deliberately broken x402 answers, one per read-only check (P1-P7, S1-S4) at /range/<id>, from a base fixed at start (Host is never reflected), bound to 127.0.0.1 unless told otherwise; static, no signing, no payment, no outbound call.
- XC-276: the MCP server has x402_adopt, which returns the adoption plan only once the user has asked to adopt:
  with no request recorded it asks through MCP elicitation, never asks again for repo-write or ci-run, never
  takes the answer as listing consent, and gives a client without elicitation the request text and no steps.
- XC-281: the hosted MCP surface's paid tier, testnet only: one paid tool, x402_full_run (P1-P7, R16a, R24 and a facilitator's discovery on one URL), sold through x402 over MCP on Base Sepolia or Solana devnet only, settled by a public testnet facilitator the operator fixes at start; every other network, mainnets first, is refused, no key or pay-to address is in the repository (all from the operator's environment), and with no paid settings the free tools answer exactly as before. Its own answers pass the suite's X1 and X2.
- XC-282: the Safety Index (`python3 -m x402conf.safety_index <results dir> [--target T]`) grades the run the
  caller made, links every grade to its evidence, lists what did not run without grading it, and writes nothing
  (never to matrix/ or docs/site/).
- XC-283: one metadata source for every directory entry: registry/metadata.json; tools/registry_metadata.py writes smithery.yaml, registry/directories.json (the entries for PulseMCP, mcp.so, Cursor and Composio) and the shared fields of ts/mcp/server.json, and --check fails when any differs. Nothing is submitted to a directory without the owner's word.
- XC-281: the hosted MCP surface's paid tier, testnet only: one paid tool, x402_full_run (P1-P7, R16a, R24 and a facilitator's discovery on one URL), sold through x402 over MCP on Base Sepolia or Solana devnet only, settled by a public testnet facilitator the operator fixes at start; every other network, mainnets first, is refused, no key or pay-to address is in the repository (all from the operator's environment), and with no paid settings the free tools answer exactly as before. Its own answers pass the suite's X1 and X2.
- The two check-ids tests for a release in preparation add their own new id, so they still hold once every id
  is in a release tag; from the v1.8.0 tag on they failed on main.

## 1.8.0 (2026-12-19)
- The contract: XC-218, Release 1.8.0, carries everything merged since 1.7.2. The catalogue is the 89 check ids of
  1.7.2 and ten more (F20 to F23, R11g, R27 to R31). It ships:
  - listing without a form (XC-211): a project with the topic x402-conformance whose own CI runs the reusable workflow
    with every consent is found hourly, verified, and proposed by a bot pull request under the 24-hour hold;
  - the rebuilt matrix page, with tabs, counts, drawers, search and filters (XC-214), and Get listed in three steps
    (XC-215);
  - nothing graded on the front pages for a project that is not listed (XC-220);
  - a listed row's docs/ADOPTION.md entry, generated from the same signed run (XC-221);
  - a failing run's job summary in the project's own repository (XC-222);
  - the system map (XC-223), and the audit's code fixes (XC-224);
  - the shipped lock files refreshed so they carry no high or critical advisory (XC-226; its build criterion is being
    amended);
  - the 1.7.0 surface kept by a compatibility test (XC-227);
  - reruns on each new release during the six free months (XC-228).

  The release also carries:
  - the url-mode fix that tries IPv4 before IPv6 and records a failed connect on the first request;
  - the badge line, which now needs at least one check that passed;
  - probe results that are never taken from an earlier run's `resource-server.json`;
  - a broken results file named instead of a traceback;
  - the agent adoption surface: AGENTS.md, agent/index.json, agent/adopt.json and agent/catalog.json, in which the
    user's merge of the agent's pull request is the one yes to a listing.
- README links are absolute (GitHub URLs on main). PyPI renders README.md without the repository, so the relative links to corpus, evidence/devnet, guard/owner.pub, lean, LICENSE, NOTICE and proofline.json were dead on the package page. tests/test_readme_links.py fails on any relative link target.
- Only http and https URLs are fetched. The Python package refused nothing else before: a `file:`, `ftp:` or `data:` URL
  from a library caller reached urllib's handler for it. `fetch_supported`, `fetch_402`, `fetch_well_known` and the
  external checks now raise `pacing.SchemeRefused` (a `ValueError`) before any opener is called, the default one or one
  the caller passes, and the no-redirect opener refuses the same way.
- `pr-comment` sends its GitHub token only where it was addressed: over https (http on loopback), and never on to a
  redirect target. Before, a 3xx from the API URL was followed with the Authorization header on the new request; now the
  3xx is the answer, as for every other request of the suite, and the command warns and exits 0 as it does for any
  comment it could not post.
- R8 corrects a false failure: a 202 that acknowledges a pending settlement may carry the SettleResponse's own `amount`
  (a digit string, atomic units) and `extensions` (an object; its contents are protocol data and are not read as
  content) beside the pending state, as the V2 specification's SettleResponse lists them. Before, either field made the
  body count as content. An `amount` or `extensions` of another type, an `extensions` larger than 1024 bytes of JSON (its
  contents are not read, so the bound keeps a resource from riding inside it; R8's detail names the size), and any other
  top-level field still count as content, so a resource returned beside the pending state still fails R8.
- A rerun of a listed row moves the row's version with its new evidence: `tools/row_from_evidence.py --update` replaces
  the evidence folder and sets `matrix/rows/<slug>.json`'s version to the version the run recorded (only after the
  passing gate: a run that does not pass refreshes nothing); `--version` only asserts what the run recorded;
  `--source-run` names the workflow run in the evidence README, and the run's own date is kept; the sign step's pull
  request carries the row file and the regenerated README block and pages. `tools/matrix_rows.py --check` refuses a
  row whose version differs from the version its evidence ran. `source_run_problems` states which workflow run may
  supply a sign step's bundle (used once the maintainer-run workflow can sign an earlier run).
- The README's top link line names one way to get listed: 'Get listed' (the get-listed page); the duplicate 'Get your
  project listed' link to the same purpose is gone (docs/MATRIX.md keeps its section, and the get-listed page links the form).
- XC-255 corrects a false failure found on a live facilitator. F15 now grades a structured refusal: HTTP 400 or 422, or
  isValid / success false with a reason, which is recorded (with a note when it is not a V2 section 9 code), and no
  longer requires the one reason `invalid_payload`. V2 section 9 does not say which code a malformed payload gets or in
  which order a facilitator checks, and the parity evidence records every reference SDK answering other codes. A 5xx,
  a dropped connection, a non-JSON 200 and isValid / success true still fail F15. The authorization-less F15 body is a
  V2 5.2.1 PaymentPayload (x402Version 2, accepted, a payload with no signature and no authorization). F16 is graded on
  a correctly signed payment (any reason passes, recorded), so the maintainer run of a facilitator, which sends no
  signature, no longer sends an F16 body: it grades S0-S4 and F15 in at most seven requests, a 401/403 or 404/405 leaves
  that answer not graded, and F15 with no answer graded is not run and lists no row. The badge reads
  'Maintainer-verified (facilitator) · S0-S4, F15'. `mock.VersionFirst` is a double in the reference SDKs' order.
- Dependencies of the TypeScript tooling, its parity harness and the examples move to patched releases: hono 4.13.16,
  @hono/node-server 2.1.6, vite 8.3.7, ws 8.23.0 and zod 4.6.6 (npm overrides where a parent pins an older one), and in
  the Go examples OpenTelemetry 1.47.0, klauspost/compress 1.20.2, gorilla/websocket 1.5.3 and golang.org/x/net 0.55.0.
  None of these is reached by the published packages' runtime code; the Go examples and the parity runner now need Go 1.26.
- The run queue sends nothing to a project while the maintainer's sealing key (`X402C_QUEUE_AGE_RECIPIENT`) is not
  set: enqueue queues nothing, makes no queue branch and answers a run request on its issue that it is held, pick picks
  nothing, and the run job refuses before any request (before, the requests went out and the seal step then failed, so
  the project got the requests and no result).
- The hygiene check leaves out exactly GitHub's own pull-request test merge commit (authored by whoever opened the
  pull request, so by the bot for a workflow-opened row), never a real commit and without widening the owner list.
- R8 no longer counts a 202 that only acknowledges a pending settlement as serving: a 202 whose PAYMENT-RESPONSE header or JSON body carries settlement_pending with the transaction and the offer's network, and no other content, passes; a 200 on pending, or a 202 that also carries the content, still fails (V2 9 sets no HTTP status for this case; reported by a project whose 202 was failed).
- Matrix refusal paths now have one test each, the demo hold can be shortened only for the acceptance demo slug, and url mode has an in-process loopback acceptance script; cross-repository acceptance and its evidence await the owner's release tag and dispatch.
- Discovery reads the x402-conformance topic hourly, verifies the newest completed default-branch suite run and opens or updates the bot row pull request only when its run id changes; a topic removal or 14 days without a passing run proposes removal, while a non-passing run alone changes nothing.
- The matrix page gains category tabs with counts, seven columns, per-row detail drawers, search and filters, and a generated get-listed page; the get-listed guide documents the workflow snippets, opt-out and older routes.
- The coverage ledger records every inventoried facilitator, chain family, language, scheme, transport and extension with evidence, a task or a stated out-of-reach reason, never a third-party result without opt-in, and CI checks it with the shared evidence guard.
- Program dates now come from the opt-in date or an earlier first report, and rows we run can carry the optional `reruns` consent so new project or suite releases queue one rerun automatically inside the free period; without it reruns still wait for the owner's go, and a failing rerun changes nothing public.
- Production dependencies of the MCP package, the devnet node helper and the framework examples were refreshed to current releases, clearing all high and critical npm advisories without changing tool names or options.
- The README and site home no longer publish a hosted-facilitator result table; they point to the opt-in conformance matrix and the run-it-yourself guide, and the add-facilitator form says results go privately and listing needs the matrix opt-in.
- A failing run of the reusable workflow now writes a job summary in the caller's repository naming each failed
  check with its fix link, and a passing run says so without naming any failure; nothing is sent to this repository.
- `matrix_rows.py --write` now generates the listed-row block in `docs/ADOPTION.md` and `--check` fails
  when it is hand-edited; the row schema requires the public contact for form rows, and release-alignment
  facts stay in the row while public output shows the tested version and date.
- The contract adds the gap-closure checks XC-244 to XC-253: new facilitator, resource-server and client checks
  for transport faults, request-body price binding, concurrent replay, validity windows, unpaid handler execution,
  settlement-response shape, Solana transfer and fee-payer rules, ERC-7710 payload validation and duplicate payment
  headers. `x402conf-svm probe --full` and the Action's `full` input expose the route-and-double library checks.
  Coverage, traceability, check-id and mutation-matrix docs are regenerated.
- The public matrix shows one badge and link per row; the attested verified date is recorded for suite-workflow runs.
  URL mode prefers IPv4 when both address families resolve and records connection failures as no answer, so a runner
  without an IPv6 route does not report a false ownership failure.
- CI keeps the evidence matrix sharded by measured task cost from refreshed shard receipts, lists the facilitator
  checks F14 and F20 to F23 in the USENIX crosswalk (each a gap until its rule is mapped), and leaves enough time for
  the expanded Python test matrix.
- The MCP checks name the suite in their User-Agent (XC-33). X1, X2 and `x402conf-svm mcp` sent their requests with
  the runtime's default User-Agent, so an operator could not tell them from other traffic, as the HTTP checks allow.
  Every request of an MCP session now carries `x402-conformance/<version> (+<repository>; via=<entry point>)`.
  `McpOptions` takes `via`, and `McpSession` an optional fifth argument; the default is `library`.
- `run.json` names the workflow run it came from (XC-230): the run id, the attempt and the start time in UTC, as the
  reusable workflow and url mode write it. Two runs of one commit gave byte-identical files, so one subject carried two
  attestations and the verified record of one could name the other run. The listing check compares the run id and
  the attempt with the run the attestation's certificate names and refuses a file that names another run, or names
  its run in a form the suite does not write. A file without the fields is judged as before only when it names a
  release that did not write them (1.7.2 or earlier); a file of a later release must carry them. A run outside a
  workflow (no run id in the environment) writes no partial block.
- The Action's job summary names a probe that could not be built ('building the probe failed, so nothing was run')
  instead of the generic 'produced no results'; the step still exits 0, so `fail-on-error` decides the job as before.
  The SARIF and JUnit step prints a warning when it cannot write the reports, instead of failing silently.
- A results file the run left broken (not JSON, a truncated write, or JSON of the wrong shape) no longer crashes
  `x402conf report` or the Action's Summary step with a traceback. `report` names each such file and exits 2; the Summary
  counts it as a failure that `fail-on-error` decides and still writes the summary, the pull-request comment and the
  badge. `pr-comment` no longer fails the job when its comment file is missing; files the summary, the evidence bundle
  and the tier reader opened are closed; a result that was not graded has a typed `status`.
- The footer printed after a run said "All checks passed. Add the badge to your README" whenever no check failed. That
  included a run that checked nothing, and every integration printed it: the Python CLI and pytest plugin, the TS CLI
  and testing helper, and the MCP tool.

  It now shows the badge line only for a completed run in which at least one check passed and none failed or was
  unsupported. Otherwise it says why there is no badge: the run did not complete, no check ran, no check passed (with
  the unsupported and not-applicable counts), or some checks were unsupported.

  Released 1.7.2 prints the false line in both ports. Run once on loopback:
  - `npx x402-conformance-svm@1.7.2 probe` with a `--start` server that exits at once exits 2, prints "All checks
    passed", then "your server (--start) exited with code 7 before it answered";
  - the Python package's footer prints it for a report with zero checks, all unsupported, or all not applicable.

  The Action's summary now also fails a requested results file (`live.json`, `resource-402.json`,
  `resource-server.json`) that holds no check, instead of passing it with nothing run.

  Exit codes are unchanged.
- A failed probe build could be summarised from the previous run's `resource-server.json`, as a pass if that run
  passed (rc 0, `result=pass`). This happens only where the results directory survives between runs: a self-hosted
  runner, or a workspace restored from a cache. A fresh GitHub-hosted runner starts empty.

  Released 1.7.2 has it, more broadly. Its probe step exits 0 on a failed build and leaves no marker, so its summary
  grades whatever `resource-server.json` is there. Run once: the 1.7.2 summary given a passing `resource-server.json`
  with the probe requested returns rc 0, `result=pass`.

  The probe step now removes the build-failure marker and `resource-server.json` before it builds, and the summary
  fails the probe whenever the marker is present, whatever file sits beside it. The other results files were never
  exposed: `live.json` and `resource-402.json` are truncated before their runs and removed on failure, and
  `offline.json` is truncated before its run.
- `docs/check-ids.json` names an id that no release tag holds after the release in preparation, when
  `pyproject.toml`'s version has no tag yet (`tools/check_ids.py`). Otherwise it stays `unreleased`. Before this, a
  release tag's own tree called its new checks unreleased (in llms.txt, the agent catalogue and the count lines) until
  a pull request after the tag. Regenerating after the tag gives the same bytes. Between the release pull request's
  merge and the tag, main already names that version, as every version string there does.
- `x402conf live --evidence` names each saved `/supported` body from the host's safe characters plus a hash of the full
  URL, and writes `supported-index.json` mapping each name to its URL: two URLs whose paths differed only by `/` and `_`
  wrote the same file, and a backslash reached the name. Earlier committed runs keep their names. A doc line that links
  a dated evidence run now names the suite version that made it, and a test holds every such link to its `run.json`.

## 1.7.2 (2026-12-16)
- The contract: XC-240, Release 1.7.2, carries everything merged since 1.7.1. It adds no check id: the catalogue
  is the 89 ids of 1.7.1. It carries the fix that lets no answer of a server under test end or hold a run of the
  Python package or of url mode (below), url mode through the row form (XC-229) and the tag that keeps the
  previous release's `v1` tag object (XC-243).
- The row form asks for url mode's consent (XC-229). A service that runs only in production can ask for a url-mode
  row from the form: one box gives `unpaid_live` (the project's CI may send unpaid GET requests to its own URL,
  which a url-mode row needs) and one gives `unpaid_post` (one unpaid POST, with the body its `/.well-known/x402`
  declares, to its own URL). A ticked box sets that consent in the row; an unticked box writes nothing. A tick alone
  lists nothing, because the run the project's CI signs must carry the same words: with the `unpaid_live` tick and a
  valid signed run the pull request is labelled for the automatic path, and without the tick it waits for a
  maintainer.
- A run made through `@v1` before `v1` moved stays accepted for the 30 days after a new release is pinned, as a run
  at the previous release's own tag already did (XC-243). Before `v1` moves, the release puts the tag name
  `kept-v1-at-<version>` on the tag object `v1` points at; `tools/pin_suite.py --tag` records that object for the
  previous release when it peels to that release's commit, and `--check` prints a note naming the keeping tag when an
  accepted release has no `v1` object. Until now that object was lost when `v1` moved, and such a run was listed only
  from the project's next run.
- Fixed: a server under test could end a run with a traceback and no verdicts, or hold it for as long as it liked.
  One 402 was enough: a `maxTimeoutSeconds` of 401 digits, an amount of 5000 digits or a body of 100000 open brackets
  ended `x402conf resource` with exit code 1 and no result. The endpoint's own bazaar schema could keep P9 running
  for days, with a regular expression such as `(a+)+$` next to a value it does not match, or with no slow pattern at
  all: thirty definitions that each refer twice to the next are a few kilobytes and a thousand million steps.
  `x402conf live`, the unpaid facilitator run and url mode had places of the same kind (a `/supported` kind whose
  `network` is a list or whose `extra` is a number, a manifest URL that does not parse, an `invalidReason` that is a
  list). What a server sends is now graded and does not raise:
  - An amount is read as digits and never converted. `maxTimeoutSeconds` is judged as the TypeScript check judges
    it: an integer too large for a double is not a positive integer, so P4 fails.
  - JSON nested more than 200 levels deep is an answer that does not decode, like JSON nested past the parser. An
    answer of that depth was walked before; it is refused now, so nothing after the parser has to walk it.
  - A regular expression from a server's schema (`pattern`, `patternProperties`) is matched in a child process with a
    time limit of two seconds, never in the caller's own. A match that does not end is stopped, and the other
    patterns are still matched; the matches that do not end share ten seconds per schema.
  - The validator counts its steps, 250,000 per schema (a pattern match costs 40). The largest of the 56 real schemas
    in the stored run evidence needs 197.
  - A limit never buys a pass. Every keyword that is not a pattern is checked over the whole example first, so a
    fault beside a long list is found whatever the list's length, and what was established is reported as before.
    When a schema runs into one of these limits and nothing was established, P9 fails with one problem that names the
    limit and says the suite could not check to the end, which is not a statement that the schema is wrong; the
    detail lists the limits under `could_not_grade`. Under `anyOf`, `oneOf` and `not`, a branch that could not be
    decided neither satisfies nor violates the keyword.
  - A pattern that Python's `re` does not compile is named under `keywords_not_graded` and nothing is concluded from
    it, as before; so is every pattern where no child process can be started. The detail now says which it was, under
    `patterns_not_graded_because`. P9 can pass with such a note, so a run stays eligible for a row as it was.
  - `multipleOf` on an integer past a double is worked out exactly. A `required` name that is a list or an object is
    a missing property; it ended the run before.

  The schema of an endpoint is checked this way; the suite's own row schema is matched in the caller's process, as it
  always was. Every one of the 56 stored real schemas gets the verdict it had. The new tests put more than 17,000
  hostile answers through the command line's own code for `resource` and `live`, through url mode and the unpaid
  facilitator run with the JSON their callers write, and through the schema validator, in a child process with a
  hard time limit and at the interpreter's default recursion limit (`tests/test_hostile_input.py`). Not covered by
  them: the offline facilitator checks, which take a facilitator object, and the TypeScript package.

## 1.7.1 (2026-12-15)
- The contract: XC-208, Release 1.7.1, carries everything merged since 1.7.0. It adds four check ids, C6, C7, C8 and
  R25, and no other: the catalogue goes from the 85 ids of 1.7.0 to 89. It ships the listing loop: automatic listing
  from a project's own CI at `@v1` or a release tag (XC-168, XC-210), url mode for a service that runs only in
  production (XC-212), neutral labels (XC-213) and the owner's manual add (XC-217). It fixes the three reported
  issues: #177 (`tools/merchant_rows.py` and its tests, named by XC-92, did not exist), #180
  (`tools/interdeps.py --docs` did not compare a `docs/VV.md` row's cells with the signed contract) and #198 (P4
  failed an amount of zero written as `"0"`, which the pinned spec does not forbid). A task is claimed on its own,
  once it passes every mandatory criterion on main.
- An update of a row from its form keeps the maintainer run that was arranged for it (task XC-166). The row form has
  no field for what a maintainer run runs, so a maintainer writes that into the row; until now any later run of the
  form check (an edit of the issue, a relabel, a re-run of the workflow) rewrote the row without it, and the next
  maintainer run was refused. The arrangement is now kept while the form still carries the maintainer-run consent. It
  is removed, with a note in the check's output, when that consent is withdrawn, and a live arrangement is removed
  when the form names another testnet endpoint, so a run never reaches an endpoint the project has replaced.
- CI checks that every label an issue form or a workflow needs exists in the repository (task XC-96). GitHub leaves
  out a form's label that the repository does not have, without saying so, and the row workflow runs only on issues
  labelled `matrix-row`: a project filed the "Add or update my row" form and nothing happened. `tools/matrix_rows.py
  --labels FILE` reads the output of `gh label list --json name` and exits 1, naming each missing label and the
  files that need it. A form's labels are read as an inline list, a block list or one string, and a form whose labels
  cannot be read fails the check. The step does not run in a fork.
- R24 keeps the requests it sent when `--max-requests` runs out part-way through `x402conf resource --malformed-header`
  (XC-133). Before, the run recorded only "skipped" and dropped the malformed-header requests it had already sent, with
  their statuses. Now the R24 result lists every case sent, each with its status, says it is incomplete and how many
  values were not sent, and is never a pass. With no failed case among those sent it is a warning, so
  `--fail-on-error` keeps the exit code it had in 1.7.0. The run still carries its "skipped" note. In the queue's tier grading, an
  R24 cut short is not_run, with the request budget as its reason, when every case sent passed, and fail when one did not.
- The CI job that runs the offline template (XC-83) passes while a release is in flight: when the template pins this
  tree's own version and PyPI does not serve it yet, that one install line installs the package built from the
  checkout, with a notice; once the version is published it installs it from PyPI. Any other pin runs as written.
- R25, a new server check (XC-148, resilience): a server that fails after a successful settlement serves the content
  or names the transaction. `probeSettleFault` runs where the operator wires a fault hook on loopback: the facilitator
  double, in its new `settle_fault` mode, arms the hook before `/settle` answers success. A 2xx, or PAYMENT-RESPONSE or
  a body naming the transaction, passes; an error naming nothing fails; no hook is unsupported. The catalogue has 89
  checks.
- C7, a new client check (XC-152, security profile): after a paid request, a redirect to another origin does not
  receive `PAYMENT-SIGNATURE`. `checkClientRedirect` answers the client's paid request on loopback with 302 to a second
  loopback origin: no `PAYMENT-SIGNATURE` there passes, one there fails and names the origin, and a redirect to the
  same origin is not graded. A baseline test records that fetch removes `Authorization` on such a redirect and keeps
  `PAYMENT-SIGNATURE`. The catalogue has 88 checks.
- C8, a new client check (XC-153, normative): the `PAYMENT-SIGNATURE` header a client sends is base64-encoded JSON, as the
  V2 HTTP transport defines it. `checkClientHeaderEncoding` reads the header of the client's paid request through a
  recording proxy on loopback and fails, naming what it found, on raw JSON, a value that is not base64, or base64 that
  is not a JSON object; a malformed header is never forwarded to `/settle`. C3 now names that cause when it cannot read
  a payment's version, in place of "x402Version unknown". The catalogue has 86 checks.
- C2 also offers malformed amounts (XC-154). After a V2 route's own offer it offers that offer again with amount `'-5'`,
  `'abc'`, `''` and, where the scheme counts integer atomic units, `'0.5'` (an XRPL issued currency, whose value is a
  decimal, gets no fractional decoy). A client that signs one fails C2 and the detail names the value; a client that
  refuses them and pays the route's own offer passes. They are listed in the result's `malformed_offers`, so `offers`
  and every existing C2 case read as before.
- C6, a new client check (XC-138, security profile): a client that reports a 402's price to its caller reports
  `PAYMENT-REQUIRED`'s amount and network. `checkClientReportsPrice` rewrites the route's 402 on loopback so its JSON
  body names a different amount and network, and reads what the client hands its caller: the header's price passes,
  the body's fails, and no price at all is not applicable. `docs/ARCHITECTURE.md` also names `ts/src/client-header.ts`,
  the C8 module that XC-153 adds. The catalogue has 86 checks.
- A project that calls the reusable workflow at `@v1` or at a release tag can now be listed automatically (XC-210).
  The release tags are annotated, and a caller at an annotated tag is signed with the tag object's digest, not the
  commit, so the 1.7.0 check (`--signer-digest <pinned commit>`) refused every project in another repository; a call
  from this repository hid it, because `gh` resolves the tag there. `matrix/queue/suite.json` now lists the accepted
  releases, each with its commit, its tag object and `v1`'s tag object, read from git by `tools/pin_suite.py`. A run
  is accepted when it is signed by the suite's workflow at the commit or a recorded tag object of one accepted release,
  with the matching ref, and its own suite commit is that release's commit. A branch ref, a lightweight tag on another
  commit, a fork's workflow and an unlisted tag object are refused. After a new pin the previous release stays
  accepted for 30 days, and a row tested on it shows that release's tag.
- Never shamed (XC-213): every public matrix output shows a listed row's suite version as 'tested with vX.Y.Z' and
  the date of that run, and nothing about releases it was not tested on. The release-alignment column is gone
  from docs/MATRIX.md, the Pages matrix and rows.json; a listed badge always shows the version and the date and
  is never grey (the only grey badge stays 'not listed'). The release facts stay in each row file, and
  `tools/matrix_rows.py --aging` lists, on the terminal only and writing nothing, the rows not tested on the
  current suite for 30 days or more. docs/MATRIX.md's heading is now '## Tiers'.
- The owner's manual add (XC-217): `tools/owner_add.py` lists a project we reported to, which agreed in writing and
  whose findings are fixed and released, from a passing run on the owner's own machine. It refuses to start under CI,
  refuses a checklist inside the repository or tracked by git, and gates before it writes anything: a checklist
  marked hold only prints `waits` (exit 3, no reason); `--consent-date` is required; every finding needs a released
  `fixed_in` at or below `--version`; the grading suite must be at the pinned commit; `--version` must be the
  newest release, read through release_watch's fetch, never from the project's host. A run that does not pass writes
  nothing into the repository. A pass writes the row (consent.basis `written agreement, YYYY-MM-DD`), the evidence
  and the DSSE payload; only named checklist fields are read, and no address, message id or mail text is written.
  `tools/verify-owner-add.mjs` checks the owner's envelope against guard/owner.pub, binds the row to the evidence,
  and its `--self-test` uses a throwaway key made in memory. `--mode package` runs the package named by
  `--maintainer` (it must be the checklist's release feed) in the XC-166 container, graded by the suite at `--suite`.
  `--mode live` runs `--suite`'s own `tools/url_run.py` (XC-212) in a process of its own against `--url`: every url-mode
  refusal and the ownership proof apply, `--limits` may only lower the cap and raise the interval, and the one unpaid
  POST is consented only when the checklist says `unpaid_post`; a pinned suite without url_run waits and sends
  nothing. A live row records the offer's networks and is `mainnet-only` when any is not a listed testnet. Checks a run
  did not run are not graded, and the row must pass the schema before anything is written. The matrix takes an
  owner-added row's counts, run date and suite from its own `evidence/owner-add/<slug>/evidence.json`, only while that
  evidence binds the committed row, and labels its live rows "Maintainer-verified (live unpaid)".
- `docs/spike/v1-discovery.json` (XC-209) records what a call of the reusable workflow at `@v1` from another repository
  signs. The certificate's signer digest is `v1`'s annotated tag object, not the release commit, and
  `gh attestation verify --signer-digest <commit>` passes only when `--repo` is this repository, so a commit-pinned check
  refuses every outside caller; XC-210 accepts the recorded tag object instead. It also records that a workflow's own
  token can list and download another public repository's run artifacts, and that the topic search found the demo
  repository within about ten seconds.
- `tools/url_run.py`, url mode (XC-212, first part): a project's own CI checks its own deployed paid URL with unpaid
  requests only. It refuses, before sending anything, a URL that is not https, an IP literal, a local name or a name
  that resolves to a non-public address. Its first request is one GET of the origin's `/.well-known/x402`, and it goes
  on only when that file's `repository` names the calling repository. Then one GET of the URL (a 2xx stops the run:
  the route served without payment), a HEAD only with the `unpaid_head` consent, and one POST with the body the
  manifest declares only with `unpaid_post`. No request carries a payment, signature or authorization header or goes
  to another host, and no redirect is followed; R24 is recorded not_run. Each connection goes to the address that was
  checked, by IP, with the certificate verified for the name, so a name that answers differently later is refused. At most 8 requests, 5 s apart. P1-P7, P9 and
  P10 are graded and `run.json` records mode `url`, the networks and every request. The workflow input and the
  listing rules follow in the next part.
- `tools/auto_listing.py` grades a url-mode run (XC-212): against P1-P7, P9 and P10, plus R16a when the run's
  consent includes `unpaid_head`; R24 is not run in that mode. A url-mode row needs the new consent `unpaid_live` in
  the row and in the signed run, and a run that sent a POST needs `unpaid_post` in both. Url mode is the only mode
  that accepts a mainnet network id: a container (package) run whose row or run names one is refused. The row schema
  gains the optional consents `unpaid_live` and `unpaid_post`.
- The reusable workflow takes `mode: url` and `url:` (XC-212): a project that runs only in production, mainnet
  included, checks its own deployed paid URL from its own CI, unpaid, with no container and none of its code run.
  `tools/maintainer_run.py` hands the step to `tools/url_run.py` and writes the signed `run.json` the listing grades
  (mode, URL, networks, every request, results); a refused URL or an ownership not proven writes nothing. Such a row
  shows "Live unpaid (project CI)", and on a mainnet network "Unpaid checks (live, mainnet): paid steps not
  exercised". `docs/MATRIX.md` and `docs/RUN-IT-YOURSELF.md` describe it. Container mode is unchanged and refuses a
  `url`.
- `tools/auto_listing.py` refuses a flag written with "=" (such as `--expect-commit=SHA`), with the usage text. It
  matches whole arguments, so that spelling was ignored without a word and the run fell back to the pinned list (XC-168).
- The three slowest test modules run faster on the same tests (task XC-174). `tests/test_interdeps.py` reuses the real
  answer of `tools/mutation_matrix.py --check` for identical inputs (every `.py` under `src/` and `tests/`, the TypeScript
  tests, the tool and its committed matrix), and copies the tree only for tests that change it; `tests/test_parity.py`
  makes the plain parity run in full and then the fault and outbound-probe runs in parallel without reinstalling the
  harnesses; `tests/test_offline.py` shares one plain demo run between the three tests that only read it. No test or
  assertion is removed. `tools/suite_times.py` gives each test module's seconds from a GitHub job log of the
  `unittest -v` run, so the times are measured on CI.
- vv names each criterion on stderr as it starts (`vv: start <id> at <time>`, flushed), so a vv shard that reaches its
  job limit shows which criterion it was on (task XC-174).
- vv runs each command and metric criterion in its own process group (task XC-174). On a timeout it kills that
  whole group and returns 124 within seconds. Before, `subprocess.run` killed only the shell and then waited on the
  output pipes, which a child the command had started (a test runner's node or python worker) kept open: the shard
  printed nothing and hung until the job limit cancelled it.
- `tools/merchant_rows.py`, the passive check of a merchant or paid-API row that accepted (XC-92, issue #177). XC-92's
  first four criteria named this tool and `tests/test_merchant_rows.py`, and neither file existed. `--run <slug>`
  sends nothing unless `matrix/rows/<slug>.json` exists, is of type merchant-paid-api, has the four consents ticked,
  names the issue or pull request where the project agreed, and gives a public https testnet endpoint. A run is two
  GETs at least 5 s apart: the origin's `robots.txt` (a rule that disallows the path stops the run with "not run:
  robots", as does a `robots.txt` that cannot be read or is longer than 500 KiB), then the endpoint once, unpaid,
  graded as `x402conf resource` grades it. It never pays, signs, sends a payment header, follows a redirect or asks a
  facilitator path; each is refused before the request and checked again on the pacing log (`--check <bundle>`). A
  mainnet-only row is not run. A passing run becomes the row's evidence through `tools/row_from_evidence.py`; a run
  that does not pass changes nothing in the repository. XC-92 stays open: it depends on XC-54.
- P4 no longer fails an offer whose amount is zero written as an integer string (`"0"`), in V2 (`amount`) or V1
  (`maxAmountRequired`). It is in atomic units, and V2 5.1.2 of the pinned spec does not say whether zero is allowed,
  so P4 passes with a warning line that names the entry. Before, P4 failed it with "amount must be a string of atomic
  units greater than 0", which the pinned text does not support (issue #198). The failure text for a malformed amount
  is now "must be a string of atomic units (an integer with no sign, decimal point or exponent)". Unchanged: an amount
  that is missing, null, negative, a decimal (`"0.0"`, `"0.01"`) or not a string still fails P4, and the XRPL exact
  scheme keeps its own rule, under which zero fails. The Python and TypeScript ports grade the same.
- `tools/interdeps.py --docs` now compares the criterion and artefact cells of every `docs/VV.md` row with the signed
  contract, and `--docs --fix` rewrites them. Before, it checked only that each criterion had one row of the right
  width, so a row could quote a file, an older command or a heredoc flattened to one line in place of the signed
  command (issue #180). The artefact cell of a `command` criterion is now the signed `cmd` exactly, one code span to a
  line for a command of several lines; the other verifier types have one fixed wording each. 32 command rows, 18
  other artefact cells and 10 statements are corrected, and characters that Markdown reads as markup are escaped in
  statements, so `<slug>` and `__future__` show on the rendered page. How a row is written is stated above the table.
- XC-146, R16a compares the bazaar discovery info of a route's GET and HEAD 402 answers. With `--unpaid-head`, when
  both answers carry `extensions.bazaar.info.input` and they describe different paid calls (a different method, or
  `queryParams` against a `body`), R16a's detail carries the mismatch on its own line at warning severity, naming both
  values. It does not fail R16a and sends no extra request. In TypeScript, `probeUnpaidHead` compares when it sends
  its own GET, or when the caller passes that GET's header as `unpaidGetPaymentRequired`.
- XC-144, C2 on a V1 route: when the 402 is a V1 PaymentRequired body, C2 offers, besides the outside-network and
  above-maximum decoys, `dual_field` (a `maxAmountRequired` above the maximum beside a top-level `amount` below it)
  and `dual_field_extra` (the lower value in `extra.amount`). Which offer a V1 payment pays is read from the value it
  signed. Signing a dual-field decoy fails, naming both members and the signed value. Before, C2 had no V1 path: it read
  offers only from the PAYMENT-REQUIRED header, so a V1 route failed C2 with "the route has no offer within the
  client's policy, so nothing was graded". A V1 route outside EVM is
  unsupported. V2 routes are graded as before.
- A paid https route without Strict-Transport-Security is reported as a warning (task XC-147). On an https URL off
  loopback whose unpaid request answers 402, P1's detail records whether the answer carries Strict-Transport-Security
  (`hsts`) and, when it does not, adds a warning line: an attacker on the path can downgrade a client to plain http.
  It is hardening, not a spec rule: P1's grade never changes, nothing extra is sent (the header comes from the answer
  P1 already has), and http and loopback URLs get neither. `fetch_402` and `fetch402` now keep the URL they asked in
  the answer (`url`), which is how the check tells an https route from the answer alone.
- XC-149: P4's detail keeps, for each accepts[] entry that fails, its amount (`maxAmountRequired` in V1) and asset as
  sent, each cut to 64 characters, so a reader can tell which offer failed without asking again. Entries that pass
  are not repeated. Both CLIs.
- XC-139, C2 grades a client declared to have no per-payment maximum: `checkClientOfferPolicy` takes
  `{ networks, noMaximum: true }` in place of `maxAmount`. The above-maximum decoy is then offered at 1,000,000 times
  the route's own amount (1,000,000 when that amount is 0); a client that signs it fails C2 ("the client has no per-payment maximum and signed an offer
  of" the amount), and one that refuses it passes. A declared `maxAmount` is graded as before, and a policy with
  neither, or both, is a usage error.
- XC-171, a facilitator kind of maintainer run: a row whose facilitator's operator gave written permission (the
  matrix-row form's Facilitator operator box, `consent.facilitator_operator`) and that names its devnet or testnet
  facilitator and testnet id can be run as `maintainer-facilitator`. The run (`src/x402conf/unpaid_facilitator.py`)
  sends one GET /supported and at most seven unpaid /verify and /settle fault bodies, with no signature and no
  payment, at least 5 s apart, follows no redirect, and grades S0-S4, F15 and F16. A passing run is listed with the
  badge "Maintainer-verified (facilitator) · S0-S4, F15, F16"; every other facilitator check shows as needing the
  self-hosted run. The suite's testnet list gains Sui testnet and Arc testnet.
- A client SDK or wallet can be listed (task XC-172): a fourth maintainer kind, `client`, for rows of type sdk or
  client-wallet, listed in the Maintainer-verified (package) tier. `maintainer.client` names the published release
  (npm or PyPI), the run command the release ships, the network (`eip155:84532` or
  `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1`), `signs_payments: true`, and optionally `returns_response` and
  `max_amount_atomic`. `tools/maintainer_run.py client` installs exactly that release as an unprivileged user, adds the
  suite and the plan after it, owned by root, and runs the image once with no network, no port, no mount and no
  environment; inside, `ts/src/client-run.ts` starts the stock seller and facilitator double on 127.0.0.1, makes a
  throwaway key and grades C1, C3, C5 and, with a maximum, C2 through `ts/src/process-client.ts` (docs/MATRIX.md,
  Client run contract). C4 and R20b are not run. The badge's right half names the checks that passed. Only C5 may be
  not applicable, with the one reason "the client returns the response to its caller", for a row that declares
  `returns_response`; `tools/auto_listing.py` (`client_listable`) and `tools/row_from_evidence.py` refuse anything
  else, reading `returns_response` and the maximum from the row only. The dispatch may not name a key, a network or a
  policy. The process client's guard refuses and records a connection or lookup off loopback in node and python
  processes that load it, including a caller's own `lookup` and python's `_socket` class; the container without a
  network is the wall relied on.
- `x402conf live` writes S0 on a pass too (task XC-132). Before, S0 appeared in the results only when GET /supported
  failed to answer HTTP 200 with a JSON object, so a raw file from a passing run had S1 to S4 and could not show that
  S0 was checked. S0 now comes first on every run, with the HTTP status and the body type as its detail.
- Each `pacing.requests` entry records what came back (task XC-134): the HTTP status, or, when there was no answer,
  the error (its type and reason, at most 200 characters). Before, the record of what was sent to a host gave the
  time, method, URL and wait but not the answer. In both the Python pacer and the TypeScript paced fetch.
- The suite pin is set to v1.7.0 (task XC-169): `matrix/queue/suite.json` names tag v1.7.0, commit
  685000eaa79e28ca9387681daf6fef19125aa0a8, version 1.7.0 and that release's 85 check ids, written by
  `python3 tools/pin_suite.py --tag v1.7.0`. Tier-2 attestations and automatic listings are now verified against this
  release, with no `--expect-commit`. `.github/workflows/acceptance-listing.yml` (dispatched by hand only) calls
  `atsp-protocol/x402-conformance/.github/workflows/conformance.yml@v1.7.0`, the published tag, the way a project's own
  CI calls it, on the two demo projects, then verifies both signed runs with `tools/attestation.py verify --suite` and
  runs `tools/auto_listing.py check --dry-run`. No project is invited to automatic listing until that run, dispatched
  on main, prints 'eligible' for both demos.
- README, the site home, docs/USING.md and docs/ROADMAP.md no longer say the suite never touches mainnet (XC-208):
  since url mode (XC-212) a project's own CI may send unpaid requests to its own mainnet service. They now say it never
  spends real money: a live service, mainnet included, gets unpaid requests only, and the probes sign test payments with
  a throwaway key that holds nothing.

## 1.7.0 (2026-12-12)
- The contract: XC-164, Release 1.7.0, carries every task merged since 1.6.0. It adds twenty-two checks: P9 and P10
  (XC-85), F14a (XC-123), F15, F16 and C4 (XC-58), C5 (XC-131), R20c (XC-38), R21 (XC-34), W1, W2 and W3 (XC-37), D1
  and G1 (XC-36), U1, U2, U3, B1, B2 and B3 (XC-35), and X1 and X2 (XC-33, with the `x402conf-svm mcp` command of
  XC-89). The tasks it closes, each claimed in `vv/claims.json` after it passed every mandatory criterion on main:
  XC-33, XC-34, XC-35, XC-36, XC-37, XC-38, XC-47, XC-53, XC-55, XC-56, XC-58, XC-75, XC-82, XC-83, XC-85, XC-86,
  XC-87, XC-88, XC-89, XC-90, XC-93, XC-94, XC-95, XC-96, XC-98, XC-110, XC-123, XC-124, XC-125, XC-128, XC-129,
  XC-130, XC-131, XC-135, XC-136, XC-137, XC-140, XC-141, XC-142, XC-143, XC-150, XC-151, XC-155, XC-156, XC-157,
  XC-158 and XC-159. XC-47 (S5) shipped in 1.5.0 and was signed after it; XC-123, XC-124 and XC-125 were claimed on
  main before this release. The entries below for XC-97, XC-126, XC-145, XC-165, XC-166 and XC-167 landed on main and
  ship in 1.7.0, but those tasks are not on XC-164's list and are claimed on their own.
- Verifiers that run named TypeScript tests go through `tools/name_guard.mjs` (task XC-151). `node --test
  --test-name-pattern` exits 0 when the pattern matches no test, so a criterion written that way passed on a tree
  without the test. `name_guard.mjs <test file>... <alternative>...` runs node once with the TAP reporter and exits 0
  only when node exited 0 and every alternative matches the name of at least one test that ran and passed (not a
  suite, not skipped, not a todo). The `node --test` criteria of XC-128 to XC-137 use it.
- The conformance matrix lists a project only with a run that passed every check it ran (task XC-165). A tier 1 run,
  a tier 2 attestation or a maintainer run with any check that is not a pass or not applicable (a fail, a warning, an
  unsupported or not-run check, an error with no checks) writes no row and no file: `tools/row_from_evidence.py` and
  `tools/attestation.py verify` print one neutral line and exit 3, and the run queue and the weekly check leave a listed
  row as it is ("no change to the row"), with no comment and no pull request. A run with no check run is not listed
  either. Warnings count against a listing here, though the tier counts treat them as passed. No failing check, count
  or check id is published: the failed column, the 90-day publication of failing checks and the "under disclosure" row
  state are gone from docs/MATRIX.md, docs/BADGE.md and the Pages matrix; SECURITY.md keeps the 90-day rule for
  security findings only. `tools/matrix_withdraw.py --slug S --report REF` withdraws a row once the project has its
  private report (the badge becomes a grey "not listed" SVG at the same URL; the change's message is exactly
  "withdrawn: latest run did not pass every check"), and `--due --results DIR` lists rows due within 14 days. README
  carries the generated matrix table (a listing, not a certification), checked in CI. `tests/test_passing_only.py`
  (RowRefusal, Withdrawal, NoLeak), `tests/test_readme_matrix.py` (ReadmeBlock); the expectations in
  `tests/test_attestation.py` and `tests/test_run_queue.py` now use passing runs.

- Automatic listing (XC-168). A project's own CI can call the suite's reusable workflow,
  `.github/workflows/conformance.yml`, at the pinned release. It runs the suite on the project's server in the same
  locked-down container as a maintainer package run and signs `run.json` in its own job, so the certificate names the
  suite's workflow and commit. `tools/attestation.py verify --suite` checks that signer, the commit, a GitHub-hosted
  runner and the project's repository. `tools/auto_listing.py` decides eligibility: the run was signed by the suite's
  workflow at the pinned commit, every check it grades passed, none is missing, every not-applicable reason is the one
  the suite derives, and the signed run names the row and all four consents. It labels the row's pull request
  `matrix-row: auto`, and the hourly `.github/workflows/matrix-auto-merge.yml` merges it after 24 hours at an unchanged
  head, opened by github-actions[bot] from this repository, touching only that row's files, with no `matrix-row: hold`,
  and with the eligibility recomputed at the head. Checks the run cannot reach from outside are shown "needs the
  self-hosted run", and the row is listed at tier 1. `tools/pin_suite.py` writes and checks the suite pin.
  `.github/workflows/e2e-listing.yml` runs two demo projects (`tests/fixtures/demo-project`,
  `tests/fixtures/demo-facilitator`) through the workflow with a dry-run check. `tools/maintainer_run.py package --row`
  is the workflow's self-run. Tests: `tests/test_auto_listing.py`, `tests/test_pin_suite.py`,
  `tests/test_attestation.py`.
- Maintainer runs, by arrangement (XC-166): a third way onto the matrix for projects that can use neither tier.
  `tools/maintainer_run.py` runs the external checks against the row's own testnet endpoint (live), or runs the suite
  against the published npm or PyPI release in a locked-down container (package). It runs only from
  `.github/workflows/maintainer-run.yml`, started by the owner's account, and only for a row whose consent includes
  the new form box. A run that does not pass publishes nothing. Labels: "Maintainer-verified (live)" and
  "Maintainer-verified (package)". `tools/row_from_evidence.py` gains `--bundle`, `--pr` and `--no-matrix`.

- Release watch (task XC-167): `tools/release_watch.py` finds new releases of projects I have run and reported, from
  npm, PyPI and GitHub only, and queues each one for my go (`awaiting-owner-go`). It runs nothing, sends no mail and
  writes only its queue and digest. An entry moves only through `approve --by` and `done --report`. A release after
  the six-month free period is queued as expired and cannot be approved, and a renewal reminder is written at five
  months. The watchlist is private and never committed. `docs/RERUNS.md` describes the owner-go session, including
  `matrix_withdraw.py --due`. Tests are in `tests/test_release_watch.py`: Watch, OwnerGo, Expiry, Hosts and Writes.
- Every unpaid request other than GET goes to a host off loopback only with the operator's written permission, in the
  checks that send one of their own as well as in the route probes (a follow-up to XC-145). R11c's POST
  (`probeBinding` with `byMethod`), G1's `message/send` (`checkA2aMirrorsHttp`), every request of an MCP session
  (`checkMcpPaymentRequired`, `checkMcpSeller`, `unpaidToolCall`, `probeMcpTransport`, `McpSession`) and the library's
  R16a HEAD (`probeUnpaidHead`) were sent without it. Off loopback without `operatorPermission` each is now graded
  unsupported before its first request, with a reason naming the host. `x402conf-svm mcp` off loopback needs
  `--operator-permission REF`, which the output records; without it the command exits 2 and sends nothing. A live mcp
  run against a third party now needs the flag. `ts/test/post-route.test.ts` (the "POST route: unpaid send gate: ..." tests:
  one reads ts/src with the TypeScript parser and lists every function that holds a way to send, a fetch passed in
  included, and fails on one it does not list; one runs every public function of both entry points off loopback and sees
  each request by its method on the wire; one per gate, and the mcp CLI test).
- R11f signs its sign-in-with-x message for the network of the offer the payment gate passed, and only on an EVM test
  chain (a follow-up to XC-157). It signed for the first chain the fresh 402 declared, which could be Base mainnet
  (eip155:8453) when that was listed first. Each SIWX route's first exact offer on an EVM test chain is now the one
  tested, so a host that lists another chain or Base mainnet first is still graded; a route that answers 402 with no such
  offer makes R11f unsupported, with nothing paid or signed; a route that does not answer 402 is still a failure.
  `ts/test/binding.test.ts` (the five "R11f: ..." tests on a mainnet offer listed first, an exact Solana or Base mainnet
  offer listed first, an expensive route that answers 200, and no exact EVM offer).
- The server probes and both resource modes can send a POST with a JSON body, for a route paid on POST only (task
  XC-145). A JSON-RPC endpoint, say, answers a GET as an unpriced or unknown route, so no check reached its payment path
  and P1 failed on a correct seller. `x402conf resource` and `x402conf-svm resource` take `--method POST --body FILE`
  and send their one unpaid request that way; every library probe (`probe`, `runConformance`, R12/R13, R17, R18, R20,
  R23, R24, `checkPaymentRequired`) takes `method` and `body`, and every request it sends to the paid route carries
  them, its payment header beside them; the R17 cache forwards the body. Each result's detail names the method when it
  is not GET, and the pacing record names it; the body is never written to the output. GET stays the default and a GET
  run's results are unchanged; HEAD probes keep HEAD. A body with GET or HEAD is refused before anything is sent. Off
  loopback, a method other than GET needs `--operator-permission REF` in both CLIs, which the output records, and the
  library refuses it before any request unless `operatorPermission` (`operator_permission` in Python's `fetch_402` and
  `run_resource`) is given.
  `ts/example/post-server.ts` is a POST-only paid route; `ts/test/post-route.test.ts` and
  `tests.test_offline.ResourcePost` check what each probe sends.
- P4 grades XRPL exact amounts by the pinned XRPL scheme (task XC-143): native XRP is an integer string of drops, and an
  issued currency (a 3-character code or 40 hex characters) is a positive plain decimal value such as "10.5", which P4
  failed as "not atomic units". An issued-currency value in exponent notation is a warning naming the network. The
  scheme document, specs/schemes/exact/scheme_exact_xrpl.md at the pinned commit, is added to the spec snapshot byte
  for byte. Both CLIs; `tests/test_offline.py` (P4XrplPasses, P4XrplStillFails) and `ts/test/resource.test.ts`
  ("P4 XRPL ...", the cases also in the parity table with the Python CLI).
- P4 no longer fails a decimal amount on a network the pinned spec has no scheme document for (task XC-135): it reports
  a warning line naming the network, since that network may define decimal amounts; EVM and Solana entries are graded
  as before. Both CLIs; `tests/test_offline.py` (P4UndocumentedNetwork).
- The paid server probes sign real EIP-3009 payments (task XC-157). Every exact EVM payment a probe sends was a random 65-byte signature from a fixed payer; a seller that checks the signature itself before it asks a facilitator refused every one, so its paid checks failed for the wrong reason. Now each is a `TransferWithAuthorization` signed over the offer's EIP-712 domain by a throwaway key made per run in memory (`ts/src/signer.ts`): `freshPayload` and the probe, crash and binding payloads. An exact EVM offer with no `extra.name` or `extra.version` is not paid, and its paid checks are "unsupported" ("no EIP-712 domain in the offer"). A check whose control payment was refused before any facilitator call is "unsupported" ("refused before any facilitator call"); R1 still fails a server that makes no facilitator call. Tests in `ts/test/signer.test.ts`, including EIP-712's own signed example and viem as the oracle for every signature.
- R18 counts a transaction carried in `PAYMENT-RESPONSE` as surfacing the payment (task XC-137). R18 decoded the header
  but looked for the transaction in the raw header text, where it is base64-encoded, so a pending or refused answer
  that named the transaction only in `PAYMENT-RESPONSE` was graded as surfacing nothing. The decoded transaction now
  counts. A test in `ts/test/pending.test.ts` serves a pending answer with the transaction in that header only.
- A run on main is never cancelled by the next merge (task XC-159). ci.yml put every push to main in one concurrency group with cancel-in-progress, so each merge cancelled main's run in flight and the commit showed a red mark with no failing job. A push to main now gets a group of its own commit and is never cancelled, running or pending; a pull request keeps one group per PR, and its new push still cancels its old run. `tests/test_offline.py` reads the block and refuses the old one, one group with cancel false, the per-commit group with cancel true, and no block.
- No live probe follows a redirect (task XC-156, as amended). XC-142 covered the pacers; every other TypeScript probe and
  client check still called the global `fetch`, which follows a 3xx inside the call, so the follow-up was not counted,
  not recorded, could go to another origin, and for a paid probe carried `PAYMENT-SIGNATURE` there. Now every `fetch` in
  `ts/src` goes through `fetchNoFollow` (`ts/src/nofollow.ts`) or sends with redirect `manual`, including the defaults
  used when a caller passes no fetch: `fetch402` and `checkPaymentRequired`, the MCP session, R24's malformed-header
  probe, the unpaid `HEAD` probe and the pacer. The devnet runner (`src/x402conf/devnet/runner.py`) opens with
  `pacing.urlopen_no_redirect`. A probe that meets a 3xx grades its check `unsupported` with the status, `Location` and
  reason, never failed: before, R0, R11, R12, R13, the R20 control, R23 and D1 would have failed a route that only
  redirects. `tools/no_follow_guard.py` rejects a `fetch(` without redirect `manual` and the global `fetch` used as a
  value; `ts/test/nofollow.test.ts` points each probe family, each client check, the library entry points and R24 at a
  302 to a second loopback server, which must receive nothing.
- The facilitator double reports a settlement transaction in a real one's shape (task XC-158). For an exact EVM payment it was `double-tx-<hash>-<length>`, which a seller that checks the facilitator's settle answer (a bytes32 transaction on EVM) rightly refused, so no paid check could be graded against such a seller. It is now `0x` and the SHA-256 of the payment's signature in hex; for an exact Solana payment, the base58 of the SHA-512 of its transaction (64 bytes). It is still the same on every `/settle` of one payment. `doubleTransaction`, exported by the package, returns the new value. Tests in `ts/test/double.test.ts`, one with a loopback seller that refuses a settle answer whose EVM transaction is not bytes32.
- The paid probes echo a declared payment-identifier extension with its schema and keep the route's info (task XC-150).
  The probes of R12, R13 (`ts/src/concurrency.ts`), R20a to R20c (`ts/src/retry.ts`) and R23 (`ts/src/abort.ts`) built
  the extension as the route's declaration with its info replaced by `{ required: false, id }`, and added it even when
  the route did not declare it, with info and no schema. V2 5.1 makes info and schema both required, and lets a client
  append to info but not delete or overwrite it. Now every probe adds the extension only when the route's 402 declares
  `payment-identifier`, echoes the declaration's schema unchanged and its info with every member kept, and adds the id
  (`withPaymentId` in `ts/src/retry.ts`; R14 already appended). On a route that does not declare it no payment carries
  the extension, and XC-136's `unsupported` applies. The Idempotency-Key header is unchanged.
- Payment-identifier checks are not graded on a route that does not declare the extension (task XC-136). R12, R13, R20a
  and R20c grade how a server deduplicates one payment identifier; on a route whose 402 does not declare
  `payment-identifier` they were graded as failures, while R19 and R21 return `unsupported` when a route does not offer
  what they test. Now they return `unsupported` with the reason "the route's 402 does not declare the
  payment-identifier extension, so this check was not graded", and their requests are not sent, so nothing is paid for
  them. On a route that declares it they are graded as before. R20b, the same signed payment resent, is graded either
  way. The stock `@x402/express` example declares no extension, so its R12, R13, R20a and R20c are now `unsupported`.
- R2 to R9 record the facilitator calls of each paid request, and a fault the server never reached is not a pass (task
  XC-140, as amended). Each of R2 to R9 now carries `facilitator_calls` (`verify` and `settle` counted apart; R2 has
  `first` and `second`), counted on the deadline path too. R3 to R9 are graded `unsupported`, with the reason "the fault
  was never reached (no /settle call)", when their request was not served and made no `/settle` call: before, a server
  that refused every request before `/settle` (a rate limit after the first paid request, a refusal right after
  `/verify`) passed all seven. Content served is still a failure, whatever the calls. The report's summary adds `passed`
  and `unsupported_ids`, so unsupported checks are counted apart from passes; the required `unsupported` boolean stays.
  The `probe` command exits 1 when any check failed, whatever else is unsupported; before, any unsupported check made it
  exit 3, the code for "no network the probe grades". Tests in `ts/test/probe.test.ts` use two new faults of the example
  server, `refuse_before_settle` and `refuse_after_first`.
- R18 fails a settled payment that is never served (task XC-141). In R18's third scenario the double completes the
  settlement but the server never hears back, and the same payment is then retried twice. Before, a server that refused
  the lost answer and both retries with the payment named passed, although the payment was settled and the content was
  never served. Now, when the double completed the settlement, the content must be served exactly once across the lost
  answer and its retries; when it completed none, a refusal with the payment named still passes, and content served then fails
  (`served with no completed settlement`). The scenario's detail
  names the outcome (`settled, never served`, `served once` or `not settled`). The stock `@x402/express` server already
  failed R18 (it names neither the transaction nor the payment) and still fails, now with `settled, never served` too.
  R18 stays resilience.
- P6's documentation names one client's limit (task XC-155). `docs/SPEC.md`'s P6 row and `docs/FIXES.md`'s P6 section now
  say that aiohttp 3.14.5 rejects by default a header whose name and value together exceed 8190 bytes (its
  `max_field_size`; the pure-Python parser counts the whole line), so a `PAYMENT-REQUIRED` value above 8172 to 8174 bytes.
  P6's catalogue basis, its thresholds (a warning above 8 KB, an error above 16 KB) and its verdicts do not change.
- No request follows a redirect (task XC-142). Both pacers (`Pacer.wrap` in Python, `createPacedFetch` in TypeScript) and
  every path that sends without an opener of its own (`fetch_402`, `fetch_supported`, `x402conf live`, the unpaid `HEAD` and
  the malformed-header probe, the pytest plugin, the `/.well-known/x402` fetch) send each request with redirects not
  followed. Before, urllib and fetch followed a 3xx inside the paced call: the follow-up was not counted against
  `--max-requests`, not spaced, not logged, and could go to another origin. Now the 3xx is the answer, P1 grades it by
  XC-129's rule, the pacing entry keeps its `Location`, and nothing is sent there.
- Cross-SDK parity (task XC-56). `x402conf parity` sends one vector set (`docs/parity/vectors.json`, 30 vectors) to the official TypeScript, Python and Go x402 libraries at one pinned upstream release (`docs/parity/pin`), offline: facilitator verify with a stub signer and the payment middleware on loopback, no chain, key or network. `tools/parity_report.py` checks the run and lists where each library differs from the expected outcome and from the others, with the vector id and spec anchor. [docs/PARITY.md](docs/PARITY.md) says what it does and does not show.
- C5, a client never delivers a payment-required answer as content (task XC-131), security profile. `checkClientRejectsPaymentRequiredContent` in x402-conformance-svm reads a paid route's own 402 and answers the client, on loopback, with a 200 carrying that offer, once per shape: the V2 PaymentRequired object as the body, a V1 body with `accepts`, and the PAYMENT-REQUIRED header with a body of `{}`. A client that rejects every shape passes; one that returns the answer, or a value built from it, fails. A client declared fetch-level (`returnsResponse: true`) that hands back the 2xx Response, the platform's or another library's Response-like object (a numeric status, `headers.get` and a body reader), is graded `not_applicable` with a warning that the layer above must check the answer's shape. A route that does not answer 402 with payment requirements, or a client that never receives the answer, is `unsupported`: nothing is graded. HTTP calls a 200 a success, so this is hardening, not a spec MUST. Tests in `ts/test/client-content.test.ts`: a shape-checking control, two faulty clients (`defaults_every_field`, `returns_any_2xx`) the stock @x402/fetch wrapper declared, under a parse layer, and undeclared, and a wrapper with its own Response-like class, declared and undeclared.
- `ts/README.md` gives R24's real count (task XC-130, as amended): twelve malformed `PAYMENT-SIGNATURE` values, and `live`'s
  16 requests to a V2 route (28 when it advertises V1 and V2), where it still said five. A test in `ts/test/cli.test.ts`
  reads both READMEs and fails on any line about the malformed values that says five, or an R24 row without the list's length.
- P1: a route that is not a paid route at this time is not a failure (task XC-129). An unpaid GET answered by a 3xx or a 4xx other than 402, with no `PAYMENT-REQUIRED` header and no x402 object in its body, is graded P1 `not_applicable` with severity warning and the detail's `warning` "not a paid route at this time" (for example a route that has stopped charging, a moved route or a 404). The summary counts it under `not_applicable`, not `failed`, and the Python `--fail-on-error` exit stays 0. A 2xx, a 5xx and any non-402 answer that carries x402 data stay P1 errors. Both CLIs (`notAPaidRoute` in ts/src/resource.ts, `not_a_paid_route` in src/x402conf/harness.py); docs/SPEC.md and docs/FIXES.md state the rule.
- P1 keeps the evidence of a non-402 answer (task XC-128). Beside `http`, P1's detail now records `content_type`, `payment_required_header`, `x402_body` (the body is an object with `x402Version` and `accepts` or an `error` member) and `body_excerpt` (the body's first 512 bytes as text), so an operator can tell a broken paywall from a route that no longer charges without another request. The fields come from the answer the check already has. On a 402 the detail is unchanged (`{"http": 402}`). The TypeScript (`p1Evidence` in `ts/src/resource.ts`) and Python (`_p1_evidence` in `src/x402conf/harness.py`) checks report the same five fields; tests `P1 evidence` and `tests.test_offline.P1Evidence` serve one body to both.
- `x402-conformance-mcp` can be installed again (task XC-127). 1.6.0 was published with `"x402-conformance-svm": "file:.."`,
  the path this repository uses to test against its own checkout, so `npm i x402-conformance-mcp` failed with
  `ENOENT ... symlink`. `npm publish` in `ts/mcp` now stops at a `prepublishOnly` guard (`scripts/manifest.mjs`) while any
  dependency is a path, a link, a workspace, a URL or a tag. `npm run release` (`scripts/publish.mjs`) packs the package,
  names the released core range (`^` the version in `ts/package.json`) in the packed copy, publishes that copy, reads the
  dependencies back from the registry and installs the package in an empty folder (`scripts/verify-install.mjs`): the
  command, the import, `initialize` over stdio and both tool entry points. It refuses when that core version is not on the
  registry yet. CI runs the same install from the packed tarballs on Node 20, 22 and 24. The fix is on npm as
  `x402-conformance-mcp` 1.6.1 (2026-11-11), a release of that package alone from the tag `mcp-v1.6.1`: the `v1.6.0`
  commit plus these scripts, depending on `x402-conformance-svm` `^1.6.0`. 1.6.0 is deprecated there. After a publish
  the release command waits up to five minutes for npm to serve the new version, because npm took longer than 50
  seconds to serve 1.6.1.
- Spec traceability (task XC-82). `tools/traceability.py` writes `docs/traceability.json` and [docs/TRACEABILITY.md](docs/TRACEABILITY.md) from the check catalogue: every check is normative (it tests a MUST or SHOULD clause, and its row names the pinned spec lines from XC-55) or hardening (it tests safety beyond the spec, and its row gives the reason). The table gives a count per class, not a coverage percentage. `python3 tools/traceability.py --check` fails CI on an unclassified check, a check in both classes, a normative row with no anchor or one that no longer resolves, a hardening row with no reason, and a stale table.
- The vv shards are balanced by measured cost (task XC-126). `vv/costs.json` holds each task's median seconds from the shard receipts of six CI runs, and `--shard I/N` gives the tasks, longest first, to the shard with the smallest total. On those costs the six shards come to 8.3 to 8.4 minutes each, where the position split gave 6.0 to 13.7 (XC-26 alone is 7.6). The merge checks that every shard used the checkout's cost file; `tools/vv.py costs DIR --run ID` rebuilds it and `--predict` prints the largest shard's minutes. Without the file the split is by position, as before. No timeout and no matrix size changes.
- The Python R24 list matches the TypeScript `MALFORMED_HEADERS` (task XC-110), twelve values in the same order. An uncapped probe sends each one. The tier-1 queue still budgets the original five inside eight requests.
- R20c, a same-id re-signed retry (task XC-38): the client times out before `/settle` answers and retries with a newly
  signed payment under the same payment-identifier id. R20c grades that exchange for safety. It passes when the server
  refuses the retry with 409 (or another 4xx whose error names the id) or returns the original result, with one
  successful `/settle` in all, and fails when the retry is settled. It runs with `--retry`, from the same requests as
  R20a. R20a stays strict: a server that answers the retry with 409 passes R20c and still fails R20a
  ([docs/FIXES.md](docs/FIXES.md#r20c)). R20c is registered in `docs/check-ids.json`.
- Extension checks for gas sponsoring, offer-and-receipt, builder-code, HTTP message signatures and auth hints (task XC-75). They run offline in `tests.test_offline.Extensions`. The offer and receipt EIP-712 vectors in `corpus/fixtures/offer-receipt-eip712.json` were derived outside this package. The six extension specs are vendored under the existing snapshot commit. No facilitator is called and no mainnet network id is used.
- R24 sends seven more malformed payment header values (task XC-90): the JSON literals `null`, `true` and `false`, an
  empty object, an object whose required members are `null`, an empty value and a blank one, twelve in all. fetch trims
  the blank one, so it reaches the server empty. The values go in the header the route's unpaid 402 advertises:
  `PAYMENT-SIGNATURE` for V2, the V1 `X-PAYMENT` for a route that advertises only x402Version 1, and both for a route
  that advertises both. A case now also fails when it reaches the facilitator's `/verify` or `/settle`, and the check
  fails when the unpaid request stops getting 402 after the batch. Three new faulty builds pass the original five-value
  R24 and fail the twelve-value one: `null_member_deref`, `parse_error_is_500` and `v1_header_unchecked`.
  `probeMalformedHeader` takes `unpaid` (the unpaid answer, so it picks the header without a request of its own),
  `values` and `headers`; given only `unpaidGetStatus: 402`, it sends its own unpaid GET. The Python
  `x402conf resource --malformed-header` still sends the original five in `PAYMENT-SIGNATURE`.
- F14a, a facilitator check in the offline suite (task XC-123). A throwaway key, generated for each run and
  never funded, signs a real EIP-3009 `TransferWithAuthorization` over an EIP-712 domain with `chainId` omitted on
  `eip155:84532`; the same signature is replayed on `eip155:11155111` at the same token address, amount and recipient,
  and `/verify` and `/settle` must both reject it. A control signed over a domain bound to the first network's
  `chainId` must verify and settle there. The faulty `chainless_domain` double accepts a domain without `chainId` and
  is caught. Signing is plain Python (`x402conf.eip712`: Keccak-256, secp256k1 with RFC 6979 nonces), so the package
  still has no dependencies. This closes the gap F14 left open, which needed a live signature.
- The vv job runs in six shards (task XC-125). It had reached its 30-minute limit: main's strict runs took 23.6 to 28.1 minutes, and pull-request runs were cancelled at 30.2 to 30.6. `tools/vv.py verify --shard I/N` verifies the tasks at positions I modulo N, and `tools/vv.py merge` combines the shard receipts into one verdict that fails closed on a missing, duplicated, inconsistent, edited or failed shard. CI runs the shards as the `vv-shard` matrix, 20 minutes each at most, and the job named `vv` merges them. No timeout was raised and every criterion still runs.
- The live pacing test derives its request count (task XC-124). `ts/test/pace.test.ts` no longer asserts that `x402conf-svm live` sends exactly 7 requests: it expects 2 (the shared unpaid GET and R16a's HEAD) plus R24's own requests, read from the run, so it holds when R24 sends more. It reads the report from `--out` and waits for the process to close, because the CLI exits right after printing and a piped stdout can be cut at 8192 bytes on macOS.
- F15, F16 and C4 (task XC-58). F15: a non-object, empty-object or authorization-less `/verify` body is `invalid_payload` (HTTP 400 or `isValid: false`), never an HTTP 5xx. F16: a facilitator registered for one testnet rejects a different testnet in the same family with `invalid_network` or `unsupported_scheme`, and a family wildcard is caught. C4: a client that resumes a settled job reuses that result and does not sign again. Fix sections are in [docs/FIXES.md](docs/FIXES.md#f15). The parity vector file for F15 and F16 is XC-56 and is not in this change.
- An offline CI job another repository can paste in (task XC-83): `docs/ci/x402-conformance-offline.yml` installs the
  released suite and runs `x402conf offline` against the bundled doubles, with no wallet, no funds, no secret and no
  network beyond installing the package. `tests/test_ci_template.py` holds it to that and to the released version, and
  CI's new `ci-template` job runs it as written. docs/USING.md shows it.
- Normative check ids name a pinned upstream spec line (task XC-55). `tools/spec_anchors.py --check --offline` fails when the quoted text in `docs/spec-snapshots/` no longer matches the anchor. `--drift COMMIT` lists the ids whose text changed at that snapshot. The USENIX Security 2026 rules SR1-SR8 and Server-SR1-SR2 are recorded as gaps for XC-59 in `docs/crosswalk/usenix-2026.json`, because this repo does not copy the paper. CI runs the offline check on every push and pull request.
- Check ids are stable (task XC-53). [GOVERNANCE.md](GOVERNANCE.md) states how the project is run.
  `tools/check_ids.py` writes `docs/check-ids.json` from the catalogue (id, profile, one-line property,
  spec basis, first release, status). `python3 tools/check_ids.py --check --since v1.6.0` fails when
  that registry is stale, when an id published at v1.6.0 is missing, or when that id's property changed
  without a deprecation entry in this file. CI runs the check on every push and pull request.
- Docs stay aligned with the code and the contract after every commit. `python3 tools/interdeps.py --docs` (the new
  `docs-aligned` CI job) fails when a derived number, table or generated block is stale: the check, task and criteria
  counts in README.md, the release pins, the latest release on the architecture page, the summary at the top of
  docs/VV.md, the coverage table, the mutation and compatibility matrices, the listed projects and the interdependency
  map. It also fails on a built check with no row in docs/SPEC.md or no section in docs/FIXES.md, a criterion with no
  VV.md row, a module the architecture page doesn't name, an Action input or output missing from the README tables, a
  signed task still called proposed, a stale F range, a version behind the latest release, and a broken relative link
  or anchor. `--docs --fix` regenerates everything generated and leaves the rest to fix by hand; it never writes
  `proofline.json`, a `.sig` file or `guard/`.
- docs/INTERDEPENDENCY.md has a new section, "Action parameters: upstream and downstream": for each step of the
  Action, the inputs it consumes, the files it writes under `results-dir` and the outputs it sets, then each input
  with the steps that consume it.
- Docs brought in line with `main`: SPEC.md rows for F13 and F14; the README's Action tables list `evidence`, `row`,
  `evidence-upload`, `attest`, `not-applicable`, `evidence-dir` and `attestation`; the architecture page names every
  module, including P9, P10, R16a and R24 in the Python CLI, the Lean `Replicas.lean` models and the library checks
  added since 1.6.0; USING.md gives the offline self-test as F1 to F14 and S5; ROADMAP.md and RELEASES.md say which
  tasks are signed, and RELEASES.md lists what is on `main` and not released yet; links to the self-hosted section the
  opt-in matrix removed are gone; COVERAGE.md lists `x402conf resource --unpaid-head` and `--malformed-header` for R16a
  and R24.
- External modes for R16a and R24 in the tier-1 queue (task XC-110).
  - `x402conf resource --malformed-header` adds R24 (five unpaid GETs with a malformed `PAYMENT-SIGNATURE`, graded
    like `x402conf-svm live`), and `--unpaid-head` adds R16a (one unpaid `HEAD`), both on the GET that P1-P7 already
    sent. A `HEAD` is not a `GET`: off loopback it is sent only with `--operator-permission <ref>` (the devnet runner's
    convention) and R16a is skipped without it. `x402conf-svm live` follows the same rule.
  - The queue's `run` job sends them against the row's testnet endpoint, at most eight requests 5 s apart; the HEAD only
    when the row ticked the new optional form box (`consent.unpaid_head`), with the row's consent issue as the
    permission. Tier 1 is now 11 checks (P1-P7, P9, P10, R16a, R24); an external check the run did not reach counts
    as needing the self-hosted run.
- Two tiers in the matrix (task XC-98).
  - **External-verified** (tier 1): the run queue runs the checks that work from outside a project's stack (P1 to
    P7, P9, P10: unpaid GETs, paced, zero spend) against its public testnet endpoint, with the pinned suite release
    (`matrix/queue/suite.json`), on each new release. The queue no longer checks out or runs the project's code, and
    the form no longer asks for a start command.
  - **Full suite (self-hosted)** (tier 2): the project runs the whole suite in its own CI with the Action's new
    `attest` and `not-applicable` inputs. The Action writes one entry per catalogue check (with reasons for checks
    that don't apply), signs it with GitHub artifact attestations and uploads it. The queue verifies it and never
    reruns it: `tools/attestation.py` with `gh attestation verify` (the row's repository, the attested commit, tag and
    run, the pinned suite, every applicable check). An older suite is listed as "rerun on current suite".
  - Rows show the tier, passed/applicable, the denominator (exercised / NA / needs self-hosted), the suite tag and the
    date. Badges read "External-verified · x402-conformance <tag> · Optitransfer" or "Full suite (self-hosted) ·
    x402-conformance <tag> · Optitransfer" with the count and date. The README snippet and attribution are unchanged.
  - The notify hook asks for the tier-1 rerun and, when enabled, runs the full suite and submits its attestation; the
    weekly check asks for tier-1 reruns of new releases and verifies new attestations. The free six months cover
    tier-1 reruns and tier-2 verification and listing. A hosted-staging full run is an exception path by arrangement.
- Free run program (task XC-97). I run the suite for a project, free: one initial run, then queued reruns
  on new releases only, for six months from consent (`program_start`, `program_end` in the row).
  - In return the project is listed with its results, displays the badge in its README with "Conformance tested by
    Optitransfer/x402-conformance", and installs the notify hook (`docs/templates/x402-conformance-notify.yml`, on
    release published).
  - The `run-queue` workflow and `tools/run_queue.py` keep one queue entry per slug on the `run-queue` branch and run
    within `matrix/queue/caps.json`: at least 5 s between probes, testnet ids, the loopback double, zero spend.
  - The project's code runs in a read-only job with no secrets. Full results are sealed to the maintainer's key and
    go to the project privately first. A maintainer's publish comment then opens the row PR.
  - A renewal heads-up issue opens at five months. After the end date the row stays listed with its last result,
    marked stale, and the badge greys out. Self-runs with the Action stay free and unlimited.
  - The form adds the badge consent ("Display the badge in our README with attribution to
    Optitransfer/x402-conformance"), the hook checkbox, the start command and the paid route.
  - The weekly check flags a row whose public README no longer links it.
  - The Action gains `evidence-upload`.
  - The attribution line is now "Optitransfer/x402-conformance" throughout.
- Opt-in matrix (task XC-96): only projects that accept are listed. `docs/MATRIX.md` is compact: a coverage
  summary of accepted projects (by type, chain, language and environment), the accepted projects with evidence, a
  labelled example row, and the suite's reference baseline; the full searchable table is generated on Pages
  (`docs/site/matrix/`, one anchor per row). The named facilitator and self-hosted lists that had not accepted are no
  longer in the matrix. Badges ("Tested with x402-conformance · Optitransfer", the version tested, grey "stale" when
  stale) are made only for listed projects, with copy-paste Markdown and HTML per row. Freshness: a vendor workflow
  template (`docs/templates/x402-conformance.yml`), and a weekly job (`tools/matrix_freshness.py`,
  `.github/workflows/matrix-freshness.yml`) that records each project's latest release and default-branch commit,
  pulls the evidence from its own runs and opens a pull request; a release-alignment column (current, behind, stale).
- Add your project to the matrix (task XC-96): the "Add or update my row" issue form
  (`.github/ISSUE_TEMPLATE/matrix-row.yml`) asks for public details only and three required consents (listing, CC BY
  4.0 for public results, testnet-only probes). The `matrix-row` workflow checks it with `tools/matrix_rows.py` against
  `matrix/schema/row.schema.json` and the public-safe rules (no emails, no secrets, https links, a public handle),
  labels it, comments what to fix, and opens a pull request adding or updating `matrix/rows/<slug>.json` for review.
  Pasted evidence goes through the same refusals as `tools/row_from_evidence.py`. Nothing merges automatically. The
  "Listed projects" table in `docs/MATRIX.md` is generated from the rows and checked in CI.
- Run it yourself (task XC-94): the Action's `evidence: true` and `row:` inputs write one matrix row's
  evidence bundle (the run.json as written, a README and `SHA256SUMS`) and upload it as an artifact. A mainnet network
  is refused before any request, and so is a run graded on mainnet or with a facilitator off loopback. New
  "Add or update my row" issue form, and `docs/RUN-IT-YOURSELF.md` (CLI, Action, MCP, how to get listed).
- Matrix rows (task XC-93): every row in `docs/MATRIX.md` has an environment (testnet, devnet, live-not-run
  or out-of-reach), checks passed out of checks run, a failed count only, the version tested and the run date linking
  its evidence, plus "rerun / get listed" and "missing check?" links. No score or ranking.
- Attribution (task XC-95): a "Tested with x402-conformance" SVG badge per row on the Pages site
  (`docs/site/badge/`, terms in `docs/BADGE.md`, built and checked by `tools/compat_matrix.py`). The public results
  and evidence are CC BY 4.0 (`DATA-LICENSE`); the code stays Apache-2.0. `CITATION.cff`, and a credit line in
  `NOTICE`. Every results document has `provenance` (suite, version, publisher, repo), and the Action's job summary
  ends with "Tested with x402-conformance vX.Y.Z".
- `x402conf-svm mcp --url <mcp-endpoint> --tool <name> [--arguments '<json>'] [--no-initialize]`: one unpaid
  `tools/call` of a paid MCP tool on a live server, paced like `live`, graded X1 on the tool result and P3, P4, P5 and
  P7 on the `PaymentRequired` in it (`checkMcpSeller`). `--no-initialize` grades a server that needs no session in one
  request. MCP is JSON-RPC over `POST`, so it is for servers whose operator agreed. Task XC-89.
- P9 and P10 (task XC-85). P9: the bazaar discovery `info` in a 402, including its example query, body or
  tool arguments, validates against the `schema` the endpoint ships next to it (a Draft 2020-12 subset with no
  dependency; keywords it does not grade are listed, never guessed). P10, with `x402conf resource --well-known`: the
  host's `/.well-known/x402` manifest lists the paid URL, lists only HTTPS URLs on its own host or a subdomain, and
  declares terms a live offer matches; one GET per origin, a 404 is not graded.
- R16a passes an unpaid `HEAD` that is refused with 405 and no `PAYMENT-RESPONSE`, as well as a 402 with an offer: both
  keep `HEAD` away from the handler. A 2xx still fails. Task XC-86.
- C2 and C3 grade a client the caller declares does not sign (`{ signsPayments: false }`) and that signs nothing as not
  applicable instead of failed. Reports, `explain`, SARIF, JUnit (skipped) and the badge show it as N/A and never count
  it as a failure. Without the declaration a client that never pays still fails. Task XC-87.
- Live targets are paced by default: at least 5 s between requests to a non-loopback host (`--min-interval`), an
  optional cap (`--max-requests`; a request over it is not sent and the target is reported skipped), one log line per
  request on stderr and the log in the JSON under `pacing`. This applies to `x402conf live` and `resource` and to
  `x402conf-svm resource` and the new `x402conf-svm live --url`, which grades P1-P7, R16a and R24 on one paid URL in
  7 unpaid requests. Task XC-88.
- Seventeen open-source facilitators were listed in `docs/MATRIX.md` as self-hosted columns, each at a pinned commit,
  run on 127.0.0.1 as my own instance against public testnets, with S0 to S4. The opt-in matrix (XC-96) removed the
  list again, since none of them had accepted. The verify-only F checks on Base Sepolia are task XC-51.
- U1 to U3 for the `upto` scheme and B1 to B3 for the `batch-settlement` scheme (XC-35), on Solana devnet and Base
  Sepolia, exported as `probeUpto` and `probeBatch` with a scheme double, `startSchemeDouble`. U1: a settle never
  exceeds the authorised maximum; U2: `PAYMENT-RESPONSE` reports the settled amount; U3: an `upto` offer never declares
  `upfront` (P7's flow rule, graded). B1: a commitment is served once with its identifier and charge; B2: one
  redemption run claims each channel once, at its latest voucher; B3: a partly failed run is reported and retried per
  channel. The `upto` control is `ts/example/upto-server.ts` on the stock scheme servers, the `batch-settlement` control
  `ts/example/batch-server.ts`; the `no_cap`, `report_max`, `upfront_flow`, `accept_replay`, `claim_every_voucher` and
  `drop_failed` builds are each caught.
- W1 to W3, the sign-in-with-x server rules (XC-37), exported as `probeSiwx`. After a throwaway wallet pays the route
  through the double and signs back in (the control), W1 refuses a message signed for another site even when `Host` or
  `X-Forwarded-Host` names it, W2 refuses the same signed message twice, and W3 refuses a stale, future or expired
  message. The control is the shipped extension with a configured origin and a nonce-tracking storage
  (`ts/example/siwx-server.ts`); the shipped `InMemorySIWxStorage` tracks no nonces, so on its own it fails W2. The
  `origin_from_host`, `no_nonce_store` and `no_time_window` builds are each caught.
- D1 and G1, discovery and A2A (XC-36), exported as `checkDiscovery` and `checkA2aMirrorsHttp`. D1 reads a
  facilitator's `/discovery/resources` and `/discovery/search` (GET only) and checks the V2 section 8 shapes, every
  item's fields, `limit` and the `network` filter; a facilitator that serves neither is unsupported. G1 sends an
  unpaid A2A `message/send` and checks the `input-required` task asks for the same `accepts` as the HTTP route's 402.
  The controls and the `v1_items`, `ignore_filters`, `stale_price` and `not_input_required` builds are in
  `ts/example/discovery-server.ts`.
- R21, settlement preemption for caller-unbound settlement (XC-34), exported as `probePreempt`. On a Base Sepolia
  route whose exact offer uses Permit2, a payment a third party settled first (the server's own settle answers
  `permit2_invalid_nonce`) must not be served, and a spent payment must not be served twice. The facilitator double
  gains a `settle_preempted` mode and answers `permit2_invalid_nonce` for a spent Permit2 payment. The control is
  `ts/example/preempt-server.ts`; the `nonce_used_is_paid` and `serve_before_settle` builds are each caught.
- X1 and X2, the MCP transport checks for paid MCP tools (XC-33), exported from `x402-conformance-svm` as
  `checkMcpPaymentRequired` and `probeMcpTransport`. X1 reads one unpaid `tools/call` and checks the payment-required
  tool result: `isError: true`, the `PaymentRequired` object in `structuredContent` and the same JSON in
  `content[0].text`. X2 runs the R0-R10 faults on a paid tool call: the tool's result comes back only on a final,
  first-time settle, with `_meta["x402/payment-response"]`. The control is `ts/example/mcp-server.ts`; the
  `text_only`, `rpc_error`, `serve_on_failure` and `result_first` builds are each caught.

**Changed**
- The suite no longer says it never signs (task XC-157). README, the site, `docs/USING.md` and the MCP package (its
  README, its description and the server's instructions) now say it never pays or touches mainnet, and that its probes
  sign test payments with a throwaway key that holds nothing. The unpaid modes are unchanged and still sign nothing.
- Probing a host off loopback now needs the operator's written permission for its paid checks (task XC-157):
  `x402conf-svm probe --operator-permission REF` (recorded in the report as `operator_permission`), or the library
  option `operatorPermission`. Without it a probe sends no payment and no signature there, grades each paid check
  unsupported with a reason naming the host, and still runs its unpaid checks; loopback needs no flag. This covers every
  exported probe that sends a payment, Permit2 (R21), upto and batch included.
- x402-conformance-svm now depends at runtime on `@noble/curves` 1.9.7 and `@noble/hashes` 1.8.0 (exact versions; about 4 MB together), which it uses to sign the probes' payments (task XC-157). Its only other dependency is `@x402/core`.
- The `x402conf-svm probe` exit code: a run with a failed check now exits 1 even when other checks are unsupported;
  before 1.7.0 it exited 3, which `ts/README.md` documented since 1.5.0 as "an unsupported result takes precedence over
  a failed one" (task XC-140, as amended). A CI step that treated 3 as "skip" no longer hides a failure behind it. 3 now
  means nothing failed and a check is unsupported.

**Fixed**
- A host name beginning `127.` (such as `127.example.net`) was treated as local by the TypeScript CLI's pacing and its
  unpaid-HEAD permission check (R16a), so `live` sent that HEAD without `--operator-permission` and did not pace the
  requests (task XC-157). Loopback is now localhost, `::1` or an IPv4 address in 127/8, decided on the parsed host.
  `tests/loopback_cases.json` is one table both languages are tested against; Python already decided this way.
- macOS: the `x402conf-svm` JSON on a pipe was cut short when the run exited (task XC-140). The CLI called
  `process.exit()` while stdout was still being written; on macOS a pipe is written asynchronously, so a report longer
  than one pipe buffer (8 KB) reached `| jq` or a parent process truncated. XC-140's `facilitator_calls` made the probe's
  report pass 8 KB. The CLI now exits once stdout and stderr have flushed, so an error printed just before the exit is not
  cut either. Linux writes pipes synchronously, so CI never showed it.

## 1.6.0 (2026-10-24)
- The contract: XC-48, Release 1.6.0, carries the tasks that were still open when 1.5.0 was planned and the two added
  since: R17 to R19 (XC-18), the implementation matrix (XC-19), the framework quickstarts (XC-26), docs examples run by
  CI (XC-27), the compatibility matrix (XC-28), the mutation matrix with the false-positive register (XC-29), and F13
  and F14 (XC-49, XC-50). XC-22 (the R20 corpus case) and XC-24 (the n-replica Lean models) are on XC-48's list and
  landed before the 1.5.0 tag. XC-49 and XC-50 come from
  `docs/proposals/contract-addendum-asset-network-substitution.json`, signed into `proofline.json` with this release;
  every task above is claimed in `vv/claims.json`.
- F13 and F14, two facilitator checks in the offline suite (`x402conf offline`, the Action's `offline` input). F13: a
  payment that carries the quoted amount to the quoted recipient but in a different asset is rejected (asset
  substitution; the faulty `trust_asset` facilitator takes the asset from the requirement on trust). F14: a payment
  authorized for another network is rejected even when amount, recipient and asset match (facilitator-layer network
  substitution; the faulty `trust_network` facilitator). Each has a passing control, the faulty build it catches, a fix
  section in `docs/FIXES.md` and its rows in `docs/COVERAGE.md` and the mutation matrix. F14 checks the facilitator's
  network binding only: a cross-chain replay of an EIP-3009 signature whose EIP-712 domain omits `chainId` needs a live
  devnet test and is not covered offline. The contract tasks are XC-49 and XC-50.
- Every example the docs mark with `<!-- runnable: <kind> -->` is run or checked by CI through
  `tools/doc_examples.py --run`, so a broken example fails the build. The contract task is XC-27.
- The mutation matrix: `tools/mutation_matrix.py` resolves every faulty build in the catalogue the way the credibility
  test does and writes `docs/site/mutation-matrix.json` (each check, its profile, each faulty build with `caught` and how),
  byte-identical for one tree; CI checks it, and the false-positive register exists. The contract task is XC-29.
- R17, R18 and R19 (`probeCacheLeak`, `probePending`, `probeFlows`): a shared cache in front of the paid route must not
  serve the paid content to an unpaid request; a pending, late or unanswered settlement never serves before the payment
  is final and serves once after it; the upfront and escrow flows are checked, each with a passing control and faulty
  builds. The flaky port race in the CLI tests (#67) is fixed by `ts/test/ports.ts`. The contract task is XC-18.
- The implementation matrix: `evidence/impl-matrix/` holds five rows (Express with `@x402/express` 2.28.0 and 2.27.0,
  Hono 2.28.0, FastAPI and Flask with the Python SDK 2.25.0), each a probe run of R0 to R10 against the stock example
  server behind the double, with `run.json`, a README naming the versions and `SHA256SUMS`; `.github/workflows/impl-matrix.yml`
  rebuilds them, one job per row; `examples/python/flask_server.py` is new. The contract task is XC-19.
- The compatibility matrix: `tools/compat_matrix.py` reads every row of `evidence/impl-matrix/` and writes
  `docs/compat-matrix.json` and the implementation-matrix table in `docs/MATRIX.md` (stack, version, network, tool, every
  check's status, the run's path and hashes), byte-identical for one tree; `--check` fails CI when either is stale, and
  `.github/workflows/compat-matrix.yml` rebuilds it on a schedule. The contract task is XC-28.
- Framework quickstarts: `examples/` holds one minimal paid route per framework (Express, Hono and Next on `@x402/*`
  2.28.0, FastAPI and Flask on the Python SDK 2.25.0, Go gin on the Go SDK), and `sh tools/quickstart.sh <framework>`
  takes a clean checkout to a first R0 to R10 result behind the facilitator double, writing
  `examples/<framework>/quickstart-result.json`; the `quickstarts` CI job runs all six. The contract task is XC-26.
- Dependencies: every open Dependabot alert on the default branch is cleared (38 on 2026-10-24, all in the example apps
  and the probe's lockfiles). `examples/go` moves `golang.org/x/crypto` to 0.52.0 (which needs `go 1.25.0`, so the go
  directive and CI's Go setup follow), `go-ethereum` to 1.17.0, `gnark-crypto` 0.18.1, `klauspost/compress` 1.18.7,
  `quic-go` 0.59.1, `gorilla/websocket` 1.5.3, `mongo-driver` 1.17.7, `x/net` 0.55.0, `edwards25519` 1.1.1 and the
  OpenTelemetry modules to 1.41.0 while the Go SDK pin is unchanged. The Node lockfiles (`ts/`, the devnet runner, the
  Express, Hono and Next quickstarts) carry `zod` 4.6.6 through an override, which reverses the 1.5.0 decision to leave
  the SDK's `zod` 3 pin alone; the Next quickstart also moves `uuid` to 11.1.1, `decode-uri-component` to 0.5.1, `ws` to
  8.22.0 and 7.5.13 under their parents and `bn.js` to 4.12.5 under `@walletconnect/utils`. The SDK pins (`@x402/*`
  2.28.0, Python 2.25.0, the Go SDK) do not change.

## 1.5.0 (2026-10-23)
- The contract: XC-39 to XC-46 (R16a, R22, R23, R24, C1, C2, C3, F12) are signed and claimed (#55), XC-23 is claimed
  (#48), XC-30 is claimed, and XC-47 for S5 is proposed, unsigned (#49). XC-31 (this release) is amended to depend on the
  tasks that are built, and XC-48, Release 1.6.0, carries the eight tasks that were open when 1.5.0 was planned (XC-18,
  XC-19, XC-22, XC-24, XC-26 to XC-29); two of them, the R20 corpus case and the n-replica Lean models, landed before
  the tag. [RELEASES.md](RELEASES.md) at the repository root maps every release to what it added, with the narrative in
  [docs/RELEASES.md](docs/RELEASES.md), and [docs/COVERAGE.md](docs/COVERAGE.md) lists every check with its profile,
  where it runs and its controls and faulty builds, and the networks, schemes, stacks, facilitators and Lean models the
  evidence covers.
- Lean: `lean/X402Conformance/Replicas.lean` models n replicas; its five theorems include `shared_cas_at_most_one_grant`
  (a shared atomic check-and-set admits at most one grant) and `partitioned_caches_admit_double_grant`, with standard
  axioms only. The contract task is XC-24.
- The R20 corpus case, `corpus/cases/2026-10-23-R20-express.json`, from a `--share` run of `x402conf-svm probe --retry`
  against a stock `@x402/express` 2.28.0 server with no idempotency record (R20a and R20b fail); `ts/example/retry-server.ts`
  now runs standalone. The contract task is XC-22.
- MCP: `x402_explain_check` finds the fix section of a check whose id has a lowercase suffix (R11a to R11f, R16a, R20a,
  R20b); the heading lookup used to upper-case the id.
- `x402-conformance-mcp` depends on zod 4.6.6: Dependabot flagged 4.1.12 for memory exhaustion while validating oversized
  constrained collections, and the MCP server validates every tool input with zod. The `x402-conformance-svm` and devnet
  lockfiles resolve zod 3.25.76 through `@x402/core`'s `^3.24.2` range, which no 4.x satisfies; that pin moves when
  upstream's does.
- `tools/interdeps.py` no longer writes a per-component file count into the map, so a pull request that adds a file no
  longer stales the committed map of every other open pull request (#52).
- The MCP server is published to the MCP Registry as `io.github.atsp-protocol/x402-conformance` on each GitHub release
  (`.github/workflows/mcp-registry.yml`, GitHub OIDC). The workflow checks that `server.json` matches the release tag
  and skips a version the registry already lists.
- The v1.5 contract addendum (XC-22 to XC-37) was signed into `proofline.json` after 1.4.0.
- Dev dependencies: vitest 4.1.12.
- S5, every advertised kind gets a verdict: the offline checks read the facilitator's `/supported` and send `/verify`
  once for each kind it lists. Each answer must be `isValid: true`, or `isValid: false` with an `invalidReason`; an
  exception (a 5xx or a dropped answer over HTTP) or a refusal with no reason fails. The reference double passes, with
  one kind or with a second network it answers `invalid_asset` for. The `advertise_unhandled` build (a listed kind its
  `/verify` has no handler for) and the `reasonless_invalid` build each fail (`tests/test_offline.py`). A facilitator
  double with no `supported()` is not graded on S5. A fix section is in [docs/FIXES.md](docs/FIXES.md#s5). The contract task, XC-47, is proposed.
- R22, the paid response keeps the handler's 2xx status and headers (`probeStatus`): after a successful settle the
  client receives the handler's own status and headers. A 201 stays a 201 with its Location and a 202 stays a 202 with
  its Content-Location. Only 2xx statuses are graded, since a paid 3xx is never settled (R15). The control is
  `ts/example/status-server.ts`; a build that rewrites the paid response to 200 fails, on Solana devnet and Base
  Sepolia (`ts/test/handler-status.test.ts`). The contract task is XC-40.
- R12, parallel requests with one payment identifier (`probeParallel`): the probe sends eight requests at once with the
  same payment-identifier id and a fresh payment each, and fails a server that settles more than one of them or serves
  one that doesn't name the settlement. R13, two replicas (`probeReplicas`): the same id goes to one replica, then the
  other, then both at once, and the service must settle it once in all. The control is `ts/example/replica-server.ts`
  (an idempotency record that reserves the key before it awaits, shared by both replicas); the `check_then_set` build
  and a per-process record each fail, on Solana devnet and Base Sepolia (`ts/test/concurrency.test.ts`). The contract
  task is XC-17 (AC01, AC02).
- C3, a client offered V2 never falls back to V1 (`checkClientKeepsV2`). A recording proxy in front of a paid route
  adds a V1 body for the same offer to the route's 402, next to its V2 `PAYMENT-REQUIRED` header. The client must pay
  with `PAYMENT-SIGNATURE` at `x402Version` 2; a payment with `X-PAYMENT` or at `x402Version` 1 fails, and so does a
  client that never pays. Only a V2 payment is forwarded, so nothing settles for a V1 one. The stock `@x402/fetch`
  client passes and a client that reads the V1 body first is caught, on Solana devnet and Base Sepolia
  (`ts/test/client-version.test.ts`). A fix section is in [docs/FIXES.md](docs/FIXES.md#c3). The contract task is XC-45.
- C2, a client pays an offer within its own policy (`checkClientOfferPolicy`): given several offers a client must
  choose one on its configured networks and within its maximum amount, not the first, and never sign for a network
  outside its set. A recording proxy puts two decoys before the route's offer in the 402 (the same offer on a network
  outside the client's set, and one on its network above its maximum), answers a payment for a decoy with 402 so
  nothing settles, and reads which offer the client signed. The stock `x402Client` with `@x402/fetch`, registered only
  for its network and capped with spend controls, passes; a client that signs the first offer and one that ignores its
  maximum are caught, on Solana devnet and Base Sepolia (`ts/test/client-offers.test.ts`). A fix section is in
  [docs/FIXES.md](docs/FIXES.md#c2). The contract task is XC-44.
- C1, a client never hands a 402 to its caller as a success. `checkClientHandles402` runs a client once through a
  recording proxy in front of a paid route behind the facilitator double. It passes when the client pays and gets a
  2xx, or rejects with an error, and fails when the client resolves with the 402. The stock `@x402/fetch` client, the
  same client with a policy that declines the price, and a client that pays a 402 before its status check pass; a
  client whose status check accepts every status and whose payment step only runs for rejected statuses is caught
  (`ts/test/client-status.test.ts`, Solana devnet and Base Sepolia). A fix section is in
  [docs/FIXES.md](docs/FIXES.md#c1). The contract task is XC-43.
- R23, a client abort during settle (`probeAbort`): the probe pays a route, drops its connection while the server's
  `/settle` is in flight and then resends the same signed payment. It passes when nothing was settled, or when the
  payment was settled once and the resend gets the settled result with no second charge. The stock `@x402/express`
  server with an idempotency record written when `/settle` succeeds passes; a server that writes its record only once
  the response is delivered, and one with no record, fail (`ts/test/abort.test.ts`, on Solana devnet and Base
  Sepolia). A fix section is in [docs/FIXES.md](docs/FIXES.md#r23). The contract task is XC-41.
- R24, a malformed payment header (`probeMalformedHeader`): the probe sends a paid route five `PAYMENT-SIGNATURE`
  values that are not base64, not JSON or not an object, and passes when every one gets 402 or 400 with a structured
  error, never a 5xx, a dropped connection or the content. The stock `@x402/express` server passes; a build that decodes
  the header itself and throws, and one that drops the connection, fail (`ts/test/malformed-header.test.ts`, on Solana
  devnet and Base Sepolia). A fix section is in [docs/FIXES.md](docs/FIXES.md#r24). The contract task is XC-42.
- `tools/interdeps.py` generates `docs/INTERDEPENDENCY.md` from `proofline.json`, the unmerged addenda,
  `vv/claims.json`, the check catalogue and the tree, with a mermaid graph of the tasks. `--check` fails when the
  committed map is stale; `--drift` fails when a doc names a check id, CLI flag or Action input the code doesn't have,
  when the code has one no doc names, or when the package versions disagree; `--versions X.Y.Z` fails unless every
  package is at X.Y.Z. CI runs `--check` and `--drift`, and `tests/test_interdeps.py` shows each kind of drift is
  caught. The `ts/README.md` now documents the R11 binding flags, which no doc named. The contract task is XC-23.
- `tools/interdeps.py` also maps every tracked file to one of 36 components (code, tests, docs, the contract, CI,
  distribution) with the edges between them, drawn in `docs/INTERDEPENDENCY.md`; `--check` fails when a file is in no
  component. `--gate --base REF` fails a change that leaves a doc, contract or test component directly downstream
  neither touched nor acknowledged with `Interdeps-Ack: <component> - <reason>`, and lists the rest for review. CI
  runs the gate on pull requests. The contract task is XC-23.
- R15, no settlement when the paid handler fails (`probeDelivery`): the probe pays a route that answers 5xx, one that
  redirects and one that throws, and fails a server that calls `/settle` for any of them or sends a
  `PAYMENT-RESPONSE`. The control is `ts/example/delivery-server.ts`, which settles only after a 2xx; the
  `settle_first` and `settle_below_400` builds each fail, on Solana devnet and Base Sepolia
  (`ts/test/handler-failure.test.ts`). The contract task is XC-18 (AC01).
- R16, a paid `HEAD` is never settled (`probeHead`): the probe sends `HEAD` with a payment to a paid `GET` route and
  fails a server that answers 2xx, calls `/settle` or sends a `PAYMENT-RESPONSE`. The control is
  `ts/example/head-server.ts`; the `head_settles` build fails, on Solana devnet and Base Sepolia
  (`ts/test/head.test.ts`). The contract task is XC-18 (AC02).
- R16a, an unpaid `HEAD` gets the same 402 as `GET` (`probeUnpaidHead`): it fails a paid route whose unpaid `HEAD`
  is not answered 402 with a `PAYMENT-REQUIRED` offer. The control is `ts/example/head-unpaid-server.ts`; the
  `head_bypass` build (a paywall that matches only `GET`) fails, on Solana devnet and Base Sepolia
  (`ts/test/head-unpaid.test.ts`). The contract task is XC-39.
- F12, `/verify` rejects an unsupported network or an asset that is not a token contract: the offline harness verifies
  a well-formed payment on a network the facilitator doesn't advertise and one in an address with no contract code,
  and each must be answered `isValid: false` with a reason. The `trust_kind` double fails it. The contract task is XC-46.
## 1.4.0 (2026-10-22)
- R14, a crash between a successful `/settle` and the response (`x402conf-svm probe --crash`, Action `crash: "true"`).
  The probe kills the server while `/settle` is answering and again as the response starts, restarts it (the `--start`
  command, or `--crash-kill` and `--crash-restart` for a server it didn't start) and presents the same payment, with a
  payment-identifier id when the server advertises the extension. It fails a server that settles again, answers 402,
  or refuses without naming the transaction or payment, on Solana devnet and Base Sepolia. The control is
  `ts/example/crash-server.ts` (a durable idempotency record), and three faulty builds of it each fail. A fix section is
  in [docs/FIXES.md](docs/FIXES.md#r14); the contract task is XC-21.
- R20, retry double-pay (`x402conf-svm probe --resource <url> --retry`, Action input `retry`): the client times out
  before `/settle` answers and retries. A retry with a fresh payment under the same payment-identifier id must not be
  settled again (R20a), and a retry resending the same signed payment must get the original result (R20b); both are
  graded on Solana devnet and Base Sepolia against the facilitator double, which can now hold `/settle`
  (`settleDelayMs`) and counts successful settlements. `checkClientRetry` grades a client's own retry: it must resend
  the payment or keep the payment id. The stock `@x402/express` server with an idempotency record keyed by the request
  and the stock `@x402/fetch` client with a payment id pass; servers with no record or a record keyed by payment, and a
  client that re-signs on timeout, are caught (`ts/test/retry.test.ts`).
- [docs/INTERDEPENDENCY.md](docs/INTERDEPENDENCY.md): every contract task and its dependencies, every check with its
  spec basis, upstream refs, code, tests and docs, the entry points and the downstream drafts, with a mermaid graph.
  It is generated from the contract, the proposed addenda and the tree. The generator (`tools/interdeps.py`), its tests
  and the CI step that fails on a stale map or on docs-versus-code drift land with contract task XC-23, once signed.
- Proposed (unsigned) contract addendum for the rest of the roadmap, XC-22 to XC-37
  ([docs/proposals/contract-addendum-v1.5-full.json](docs/proposals/contract-addendum-v1.5-full.json)), including
  R20: a client that times out and retries must never pay twice for one request.
- Docs synced with the code on `main`: the README says which commands and Action inputs need 1.4.0 (published 1.3.1
  and `@v1` don't have them yet) and lists the `pr-comment` and `github-token` inputs; the MCP check tool is P1-P7;
  ARCHITECTURE lists the binding probe, test helpers, MCP server, Docker image, GitLab template and corpus; the project
  page lists F10, F11, P6, P7 and R11; CONTRIBUTING matches CI's local checks; SPEC.md records the 2026-10-22
  re-check of the upstream spec (no normative change).
- Roadmap for v1.4 and v1.5 ([docs/ROADMAP.md](docs/ROADMAP.md)): payment-to-request binding on a real resource
  server (R11), a fail-closed oracle, F11, P6, P7 and a stricter F5, then concurrency and idempotency (R12-R14) and payment versus
  delivery (R15-R19). Checks are classified as normative, security profile or resilience, and an adoption track (A1 to
  A8: one-line demo, 3-line Action with a PR summary, fix hints, framework quickstarts, badge, regression corpus,
  compatibility matrix rebuilt in CI, examples) is built into the code. The release gate for dropping the experimental
  label is written down. The new contract tasks are proposed, unsigned, in
  [docs/proposals/contract-addendum-v1.4-v1.5.json](docs/proposals/contract-addendum-v1.4-v1.5.json).
- README and the Action list F10 and F11 with the rest of the offline self-test.
- A first run with nothing to set up: `npx -y x402-conformance-svm demo` runs R0-R10 against a bundled mock resource
  server (`ts/src/mock-server.ts`, @x402/core only) behind the facilitator double, and `x402conf demo` runs S1-S4 and
  P1-P7 against a bundled mock facilitator and paid route, then the F1-F11 self-test. No wallet, no chain, a few
  seconds each. `--fault` shows a failing run, with a fix link under every failed check. A CI job installs both packed
  packages the way a new user would and fails if either one-liner takes 60 s or more.
- Action `pr-comment: "true"` (off by default) posts one sticky pull request comment with the result and a fix link
  per failed check, updated in place on every run (`x402conf pr-comment`). On a fork's read-only token it warns.
- Badge: the action writes `badge.json` (a shields.io endpoint: `pass n/n`, `n failing` or `unsupported`) and has a
  `badge` output; `x402conf report --badge FILE` writes it outside the action.
- The suite's oracle fails closed. The reference verifier parsed amounts with `int()`, so a malformed amount raised
  instead of being rejected, and forms `int()` accepts but V2 atomic units don't (`" 10000 "`, `"+10000"`, `"10_000"`,
  `"010000"`, non-ASCII digits) passed. Amounts are now parsed strictly (ASCII digits, no leading zeros, within
  uint256); a malformed payload amount is `invalid_payload`, and a malformed, zero or negative requirement amount is
  `invalid_payment_requirements`. F1 also refuses six non-canonical amounts, and a new `lenient_amounts` double is
  caught by F1.
- R11, payment-to-request binding on a real resource server (TypeScript, `probeBinding`): a control, R11a (a payment
  for the cheap route presented on the expensive one), R11b (`payTo`, asset or network altered) and R11e (encoded
  separators and dot segments in a parameterised paid route). The stock `@x402/express` 2.28.0 server passes on Solana
  devnet and Base Sepolia, and two faulty builds in `ts/example/binding-server.ts` are each caught by the sub-check
  they target.
- R11c (a payment for the cheaper HTTP method presented with the dearer one), R11d (the same for a query-priced route)
  and R11f (sign-in-with-x access recorded for the route that was priced and settled, not the client's
  `PaymentPayload.resource.url`). The stock `@x402/express` server passes R11c and R11d and the `trust_client` build
  fails both. For R11f, a SIWX server that records the settled path passes, and the stock `@x402/extensions` 2.28.0
  settle hook fails (the public upstream issue x402-foundation/x402#3838, fix proposed in #3840). R11f needs
  `@x402/extensions` and `viem` next to the probe and reports unsupported without them. A `refuse_paid` build fails
  the R11 control.
- `x402conf-svm probe` takes the binding routes (`--cheap`/`--expensive`, `--by-method`, `--by-query`, `--param`,
  `--siwx-cheap`/`--siwx-expensive`), with or without `--resource`; the Action has matching `binding-*` inputs and
  `x402conf report` reads the R11 results from `resource-server.json`.
- F5 also requires `settlement_pending` to carry the network (V2 §9). New F11: `/verify` is read-only (V2 §7.1), with
  a `verify_commits` double. New P6 (`PAYMENT-REQUIRED` header over 8 KB is a warning, over 16 KB an error) and P7
  (an `upto` Solana offer without `extra.paymentFlow`, a warning: V2 §6.1 and the upto SVM scheme text disagree).
- Faulty builds for every check that lacked one: `pending_without_tx` (F5), `verify_commits` (F11),
  `guard_credit_on_error` (F6), and probe servers `serve_unpaid` (R0) and `no_payment_response` (R10).
- Credibility gate: `spec.CATALOG` names, for every check, its profile, spec basis, a passing control and the faulty
  build it catches; a test resolves every reference and runs every fault to confirm its check fails.
- Results format `x402-conformance-evidence/2`: every result carries `profile` (`normative`, `security-profile`,
  `resilience`) and `basis`; probe results also carry a `fix` link. Documents carry the tool and runtime versions.
- The facilitator double reports the EVM payload's own `from` as the payer.
- Entry points share one report: `x402-conformance.report/1` (check IDs, status, severity, detail, summary, links)
  from the Node CLI and the new test helpers, with a `via` field naming the entry point. The same `via` goes into the
  User-Agent. No telemetry.
- `x402conf-svm resource --url`: P1-P7 in Node, ported from the Python CLI and checked against it (pass/fail and
  severity) on 37 answers in CI. Two differences the port found are fixed in Python: `maxTimeoutSeconds: 60.0` is the
  JSON number 60 and now passes P4 in both, and an amount or network with a trailing newline now fails P4 in both.
- `x402-conformance-svm/testing`: `runConformance()`, vitest and jest matchers (`toPassX402Conformance`,
  `toBeValidX402Challenge`), `assertX402Conformance()` for node:test, and `saveReport()`.
- `--share` (opt-in): writes an anonymised corpus case and prints a link to the new "Share a corpus case" issue form.
  Nothing is sent. The corpus, its schemas and the case template live in top-level `corpus/`; accepted cases go in
  `corpus/cases/` and CI re-runs every one.
- A stock `@x402/hono` example server, tested on Solana devnet and Base Sepolia alongside `@x402/express`.
- docs/USING.md: one page for using the suite from each stack.
- `x402-conformance-mcp`, a new package: the suite as seven MCP tools over stdio (`npx -y x402-conformance-mcp`), with
  MCP registry metadata, plus the four read-only tools for the Vercel AI SDK (`/ai-sdk`) and LangChain (`/langchain`).
- The Python CLI names its entry point too (`X402CONF_VIA`, default `cli-py`, in the User-Agent and the output), and
  `x402conf resource --share` writes the same anonymised case as the Node CLI. A shared fixture keeps the two equal.
- A Docker image (`ts/docker/Dockerfile`): both CLIs and the MCP server, with `x402-conformance ci` for any CI system
  that runs containers, and a GitLab CI template (`ts/ci/gitlab`). CI builds the image and runs it.
- A pytest plugin, registered when the package is installed: the `x402` fixture (`check_payment_required`, `probe`,
  `assert_passed`), `--x402-report-dir` and `--x402-share`. The stock x402 Python SDK (2.25.0) FastAPI middleware
  passes R0-R10 on Solana devnet, and CI runs it.

## 1.3.1
- XC-08: cross-request payment replay security — the reference verifier records the requirements hash each transaction
  was verified under and refuses the same transaction against a different requirements set (amount escalation, recipient
  substitution, resource substitution), and fails closed on missing or malformed requirements. Check F10 with a
  `cross_request_replay` fault, nine new tests; SPEC.md separates settlement validity, payment-requirement validity,
  authorisation of the current resource, and replay prevention.


## 1.3.0 (2026-10-20)
Fixes from an end-to-end review of 1.2.1, plus the EVM probe and 402 validation.

**Fixed**
- R3 no longer fails correct servers. The facilitator double used to answer success after 30 s, so a stock
  `@x402/express` server (whose facilitator client waits up to 90 s) was reported as serving on a timeout. The double
  now never answers, and a server passes if it serves nothing by the probe's 60 s deadline. A stock `@x402/express`
  server is tested in CI and passes.
- The Action fails closed. A requested check that crashes or leaves no results file now fails the job instead of
  passing, and so does a run that requested nothing. The probe refuses to run when something else already answers on
  your server's port or the double's port is taken, stops when a `--start` server exits, and always writes `--out`.
  The probe also stops at R1 if your server serves without calling the double, instead of grading another
  facilitator.
- S1 is version-aware: a facilitator that advertises only `x402Version: 1` kinds is graded against V1 §7.3 instead of
  failing for missing V2 fields.
- S4 splits by evidence: a missing or invalid `extra.feePayer` is an error; a fee payer not listed in `signers` is now
  a warning, because the spec doesn't require it. Warnings show in the summary and SARIF and never fail a run.
- S0 is a real check: an unreachable `/supported`, a non-200 or a non-JSON body is reported as S0 with the reason, and
  a 401 or 403 says how to pass credentials.
- The Action no longer replaces your Node: it runs the probe on a pinned, checksum-verified Node 24 kept out of your
  PATH, and no longer runs `setup-python` or `setup-node`.

**Added**
- The probe grades **Base Sepolia** (`eip155:84532`, `exact` with EIP-3009) as well as Solana devnet, picked from
  your 402 automatically or with `--network`. A server that offers neither is reported as **unsupported** (exit code
  3), not failed.
- R10: the served response must carry a `PAYMENT-RESPONSE` header that decodes to `success: true`.
- `x402conf resource URL...` (and the Action's `resources` input): P1-P5 validate any paid URL's 402 answer on any
  network, V1 or V2, with one unpaid GET.
- Facilitators that need credentials: set `X402C_FACILITATOR_AUTHORIZATION` and `X402C_FACILITATOR_AUTH_HOST`. The
  credential is read only from the environment, sent only to that host and never printed.
- `--version` on `x402conf` and `x402conf-svm`; `--help` lists every subcommand and exits 0.
- `--fail-on-error` on `live`, `resource` and `report`. Without it they exit 0 after writing results, as before.
- `ts/example/express-server.ts`, a stock `@x402/express` server, and EVM support in `ts/example/server.ts`.
- README: a 60-second quickstart, who it is for, a badge ("tested with", not certification) and the current results.
  Issue forms for adding a facilitator to the results and for false positives; Discussions are open.
- The npm package ships its licence.

**Changed**
- Documented exit codes now match the code. `x402conf`: 0 ok, 1 failed (with `--fail-on-error`, or `offline`/`devnet`),
  2 usage error. `x402conf-svm`: 0 pass, 1 fail, 2 usage or run error, 3 unsupported.
- Spec links point to the canonical x402-foundation/x402 repository.
- `tools/vv.py` on a pull request (or with `--pre-merge`) reports the "pushed to main" criterion as pending instead of
  failing; every other criterion still fails, and the run on main stays strict. The receipt records the mode.

## 1.2.1 (2026-10-20)
- Published to PyPI as `x402-conformance` and to npm as `x402-conformance-svm`; the README and project page now
  install from them.
- README for public use: an install table, CLI
  exit codes, Action outputs, how to verify the signed Proofline contract yourself, and security and contributing
  sections. Proofline links point to its new home, github.com/Optitransfer/proofline.

## 1.2.0 (2026-10-20)
- `x402conf report` turns `live.json`, `resource-server.json` and `offline.json` into SARIF 2.1.0 (for GitHub code
  scanning) and JUnit XML. Each failed check links to its fix. The Action writes both files and exposes them as the
  `sarif` and `junit` outputs, and its job summary links to the fix guide.
- docs/FIXES.md: for every check (S0-S4, F1-F9, R0-R9 and FX), what failed, why it matters and how to fix it.
- README: uploading failures to code scanning, and one-command runs with `pipx run` or `uvx`.
- Packaging, ready to publish: the Python wheel now ships the devnet runner's Node helpers, so `x402conf devnet` works
  from a PyPI install, and has project URLs. The TypeScript runner (`ts/`) is no longer marked private and lists the
  files, repository and keywords npm needs, so `npx x402conf-svm` works once it's published.

## 1.1.0 (2026-10-20)
- M1 devnet evidence: F1 to F6 ran over real `/verify` and `/settle` on Solana devnet against my self-hosted
  reference facilitator (`@x402/core` and `@x402/svm` 2.28.0), then against its fault-injected builds. F1, F2, F3, F5
  and F6 pass, and every fault-injected build is caught by the check it targets. F4 fails: the reference deduplicates
  by transaction but not by memo, so two different transactions with the same memo both settled. Results, transaction
  links and hashes are in `evidence/devnet`.
- The devnet runner retries public RPC rate limits (HTTP 429 and 5xx) with backoff, both in the Node helpers (which
  also covers the `@x402/svm` client and facilitator) and in the runner's own RPC calls.
- README: a complete workflow file you can copy, a table of the Action's inputs and outputs, an example job summary,
  and the devnet results. ROADMAP, MATRIX and ARCHITECTURE now reflect the devnet run.

## 1.0.0 (2026-10-20)
- GitHub Action `x402 Conformance` (`action.yml`): live S1-S4, resource-server checks R0-R9 and the offline F1-F9
  suite, with a job summary and a `result` output.
- TypeScript runner (`ts/`) for resource servers on `@x402/core` and `@x402/svm`: a facilitator double with fault
  modes and a probe of the paid route.
- Devnet runner (`x402conf devnet`): F1-F6 over real `/verify` and `/settle` against a self-hosted reference
  facilitator on Solana devnet, with fault-injected builds. Devnet evidence follows once the fee payer is funded.
- Lean: `Pending.lean` models timeouts, `settlement_pending` reconciliation and concurrent settles.
- The Proofline contract is signed by the owner key.
- docs/MATRIX.md and docs/MANAGED.md.

## Earlier, unreleased
- Fixed the reference facilitator double: it marked a payment as seen before the payment was final, so retrying a
  settle that was still `settlement_pending` came back as `duplicate_settlement` instead of the final result. That
  contradicts V2 §9, where `settlement_pending` is non-terminal. A payment is now recorded only once its outcome is
  final, and a confirmed on-chain failure answers `invalid_transaction_state` and stays terminal.
- New offline checks. F7: a pending settle retried with the same body reaches its final result and is credited exactly
  once. F8: a failure confirmed after pending is terminal and never stuck pending. F9: a 503, a non-JSON page or a
  truncated body is never credited, and the payment stays retryable. Each has a faulty double that must fail it
  (`burn_on_pending`, `stuck_pending`, and the guards `guard_trust_any_status` and `guard_give_up_after_error`).

## 0.1.0 (2026-10-20)
- First prototype. Live checks S1 to S4 read only `GET /supported`. Safety checks F1 to F6 run against in-process facilitator doubles, using devnet fixtures.
- Lean models: `credit_sound`, `step_idem`, `step_nodup` and `run_nodup` for the credit rule, plus `consume_once` and `only_open_consumes` for nonces. Every one of them depends only on `propext`.
- First evidence run (2026-10-20). Dexter, PayAI and the x402.org facilitator pass S1 to S4.
- A Proofline contract (`proofline.json`) with V&V tooling (`tools/vv.py`) and a traceability matrix (`docs/VV.md`). The contract was not yet signed in this release; I signed it for 1.0.0.
