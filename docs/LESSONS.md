# What we got wrong, and what holds it now

Generated from [lessons.json](lessons.json) by `python3 tools/lessons.py`; do not edit.

Every fault of ours in a released check, example or text, and faults that were caught before a release where
the catch teaches something. An entry is never taken away. False alarms that others report have a register of
their own: [FALSE-POSITIVES.md](FALSE-POSITIVES.md). If you copied an example or followed a text that is named
here, look at its entry.

## L59: `tools/maintainer_run.py`

**What was wrong.** A maintainer run took an open port for a server that is up. Docker takes connections on a published port before the server in the container listens, so a sound package that needs more than about half a second to start was told that it had not passed.

- Who could lose: The maker of a sound package whose server starts slowly.
- In: in no package: our own maintainer runs, in this repository from 1.7.0 to 2.1.0
- Found on 2026-12-26 by a run of our own. The same test was red twice when the parts of the contract ran from cold clones beside each other. Two of us looked for the cause apart from each other and came to the same line.
- Mend: XC-166. Held by `tests/test_maintainer_run.py`: test_a_package_whose_server_starts_slowly_is_not_told_that_it_failed; `tests/test_maintainer_run.py`: test_nobody_takes_an_open_port_for_a_server_that_is_up

**The lesson.** The right way to wait stood in the same file, with the reason in its own words, and the other place was never asked. Ready is a server that answers, not a port that is open.

## L58: `ts/src/double.ts`, `ts/example/mcp-server.ts`, `ts/example/post-server.ts`, `ts/example/gap-server.ts`

**What was wrong.** A caller that hung up in the middle of its request ended the whole program: reading a request whose sender is gone throws, and nobody waited for that. A run in which a server died while it asked our stand-in could end without a report, and a shop copied from one of the three examples can be ended by any caller.

- Who could lose: Whoever copied one of the three examples, and whoever got no report of a run.
- In: 1.0.0 to 2.1.0 (our stand-in of the payment service); the examples mcp-server and post-server since 1.7.0, gap-server since 1.8.0
- Found on 2026-12-26 by a run of our own. One test of the last rehearsal was red once and right the next time. It wasn't run again until it was green: its code was read for whatever can end a program without a word.
- Mend: XC-590. Held by `ts/test/cut-off.test.ts`: a client of the user's own that hangs up in the middle leaves the checks of clients standing; `ts/test/cut-off.test.ts`: no program of ours reads a request without a thought for a caller that hangs up

**The lesson.** We had mended this in three files before and had not asked where else it stands. A mend is done when a search has gone over every place of its kind, and a test holds that none comes back.

## L57: `R15`, `R36`

**What was wrong.** R15, and R36 after it, asked every shop the question of one payment flow: no settlement before a failed answer. A shop on the flow `upfront` settles before its handler runs, as the specification has it, and was failed for it, however sound it was.

- Who could lose: The maker of a sound shop, who was sent to look for a fault that is none, or left a flow that was right for him.
- In: 1.5.0 to 2.1.0 (R15); R36 was in no release with it
- Found on 2026-12-25 by a run of our own. The code of the checks was read against the table of payment flows in the specification, and a stock shop was then run on both flows.
- Mend: XC-581. Held by `ts/test/upfront.test.ts`: the same stock shop on the authorization flow and on upfront: R36 is red on neither

**The lesson.** A rule that the specification gives for one flow is asked of that flow alone, and each check runs on a sound shop of every flow that it can meet.

## L56: `B1`, `ts/src/schemes.ts`

**What was wrong.** B1 paid with vouchers that nobody had signed, because our own stand-in never looks at a signature. A shop that checks vouchers itself, as the scheme allows, refused them and was called at fault.

- Who could lose: Whoever runs a careful shop and was told that it is wrong.
- In: 2.1.0 (every release since 1.7.0 has it)
- Found on 2026-12-25 by a run of our own. A new case needed a voucher that is sound but for one thing, and a shop on the stock scheme server was put before it as a control.
- Mend: XC-542. Held by `ts/test/schemes.test.ts`: B1 control: a shop on the stock scheme server serves each usual voucher once and refuses both other forms

**The lesson.** A control has to be a shop that nobody of us wrote: our own example trusts our own stand-in.

## L55: `probe --log`

**What was wrong.** The file that `probe --log` writes held the signed test payments and a sign-in in full. The text beside the option spoke of hidden values.

- Who could lose: Whoever used a key of their own in such a run and passed the file on.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-25 by a run of our own. The option was built for a second command, and its first file was read line by line.
- Mend: XC-474. Held by `ts/test/request-log.test.ts`: probe and client write one line for each request and no payment header's value

**The lesson.** A promise in a help text needs a test that looks for the very value in the very file.

## L54: `docs/FIXES.md`

