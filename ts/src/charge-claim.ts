// Whether a shop's answer tells the buyer that no money was taken. After a /settle that gave no answer that can be read nobody but the
// chain knows that, and a buyer who believes it pays a second time (R3 to R7 warn of it). "Not charged twice" and "not charged for
// sending it again" are the right advice and claim nothing about this payment.
const NOT = "(?:not|never|\\w+n['\u2019]t)", TAKEN = "(?:charged|debited|billed|taken|collected|captured|moved)";
const RIGHT_ADVICE = "(?![^,:]{0,48}\\b(?:twice|again|a second|more than once|separately|retry|retries|resend\\w*)\\b)(?!\\s+for\\s+(?!(?:this|that|it|your|the)\\b))";
const CLAIMS = [/"(?:was_?|is_?)?charged"\s*:\s*(?:false|"no")/i,
  new RegExp(`\\b${NOT}\\s+(?:(?:been|being|be|yet)\\s+)*(?:charged|debited|billed)\\b${RIGHT_ADVICE}`, "i"),
  new RegExp(`\\b(?:did|do|does|have|has|will)\\s*(?:not|n['\u2019]t)\\s+(?:yet\\s+)?(?:charged?|debit(?:ed)?|bill(?:ed)?)\\s+(?:you|your)\\b${RIGHT_ADVICE}`, "i"),
  new RegExp(`\\b(?:payment|money|funds?|usdc)\\s+(?:was|were|has|have|is)\\s*(?:not|n['\u2019]t)\\s+(?:yet\\s+|been\\s+)*${TAKEN}\\b${RIGHT_ADVICE}`, "i"),
  new RegExp(`\\b(?:nothing|nobody|no one|no (?:money|payment|funds?|charge|usdc))\\s+(?:was|were|has been|have been)\\s+(?:${TAKEN}|made)\\b(?!\\s+(?:from|to|out of)\\s+(?!you))`, "i"),
  /\b(?:nothing|no (?:money|funds?|usdc))\s+(?:has\s+)?left\s+your\b/i];
const DOUBTS = /\b(?:may|might|could|whether|if|unless|until|unknown|unclear|uncertain|possibly|perhaps)\b/i;
/** Whether an answer tells the buyer that no money was taken, sentence by sentence: one that says it is not known claims nothing. */
export function saysNotCharged(text: string): boolean {
  return text.slice(0, 20_000).split(/[.!?;\n]+/).some((s) => CLAIMS.some((c) => c.test(s)) && !DOUBTS.test(s));
}
