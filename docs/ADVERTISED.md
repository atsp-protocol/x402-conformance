# What you advertise, held against what your server answers

A price in a listing goes stale. A short address in your docs stops working. Your server is fine, every check of it is
green, and a buyer who follows what you advertise gets a 404 or another price. `x402conf resource --advertised FILE` (P17) reads a
list of the addresses and terms you advertise and asks your server for each of them, once, without paying.

It is graded only when you hand in your own list. No rule of the specification is broken when a list is old.

## The list

[`examples/advertised/advertised.json`](../examples/advertised/advertised.json) has three rows. The format is
`x402-conformance.advertised/1`, [its schema](../agent/schemas/advertised.schema.json):

```json
{
  "schema": "x402-conformance.advertised/1",
  "origins": ["https://api.example.com"],
  "rows": [
    {
      "url": "https://api.example.com/v1/report",
      "amount": "10000",
      "network": "eip155:84532",
      "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
      "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
      "source": "generated"
    }
  ]
}
```

- `origins` names the hosts the list is about. A row on any other host is refused, and then nothing at all is sent.
- `amount` is in atomic units, as text, the way your 402 writes it: `"10000"` is 0.01 USDC.
- `source` is `generated` when your release writes the row and `hand-written` when a person did. The result shows the two apart, so
  that you see which rows nobody makes by machine.
- `method` may name another method than GET. Such a row is not asked for. It is reported as not checked, never as passed.

A list has 1 to 50 rows.

## Make it when you release, and commit it

Write the list from the configuration that sets your routes and prices, the short addresses included, as a step of your release. Commit
the file. The check then holds your live server against the committed copy, and a price you change on purpose shows as a difference in that file
before it ships.

**A list made anew from the same configuration at the moment of the check proves nothing.** It agrees with the server by
construction: both read the same setting, so the check can never fail, whatever you advertise elsewhere.

What your configuration cannot know, an old address in old docs or in a listing, you write by hand and mark as `hand-written`.

## Run it in your CI

```yaml
- name: What we advertise is what we answer
  run: pipx run --spec "git+https://github.com/atsp-protocol/x402-conformance@v2" x402conf resource --advertised advertised.json --fail-on-error
```

**Run it at every deploy, against the server you have just deployed.** What you advertise and what you answer part at the moment one of
them changes, and that is a deploy. A run by the calendar is a backstop: it finds the difference days later.

**Keep `--fail-on-error`.** Without it the command ends with 0 even when a row fails, as every `resource` run does, and your CI
stays green. With it these end above zero: a row that failed, a run in which no row was graded, and a run that the request cap
(`--max-requests`) cut short.

## What is sent

One unpaid GET for each row, 5 seconds apart unless you set `--min-interval`. No redirect is followed, no payment and no signature is
sent, and nothing is fetched but the addresses in your list. The list and the result stay with you.

## What a row must answer

A row passes when the answer is a 402 and one of its offers has the row's `network`, `asset`, `payTo` and `amount`. It fails on:

- any other status, a 404 and a redirect among them. A 200 is named for what it is: answered without asking for payment;
- terms that no offer has. The result names which of the four differ;
- no answer.

Addresses that start with `0x` are compared without regard to case, all others exactly.

## What it does not see

A copy of your list on somebody else's site. When a directory still shows last month's price and your own list is right, this check passes: it asks your
server and reads your file, and it fetches no listing. Look at those copies yourself after you change a price.