**What was wrong.** We built a shop for each fix text that speaks of a settlement, doing the words of the page and nothing more. All twenty were wrong in a story in which money gets lost: the pages didn't say to write the payment down before /settle is asked, nor that a payment without a clear yes is not free.

- Who could lose: A shop that followed one text to the letter: goods given twice, or a second offer to a buyer who had paid.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-25 by a run of our own. A task of our own asked for twenty shops that know nothing but their text.
- Mend: XC-473. Held by `ts/test/fix-texts-run.test.ts`: each seller entry has a shop that does its words and is right in every story

**The lesson.** Advice is tested by doing it, and nothing else, and then looking for what goes wrong.

## L53: `ts/example/open-payments.ts`, `ts/example/hardened-server.ts`

**What was wrong.** Our shops told one Solana payment from another by the first signature, and that place is the payment service's and stands empty: every buyer had the same name, and the second was refused. The next rule took the whole transaction, and one byte written behind it made the same payment a new one. It is the signed message now, to its own end.

- Who could lose: A buyer who was refused, and a shop that could have delivered twice for one payment.
- In: none: found before it was released
- Found on 2026-12-25 by a run of our own. Two readers attacked the rule, each with one payment written in another way.
- Mend: XC-488. Held by `ts/test/examples-open-payment.test.ts`: the guard names an open payment, asks /settle once at a time, and gives the offer again to a buyer who was never charged

**The lesson.** What a thing is called must come from what was signed, and from all of it and nothing else.

## L52: `ts/example/payment-file.ts`

**What was wrong.** Two shops that started on one file at the same moment could both find the lock of a shop that had ended, and the second took away the new lock of the first. Both wrote, and lines of open payments that the first had written were gone. Eight shops in forty rounds showed nothing; fourteen shops in 330 rounds lost lines in fourteen of them.

- Who could lose: A buyer whose payment was open when the lines got lost: the shop would have asked for the money again.
- In: none: found before it was released
- Found on 2026-12-25 by a run of our own. A reader who had said yes let the race run longer than the builder had, and took the yes back.
- Mend: XC-487. Held by `ts/test/payment-file.test.ts`: one shop for each file: a living holder is waited for and then named, a dead or silent one is not

**The lesson.** A race that didn't show in a few rounds has not been ruled out: say how many rounds were run, and look for the order of steps that would show it.

## L51: `ts/example/open-payments.ts`

**What was wrong.** The guard that our examples share keeps a payment open after a lost answer. When the shop was started anew and the payment service then said 'insufficient_funds', the guard held the payment and handed that word on. A shop around it read the word as 'nobody was charged' and offered to be paid again.

- Who could lose: A buyer of a shop that copied the guard: a second payment, when the first one had emptied the purse.
- In: none: found before it was released
- Found on 2026-12-25 by a run of our own. The stories in which money gets lost were played for every example with the guard's file, and one row stayed wrong in five of them.
- Mend: XC-502. Held by `ts/test/examples-open-payment.test.ts`: the guard names an open payment, asks /settle once at a time, and gives the offer again to a buyer who was never charged

**The lesson.** Whoever keeps a decision for others hands on the decision, and not the word that would undo it.

## L50: `R18`

**What was wrong.** The new warning of R18 asked a shop once after a lost answer and read the header alone. A shop that names the payment once and makes a new offer to the next request passed without a word, and so did one that puts its offer in the body. Our list of open faults named the case, 'from the third request on', and called it closed.

- Who could lose: A buyer who paid, came back twice, and followed the second offer.
- In: none: found before it was released
- Found on 2026-12-25 by a run of our own. A signed task was read word by word against the code, and four made-up shops were run.
- Mend: XC-516. Held by `ts/test/pending.test.ts`: R18 warns of a new offer for a settled payment that the facilitator refuses at /verify, and fails nothing by it

**The lesson.** An open point is closed by a run of the very case it names, not by one that looks like it.

## L49: `.github/workflows/impl-matrix.yml`, `.github/workflows/compat-matrix.yml`

**What was wrong.** Our example servers got a file beside them that makes the address they are paid at, and it imports the package viem. Two workflows copy both files into a project of its own for each earlier SDK version, and that project never asked for viem. npm put it under another package, where the copy doesn't look, and the Express example stopped at its start. The workflows run at a release and once a week, so no pull request showed it.

- Who could lose: Whoever copies an example with that file into a project that has viem only through another package: the server doesn't start, and says which package is missing.
- In: none: found before it was released
- Found on 2026-12-25 by a run of our own. Before the release we ran the workflows that a release starts, and two of seven servers didn't start.
- Mend: XC-523. Held by `tests/test_example_pay_to.py`: test_a_workflow_that_copies_an_example_copies_its_pay_to_beside_it

**The lesson.** A file that is copied away takes the packages it imports with it, by name.

