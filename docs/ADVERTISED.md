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
      "payTo": "0x789Df09f16803E86c01b6DF944eDB852504a1510",
      "source": "generated"
    }
  ]
}
```

- `origins` names the hosts the list is about. A row on any other host is refused, and then nothing at all is sent.
- `amount` is in atomic units, as text, the way your 402 writes it: `"10000"` is 0.01 USDC.
- `url` is written in ASCII, with no `.` or `..` as a part of its path: programs don't agree on what the rest means. A name or a path with
  other letters goes in the form it is sent in (`xn--...`, `%C3%A9`).
- `payTo` is your own address, the one your 402 names. The one shown here is for tests: anybody can have its key.
- `source` is `generated` when your release writes the row and `hand-written` when a person did. The result shows the two apart, so
  that you see which rows nobody makes by machine.
- `method` may be `POST`, `PUT` or `PATCH`, with `body_file`, a file in the folder of the list, at most 64 KiB, and `content_type` when it
  isn't JSON. [Rows that are asked with POST](#rows-that-are-asked-with-post) says when such a row is sent. A row that isn't sent is
  reported as not checked, never as passed.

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
stays green. With it these end with 1: a row that failed, a run in which no row was graded, and a run that the request cap
(`--max-requests`) cut short.

A run in which no row was graded, because none may be asked, never ends with 0. Without `--fail-on-error` it ends with 2 and says NOTHING
WAS GRADED, with the reason, as every other command does; with `--fail-on-unsupported` it ends with 3. `--fail-on-warning` changes nothing
here: a row that fails is a failure and no warning.

The npm command has the same check, with the same words and the same exit codes:

```
npx -y x402-conformance-svm resource --advertised advertised.json --fail-on-error
```

The GitHub Action takes the file as its input `advertised`, and a row that fails fails the job, as any failed check does:

```yaml
- uses: atsp-protocol/x402-conformance@v2
  with:
    advertised: advertised.json
    offline: "false"
```

The list runs alone, so `resources` doesn't go into the same step: use the Action a second time for them, with a `results-dir` of its
own. The Action has no input for `--operator-permission`: a row with POST, PUT or PATCH to a server that isn't on the runner itself is
reported as not checked there, and a list of nothing but such rows fails the job, with the reason in the step's log. Run the command itself for those.

## Rows that are asked with POST

```json
{
  "url": "https://api.example.com/v1/search",
  "method": "POST",
  "body_file": "bodies/search.json",
  "amount": "10000",
  "network": "eip155:84532",
  "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
  "payTo": "0x789Df09f16803E86c01b6DF944eDB852504a1510",
  "source": "generated"
}
```

```
x402conf resource --advertised advertised.json --operator-permission "our own server" --fail-on-error
```

**Off loopback a POST, PUT or PATCH is sent only with `--operator-permission`**, the word of whoever runs the server. Without it, and
without a `body_file`, the row stays not checked. A route that asks for no payment does what the body says, so take a body that
does no harm when it is carried out: that is the very fault this row looks for.

A `body_file` outside the folder of the list, one that isn't there and one that is too large end the run before anything is sent.

## What is sent

One unpaid request for each row, a GET unless the row says otherwise, 5 seconds apart unless you set `--min-interval`. No redirect is followed, no payment and no signature is
sent, and nothing is fetched but the addresses in your list. The list and the result stay with you.

## What a row must answer

A row passes when the answer is a 402 and one of its offers has the row's `network`, `asset`, `payTo` and `amount`. It fails on:

- any other status, a 404 and a redirect among them. A 200 is named for what it is: answered without asking for payment;
- terms that no offer has. The result names which of the four differ;
- no answer.

An offer beside the advertised one changes nothing: a row asks whether its own terms are still offered. One answer the two commands can't read
alike: Node reads no answer whose headers are larger than 16 KB in all, and the npm command fails such a row and says so.

Each row of the result has its method and, when it was asked, `asked_at` in UTC and the status that came. No body is repeated,
neither the one that was sent nor the one that came.

Addresses that start with `0x` are compared without regard to case, all others exactly.

## What it does not see

A copy of your list on somebody else's site. When a directory still shows last month's price and your own list is right, this check passes: it asks your
server and reads your file, and it fetches no listing. Look at those copies yourself after you change a price.
