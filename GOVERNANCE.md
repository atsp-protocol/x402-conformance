# Governance

This is how I run x402-conformance. It states my position. A comment or a roadmap date is not a commitment. Binding work is a signed Proofline task.

## Maintainers

I maintain this repository: Ryan Gillespie, Optitransfer (GitHub: `mgillr`). I review proposals, and I merge to `main`.

Someone becomes a maintainer only when I say so in a signed decision and they are named in this section.

## Decisions

Proposals belong in issues and in Discussions. Work is binding only as a Proofline task signed by the owner key. I am the only person who signs with that key.

## Adding or changing a check

A check is admitted only when it meets the bar in [docs/ROADMAP.md](docs/ROADMAP.md#how-i-decide-what-goes-in) ("How I decide what goes in"). That bar applies to every proposal. [docs/CHECK-ADMISSION.md](docs/CHECK-ADMISSION.md) names the six parts a new check needs, and CI refuses one that lacks a part.

## Outside reviews

Anybody who is not a maintainer named above can review how a check reads the specification. You don't need to ask first.

1. Pick a check in [docs/COVERAGE.md](docs/COVERAGE.md) and read its row, its text in [docs/SPEC.md](docs/SPEC.md) and its tests at one commit.
2. Open a pull request from your own GitHub account with one file, `reviews/<check id>/<your login>.json`. Once it is open, put its number into the file. The members and the three verdicts are at the top of [tools/reviews.py](tools/reviews.py). Write your login as GitHub spells it. Don't touch `reviews/pulls.json`: I write it from what GitHub says before I merge, and until then the check on your pull request is red.
3. I don't edit a review and I don't choose by its verdict. I refuse one that breaks the rules in that file, and I say which.

You may agree, disagree and say why, or agree with the behaviour and not with the check's class. A disagreement stays public, with a row in [docs/FALSE-POSITIVES.md](docs/FALSE-POSITIVES.md#disagreements-from-outside-reviews). [docs/REVIEWS.md](docs/REVIEWS.md) lists every review and says how many checks have one. A review is unpaid, and it is no endorsement of this project.

## Check ids

An id is never reused and never removed. A change of meaning gets a new id. A deprecated id stays in [docs/check-ids.json](docs/check-ids.json) with its original property text, and the deprecation is listed in [CHANGELOG.md](CHANGELOG.md).

`python3 tools/check_ids.py --since v1.6.0` writes the `ids` list from the catalogue and keeps every other top-level key in the file. `python3 tools/check_ids.py --check --since v1.6.0` fails when the registry is stale, when an id published at v1.6.0 is missing, or when that id's property changed without a deprecation entry.

## Neutrality

No implementation is treated differently. The suite you run yourself or in your CI is free. The hosted service can sell one full run for test money on test networks, and paying for it changes no result. A pass is never sold. The same disclosure rules apply to everyone.

A listing, a matrix row, a badge, a stamp and a pass cost nothing, now and later, and nobody can pay for one. The hosted service can sell a run. It grades the same checks as the free run you can start yourself and gives the same result, it costs the same whether you pass or fail, and anybody can buy it for any address they may test. Paying for it changes no listing, no stamp and no result, and what decides those reads nothing about payments.

The external run and the self-hosted run are two ways to execute the checks. Neither is a paid tier.

## Conflicts of interest

I am the licensor: Ryan Gillespie. Optitransfer is my company. I publish the results in the open. I do not sell them, and I do not take payment for a pass.

## Disclosure

Security reports follow [SECURITY.md](SECURITY.md). Those rules apply to every report, whoever sends it. What I publish about somebody who gave me their code under a written agreement stands there as well: nothing about its faults without their written yes ([the paragraph](SECURITY.md#your-own-code-given-to-me-under-an-agreement)).

## Stewardship

I would move this project to a neutral home only by a signed decision. The licence would stay Apache-2.0, the check-id registry would come with it, and no implementation would be preferred as a condition of the move. I have not decided to move it.