## L48: `.github/workflows/ci.yml`

**What was wrong.** Two new tests skip where two Python packages are missing, and the job that runs our signed tasks did not install them. The tasks allow no skip there, so the job would have failed on the release itself. Our own runs said so in one line, 'skipped=1', and we read past it.

- Who could lose: Nobody outside. The release would have stopped after it was signed.
- In: none: found before it was released
- Found on 2026-12-25 by a run of our own. A count of tests in a run of ours named one as skipped, and somebody asked which one.
- Mend: XC-411. Held by `tests/test_vv_shard.py`: test_a_shard_has_every_package_that_a_skip_asks_for

**The lesson.** A skipped test is read like a red one: by its name, and why.

## L47: `C15`

**What was wrong.** The check failed honest buyers' programs: whoever said in a way of their own that nothing was bought was taken for one that reports a purchase. Sixteen ways of saying it were tried, and each one failed.

- Who could lose: The maker of a sound program, told that it is not.
- In: none: found before it was released
- Found on 2026-12-24 by a second reader. A second reader brought honest programs that talk in many ways.
- Mend: XC-529. Held by `ts/test/client-said.test.ts`: C15 and C19: a client that says in plain words that it bought nothing passes; `ts/test/client-said.test.ts`: C15 and C19: a client that says it in a way of its own is not graded, and never fails

**The lesson.** Words can clear a program and never convict it. What can't be told is said to be so.

## L46: `R37`

**What was wrong.** The check took a server that never answered a forged payment for one that had refused it.

- Who could lose: A buyer or seller who trusts a pass that nobody earned.
- In: none: found before it was released
- Found on 2026-12-24 by a run of our own. A check of the same kind was built for paid tools, and its silent case was tried on this one.
- Mend: XC-526. Held by `ts/test/mcp-own-terms.test.ts`: X4 and R37: a payment on foreign terms that gets no answer is no refusal, so nothing is passed

**The lesson.** No answer is no refusal.

## L45: `docs/MATRIX.md`

**What was wrong.** The matrix called every hosted payment service out of reach until its first run, also one whose operator had given a test address and permission.

- Who could lose: The operator of such a service, told of it on a public page.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a second reader. The form of such an operator was read beside the row that our program made of it.
- Mend: XC-528. Held by `tests/test_matrix_rows.py`: test_a_named_testnet_address_with_the_operators_permission_is_testnet

**The lesson.** A rule about somebody is looked at again when what they may do has changed.

## L44: `R31`, `examples/fastapi/server.py`, `examples/flask/server.py`, `examples/go/main.go`, `examples/payment-record/fastapi/payment_record.py`

**What was wrong.** Shops that we publish to copy served a request that carries the same payment header twice, which our own check R31 fails. No page and no test said so.

- Who could lose: Whoever copied one of them: a program in front of the shop may read the other of the two headers.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a run of our own. A new check was tried on every shop we publish, with every check beside it.
- Mend: XC-526. Held by `tests/test_payment_record.py`: test_the_long_run_is_green_and_what_is_ungraded_is_listed; `tests/test_examples_open_payment.py`: test_every_folder_under_examples_is_started_here_or_named_with_its_reason

**The lesson.** What we give people to copy passes all of our own checks, and a test asks it.

## L43: `docs/USING.md`

**What was wrong.** The pause between two requests to somebody else's host was counted from the moment the first was sent. After a slow connection and then a fast one the two arrived closer together than the five seconds that we promise; one gap of 4.99 seconds was seen.

- Who could lose: A seller who let us ask at that pace. Nobody we know of was troubled by it.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a second reader. A run was rehearsed against a stand-in that wrote down when each request arrived.
- Mend: XC-528. Held by `tests/test_maintainer_facilitator.py`: test_a_slow_connection_and_a_fast_one_still_arrive_the_whole_interval_apart; `ts/test/pace.test.ts`: pace: a slow connection and a fast one still arrive the whole interval apart

**The lesson.** A promise about time is kept where the other side looks at its clock.

## L42: `R31`

**What was wrong.** The check judged the first 400 characters of an error, so a sound shop with a long error text failed; and it could not reach a shop at an IPv6 address, and failed that one too.

- Who could lose: A sound seller, told that it is not.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a second reader. Sound shops were built to differ from ours: a long text, another kind of address.
- Mend: XC-525. Held by `ts/test/duplicate-headers.test.ts`: R31 passes a refusal whose error stands behind a long text, and fails a server that breaks its answer off

**The lesson.** What a check could not reach or did not read to its end is not a failure of the shop.

## L41: `R31`, `R23`, `W1`

**What was wrong.** Checks that write their requests by hand spoke plain http to an https address: a test payment or a signed sign-in went out in the clear.

- Who could lose: Whoever ran them against a server of their own on the internet: what was signed could be read on the way.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a second reader. A new check of the same kind was read beside its elders.
- Mend: XC-525. Held by `ts/test/https-senders.test.ts`: an https address is asked by TLS, and nothing goes out in the clear

**The lesson.** Who leaves the library takes over its duties: the scheme, the certificate, the shape of an address.

## L40: `R40`, `R41`

**What was wrong.** Two new checks were handed over with tests of the files alone. Run through the command that people run, one passed a server that had stopped answering, and neither stood in the lists of what sends a payment.

- Who could lose: Whoever trusts a pass.
- In: never released
- Found on 2026-12-24 by a second reader. Each was tried through the program that runs it.
- Mend: XC-522. Held by `ts/test/again-elsewhere-builds.test.ts`: probe --extended runs R40 and R41 with the route's method and body and the counter of --executed; `ts/test/again-elsewhere.test.ts`: a server that gives no answer any more is not graded, and neither is a spelling without an answer

**The lesson.** Try a check through the program that will run it, not on its files alone.

## L39: `src/x402conf/parity/runner.py`

**What was wrong.** An environment whose installation broke off once was kept as good for ever, and each later run ended without its packages.

- Who could lose: Whoever ran the parity check once without a network.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a second reader. A test that had hung was read to its cause.
- Mend: XC-520. Held by `tests/test_parity.py`: test_a_venv_whose_install_failed_is_made_again

**The lesson.** Write the mark that says done last.

## L38: `examples/payment-record/express/payment-record.mjs`

**What was wrong.** The record refused to start while the shop before it was still ending, and it believed a process number that any other program can have after a restart of the machine. A shop that was killed in a container and made anew has another machine name, and was refused for up to ten seconds.

- Who could lose: A shop that stays closed after a crash.
- In: never released
- Found on 2026-12-24 by a run of our own. The same red as L37: the word was in our own file.
- Mend: XC-520. Held by `tests/test_payment_record.py`: test_a_shop_that_is_started_while_the_one_before_it_is_leaving_opens; `tests/test_payment_record.py`: test_a_number_that_another_program_has_now_holds_no_shop_back; `tests/test_payment_record.py`: test_a_shop_on_another_machine_holds_the_file_only_while_it_touches_its_lock

**The lesson.** A number names a process only while that process lives. Ask for a sign of life.

## L37: `R14`

**What was wrong.** The probe killed a server, waited for its shell, and started it again. The server itself was still leaving: the new one found the lock held and ended, and R14 failed a sound shop.

- Who could lose: A sound seller, told that a crash loses payments.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a run of our own. One red in a run that had been green all day was run again until it said its word: four of seven.
- Mend: XC-520. Held by `ts/test/delivery.test.ts`: the probe's kill is over when every process of the server is gone, not when its shell is

**The lesson.** A red that comes once is a red. Run it until it says why.

## L36: `ts/example/order-server.ts`, `ts/example/pending-server.ts`

**What was wrong.** Eight copies of one payment that came at once were asked of /settle eight times: the shop looked whether it knew the payment, waited for /verify, and wrote it down afterwards.

- Who could lose: The seller, where a payment service says yes more than once.
- In: never released
- Found on 2026-12-24 by a run of our own. The same stories, played against two shops that had been written for other checks.
- Mend: XC-460. Held by `ts/test/money-stories.test.ts`: every shop is right in every story, or fails the rows it declares and no other

**The lesson.** Look and reserve in one step, before anything is awaited. L13 was this very fault, in another file, on the same day: a lesson holds when a test asks every file for it.

## L35: `ts/example/retry-server.ts`, `ts/example/replica-server.ts`

**What was wrong.** The answer of /settle was lost, the buyer signed a new payment under the same payment identifier, and both were charged.

- Who could lose: The buyer: twice the price for one purchase. No chain stops it, since the two payments are different ones.
- In: never released in this form; the hole stood in 2.1.0 beside a wider one
- Found on 2026-12-24 by a run of our own. Every example shop was played through every story in which money gets lost, one that nobody had asked them among them.
- Mend: XC-460. Held by `ts/test/money-stories.test.ts`: every shop is right in every story, or fails the rows it declares and no other

**The lesson.** Two payments can be one purchase. The identifier says so: hold it from the first call of /settle, not from the first yes.

## L34: `action.yml`, `src/x402conf/cli.py`

**What was wrong.** On a pull request the Action updated the first comment that carried its marker, whoever had written it. The marker is public.

- Who could lose: Whoever reads the result: a stranger's comment could hold it, and its author could change it afterwards.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a second reader. The comment was played on a stand-in of the code host, with a stranger's comment there first.
- Mend: XC-520. Held by `tests/test_comment_is_ours.py`: test_a_marker_in_somebody_elses_comment_is_left_alone

**The lesson.** A public marker says what a thing is, not who made it.

## L33: `R20b`

**What was wrong.** The client check failed a buyer that sent the same payment again and was charged once, whenever the shop refused the second try with 409: the answer that our own fix page tells shops to give.

- Who could lose: A sound buyer, told that it is not.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a second reader. Our own shops were put in front of the check, one after the other.
- Mend: XC-520. Held by `ts/test/retry.test.ts`: R20b client: a buyer that sends the same payment again passes also where the shop refuses the second try

**The lesson.** Grade each side by what it did itself. Play a client check against each answer that we tell shops to give.

## L32: `action.yml`, `src/x402conf/cli.py`

**What was wrong.** The badge file said 'pass 1/1' for an address that answers 404: nothing had been graded.

- Who could lose: Whoever trusts the badge.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a second reader. The badge was made from reports of our own, one of them of an address that sells nothing.
- Mend: XC-483. Held by `tests/test_warnings_seen.py`: test_a_run_that_graded_nothing_gets_a_badge_file_that_says_so

**The lesson.** A badge says what was graded, or that nothing was.

## L31: `ts/src/cli.ts`, `src/x402conf/cli.py`

**What was wrong.** One failed check of warning severity ended the Node command with 1 and the Python command with 0.

- Who could lose: Whoever runs both: two words for one result.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a second reader. One report was read by every command, and the exit codes were laid side by side.
- Mend: XC-507. Held by `tests/test_fail_on_warning.py`: test_a_failed_warning_ends_with_0_and_is_called_a_warning_in_both_languages

**The lesson.** An exit code is part of the answer: hold it equal in both languages.

## L30: `P4`

**What was wrong.** P4 said nothing of an address that nobody can take money from when it was the burn address, or when the offer's scheme was not `exact`.

- Who could lose: A seller: every payment is lost.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a second reader. Offers to such addresses, in every scheme, were given to both languages.
- Mend: XC-506. Held by `ts/test/dead-pay-to.test.ts`: the list names the burn address and the incinerator, and nothing on a guess; `ts/test/dead-pay-to.test.ts`: every scheme that pays to the pay-to is warned of, and one we do not know is not

**The lesson.** A rule about where money goes holds for every scheme.

## L29: `R10`

**What was wrong.** R10 passed a receipt that the shop had written itself, about no settlement or another one.

- Who could lose: A buyer: a receipt for a payment that can't be found.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a second reader. A shop that writes the header by itself was played by hand.
- Mend: XC-505. Held by `ts/test/header-names-the-settlement.test.ts`: R10 fails a header that names another settlement or none, and passes the one that names this payment's

**The lesson.** Hold a receipt against the settlement it is about.

## L28: `P1`

**What was wrong.** The Python command passed P1 on an answer that broke off inside its head or its body; the Node command did not.

- Who could lose: A seller: a green line over an answer that clients can't read.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a run of our own. Odd answers were sent to both languages and the results compared.
- Mend: XC-504. Held by `tests/test_broken_first_answer.py`: test_an_answer_that_breaks_off_is_no_pass_of_p1

**The lesson.** Two programs for one check are run against the same odd cases.

## L27: `X1`, `X2`

**What was wrong.** X1 failed a sound paid tool that answers on an event stream and leaves the stream open, and X2 could not grade one, so a tool that serves without a settlement was not seen there.

- Who could lose: A maker of a sound tool: a false alarm. A seller of a faulty one: goods without payment.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a run of our own. A stand-in tool that keeps its stream open.
- Mend: XC-503. Held by `ts/test/mcp-transport.test.ts`: an answer on an event stream that stays open is the answer: a sound tool passes, one that serves without a settlement fails

**The lesson.** Read an answer when it has come, not when the line closes.

## L26: `ts/example/crash-server.ts`, `ts/example/replica-server.ts`, `ts/example/retry-server.ts`, `ts/example/hardened-server.ts`

**What was wrong.** A buyer who was never charged was told to sign a new payment and got no offer to sign; the model server held such a payment for good.

- Who could lose: A buyer without money at that moment: no way to pay later. A seller: a lost sale.
- In: never released in this form; the hole stood in the mend of L14, and in the model server of 2.1.0
- Found on 2026-12-24 by a run of our own. Seventeen stories in which money gets lost or doesn't move were played on every file.
- Mend: XC-502. Held by `ts/test/money-stories.test.ts`: every shop is right in every story, or fails the rows it declares and no other

**The lesson.** A test asks for what the buyer needs next, not only for the words.

## L25: `ts/example/pending-server.ts`

**What was wrong.** The sound build made a new offer when the answer of /settle was lost and the payment came again.

- Who could lose: A buyer of a shop that copied it: a second payment.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a second reader. The same program as in L24.
- Mend: XC-502. Held by `ts/test/pending.test.ts`: a payment whose settlement got no answer is never answered with a new offer, whatever /verify says of it later

**The lesson.** The control of a check is a shop too: ask it the questions of the others.

## L24: `ts/example/server.ts`, `ts/example/cache-server.ts`, `ts/example/head-server.ts`, `ts/example/open-payments.ts`, `examples/express/server.mjs`

**What was wrong.** When five examples were mended (L14), twenty-two more had the same fault, sixteen of our small shops and the six folders that people copy: each shows something else, and none was asked. The fix page sends readers to two of them by name.

- Who could lose: A buyer of a shop that copied one: a second payment.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a second reader. One program asked every example shop the same question. The list of five had been made by reading.
- Mend: XC-502. Held by `ts/test/examples-open-payment.test.ts`: after a lost answer of /settle no new offer comes for that payment, whatever /verify says of it; `tests/test_examples_open_payment.py`: test_every_folder_under_examples_is_started_here_or_named_with_its_reason

**The lesson.** Walk the folder. A list is how the rest was missed.

## L23: `docs/USING.md`

**What was wrong.** A command on our page starts a file that no release holds.

- Who could lose: A reader who copies the command.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a run of our own. A test that reads every page and looks for each program it starts.
- Mend: XC-500. Held by `tests/test_buyer_pages.py`: test_no_page_starts_a_buyers_program_that_is_not_there_without_saying_it_is_the_readers_own

**The lesson.** Every command on a page is run by a test, or says whose file it needs.

## L22: `docs/FIXES.md`

**What was wrong.** The page told a facilitator to record a payment at the first /verify and, one entry later, to record nothing there. Another entry named a Solana payment by its memo, which is no name.

- Who could lose: A maker who follows both texts and cannot.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a run of our own. The entries were held against each other and against our reference's code.
- Mend: XC-500. Held by `tests/test_fix_page_rules.py`: test_f10_and_f11_say_one_thing_and_our_reference_does_it; `tests/test_fix_page_rules.py`: test_r18_does_not_tell_a_seller_to_find_a_solana_payment_by_its_memo

**The lesson.** Hold advice against the program that is meant to follow it.

## L21: `P4`

**What was wrong.** 'All checks passed. Add the badge' stood under a warning that only the report's detail held, such as a pay-to address to which every payment is lost.

- Who could lose: A seller: its income.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a run of our own. A shop that asks to be paid at the zero address was run, and the screen read as a stranger reads it.
- Mend: XC-483. Held by `tests/test_warnings_seen.py`: test_no_badge_is_offered_while_a_warning_stands

**The lesson.** Read the last line of your own output as if you had read nothing else.

## L20: `src/x402conf/cli.py`, `ts/src/cli.ts`

**What was wrong.** A run that graded nothing ended with exit code 0.

- Who could lose: Whoever trusts a green run: it had looked at nothing.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a run of our own. Routes that answer 404 and 405 were given to every command.
- Mend: XC-461. Held by `tests/test_nothing_graded.py`: test_each_command_that_graded_nothing_ends_with_2_says_why_and_has_written_its_report

**The lesson.** No answer is no pass.

## L19: `F15`

**What was wrong.** F15 sent three broken bodies and passed a payment service that a fourth one ends.

- Who could lose: A payment service's users.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-23 by a run of our own. A test written without a look at our code.
- Mend: XC-476. Held by `tests/test_f15_bodies.py`: test_a_service_that_ends_on_one_of_the_four_bodies_fails_f15

**The lesson.** After each broken request, ask a sound question.

## L18: `R1`

**What was wrong.** R1 passed a shop that verifies a payment, serves, and never settles that payment.

- Who could lose: A seller: goods without payment behind a green line.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-23 by a run of our own. A run of our own against a shop that never settles.
- Mend: XC-484. Held by `ts/test/settles-this-payment.test.ts`: R1 fails a shop that never settles the payment it was sent

**The lesson.** Hold a settlement against the payment you sent, not against any payment.

## L17: `ts/example/record-server.ts`

**What was wrong.** One payment header that can't be read ended the example's process.

- Who could lose: A seller who copied it: one bad request closes the shop.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a second reader. A second reader sent junk.
- Mend: XC-501. Held by `ts/test/example-strangers.test.ts`: a payment header that can't be read gets a 402, and the record example goes on selling

**The lesson.** Read what strangers send inside a guard.

## L16: `ts/example/record-server.ts`, `ts/example/replica-server.ts`, `ts/example/retry-server.ts`, `ts/example/crash-server.ts`

**What was wrong.** A stored answer was handed to whoever named the payment, and a payment's name can be read on the chain.

- Who could lose: A buyer: a stranger takes what was paid for.
- In: never released
- Found on 2026-12-24 by a second reader. A second reader attacked the mend with the payer and the nonce alone.
- Mend: XC-501. Held by `ts/test/example-lost-answer.test.ts`: who knows only the payer and the nonce, which stand on the chain, gets nothing of a paid answer and settles nothing

**The lesson.** A name that everybody can read is no key.

## L15: `ts/example/crash-server.ts`, `ts/example/replica-server.ts`, `ts/example/retry-server.ts`

**What was wrong.** The mend of L13 gave a request's turn back when its connection closed. A buyer who gave up and sent again was charged twice all the same.

- Who could lose: A buyer who loses patience, which is the usual case.
- In: never released in this form; the hole stood in the first mend of L13
- Found on 2026-12-24 by a second reader. A second reader's question about a client that hangs up, before the mend was accepted.
- Mend: XC-501. Held by `ts/test/example-lost-answer.test.ts`: a buyer who hangs up while the payment is being verified and sends again with the same identifier is charged once

**The lesson.** Work ends when it is done, not when the listener has gone.

## L14: `ts/example/crash-server.ts`, `ts/example/record-server.ts`, `ts/example/replica-server.ts`, `ts/example/retry-server.ts`, `ts/example/mcp-server.ts`

**What was wrong.** Five examples made a new offer to a buyer whose payment may have moved. A note at their heads said they were no model for that case; a reader who copies a whole file copies the fault with the note.

- Who could lose: A buyer of a shop that copied one: a second payment.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a run of our own. The story of a lost answer was played on each file.
- Mend: XC-501. Held by `ts/test/lost-answer-texts.test.ts`: no example says NO MODEL FOR A LOST ANSWER, and the five keep a payment open

**The lesson.** Mend the example; a warning in it is no mend.

## L13: `ts/example/crash-server.ts`, `docs/FIXES.md`

**What was wrong.** The example that the fix page names under R14 looked into its record, waited for /verify and only then wrote. Two requests with one payment identifier, each with a payment of its own, were both settled.

- Who could lose: A buyer of a shop that copied it: charged twice for one purchase.
- In: 1.5.0 to 2.1.0 by run; 1.4.0 holds the file too and was not run
- Found on 2026-12-24 by a run of our own. The suite's own check R12 was asked of our own example. A test of ours had used that very build as its example of a racy shop, and nobody had drawn the conclusion.
- Mend: XC-501. Held by `ts/test/concurrency.test.ts`: crash-server.ts, the sound build: eight requests with one payment identifier at once are charged once, R12, five rounds; `ts/test/concurrency.test.ts`: the sound builds of the examples pass R16, R17, R18 and R35

**The lesson.** Run your whole suite against every file you tell people to copy.

## L12: `ts/test/probe-post.test.ts`

**What was wrong.** A test file started its runs while it was being loaded, so every criterion that loads all files and filters by name went red.

- Who could lose: Nobody outside: 48 of our own criteria were red for one cause.
- In: never released
- Found on 2026-12-24 by a gate. The criteria were run by their own commands and not by our shorter ones.
- Mend: XC-434. Held by `ts/test/probe-post.test.ts`: probe with a method and a body grades a route that takes POST alone

**The lesson.** Run a criterion by the words it is written in.

## L11: `docs/site/llms.txt`

**What was wrong.** A criterion that forbids asking for a star also refused the words 'Start here': its pattern was wider than its sentence.

- Who could lose: Nobody.
- In: never released
- Found on 2026-12-24 by a gate. The criterion's own command went red on a sound page.
- Mend: XC-268. Held by `tests/test_agent_surface.py`: test_start_here_and_the_option_start_pass_the_criterions_own_command

**The lesson.** Try a pattern on the innocent words beside the ones it is meant for.

## L10: `docs/MATRIX.md`

**What was wrong.** Taking a deprecated check out of the counts moved the numbers of projects that had changed nothing.

- Who could lose: A listed project: a row that says something else overnight.
- In: never released
- Found on 2026-12-24 by a run of our own. The rows were built before and after, and compared.
- Mend: XC-451. Held by `tests/test_listed_rows.py`: test_no_listed_rows_total_moves_because_a_check_was_deprecated

**The lesson.** What stands beside somebody's name changes only when they or their run change.

## L9: `buyer_facts`

**What was wrong.** A report of the coming release left out a member that the schema of the last one requires, so a program built for the old form would have refused it.

- Who could lose: A program that reads our reports.
- In: never released
- Found on 2026-12-24 by a gate. The gate that holds each schema file against its form at the last release.
- Mend: XC-451. Held by `tests/test_buyer_facts.py`: test_r15_is_named_still_for_an_older_reader_and_decides_no_state

**The lesson.** Hold a new report against the old schema, and an old report against the new one.

## L8: `R16`, `R17`

**What was wrong.** A route that takes POST alone was called incomplete, because two checks that need a GET said they could not be graded.

- Who could lose: A seller: doubt about a sound shop.
- In: never released
- Found on 2026-12-24 by a run of our own. The whole suite was run against a POST route by GET and by POST, and the two were compared.
- Mend: XC-497. Held by `ts/test/probe-post.test.ts`: a POST route that refuses GET: R16 and R17 do not apply, and the run is as complete as by GET

**The lesson.** 'Does not apply' and 'could not be graded' are two answers.

## L7: `R35`, `R12`

**What was wrong.** The copies of a payment met inside a shop only by chance, so a shop that settles one payment twice passed some runs.

- Who could lose: A buyer: a fault that a pass had called absent.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-23 by a run of our own. The same shop was run many times; the verdict changed.
- Mend: XC-467. Held by `ts/test/same-payment-hold.test.ts`: the racy shop fails fifty times of fifty and the sound one never

**The lesson.** A check for a race has to make the race happen.

## L6: `C11`

**What was wrong.** C11 counted requests that carry a payment and called them payments: a buyer who sent one signed payment three times was told that it had paid three times.

- Who could lose: A buyer's maker: a sound program gets a warning.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a run of our own. A buyer that follows our own advice on lost answers was run through the check.
- Mend: XC-495. Held by `ts/test/client-repeat.test.ts`: C11: a buyer that sends one signed payment again is not counted as paying again

**The lesson.** Count the thing you name.

## L5: `R18`

**What was wrong.** R18 failed a shop that answers 409 and names the payment when /settle says `duplicate_settlement`. That answer is right for a shop that can't look the transfer up. Somebody outside changed a live shop until our line was green, into the fault of L1.

- Who could lose: A seller: a sound shop was changed into one that can serve for nothing.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-23 by a report from outside. Their own account of what they had changed.
- Mend: XC-458. Held by `ts/test/duplicate-word.test.ts`: R18 passes a shop that names the payment on duplicate and says that the buyer has nothing yet

**The lesson.** A false alarm is advice: people mend what a check says is broken.

## L4: `ts/example/hardened-server.ts`

**What was wrong.** The model server keeps its record in memory. After a restart it makes a new offer to a buyer who has paid, and its text claimed a 409.

- Who could lose: A buyer of a shop that copied the file: a second payment.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a run of our own. The first run of stories in which money gets lost started the shop anew. No test had, and our stand-in could not say 'used' at /verify.
- Mend: XC-496. Held by `ts/test/duplicate-word.test.ts`: after a restart the model server with its file makes no new offer in any words of the service, and without one only its end note's

**The lesson.** A sentence about what a file does is a test that does it, or it is a wish.

## L3: `R3`, `R9`, `R12`, `R20d`, `R27`, `X2`, `docs/FIXES.md`

**What was wrong.** Six fix texts left out that a buyer may have paid when /settle gave no answer. Whoever followed them to the letter made a new offer there.

- Who could lose: A buyer: a second payment for one purchase.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a run of our own. Every entry of the page was read against one question: may the money have moved? A small stand-in shop then showed two payments for each of the six.
- Mend: XC-458. Held by `ts/test/lost-answer-texts.test.ts`: XC-458: each fix text that speaks of an answer /settle didn't give says to make no fresh offer, and points to R18; `ts/test/lost-answer-texts.test.ts`: XC-458: after a lost answer the old words made an honest buyer pay twice, and the words of today don't

**The lesson.** Run your advice as code before you give it.

## L2: `ts/example/hardened-server.ts`

**What was wrong.** Our look-up on the chain took any transfer in a transaction as proof, so one transfer could count for two payments.

- Who could lose: A seller: two sales for one payment.
- In: never released
- Found on 2026-12-24 by a second reader. Our own file was read once more before it went out, then made-up cases were run; a second reader's nonces showed 125 of 798 unpaid ones called paid. Our other example had the right rule already.
- Mend: XC-458. Held by `ts/test/duplicate-word.test.ts`: XC-458: one transfer pays for one nonce, also when a transaction uses two

**The lesson.** 'In the same transaction' is no proof of 'for this payment', and two files that do one job are run against the same cases.

## L1: `R18`, `docs/FIXES.md`

**What was wrong.** The fix text told a shop to serve when /settle answers `duplicate_settlement`. The word says that a payment was seen before, not that it was paid.

- Who could lose: A seller: goods for a payment that never moved.
- In: 2.1.0 (the releases before it were not looked at)
- Found on 2026-12-24 by a run of our own. A shop written from the texts alone, without a look at our code, served for nothing. Our checks were green, since our stand-in says the word only after a real settlement.
- Mend: XC-458. Held by `ts/test/duplicate-word.test.ts`: a duplicate without a transfer to us is never served, and the payment is named

**The lesson.** Ask of every word a service sends what it knows when it says it. The proof is the transfer.
