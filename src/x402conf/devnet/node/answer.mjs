/** An answer holds the specification's codes. What else there is to say goes to this program's own log. */
const CODE = /^[a-z0-9_]{1,80}$/;
export function answer({ invalidMessage, errorMessage, ...said }) {
  if (invalidMessage ?? errorMessage) console.error(String(invalidMessage ?? errorMessage));
  for (const [k, other] of [["invalidReason", "invalid_payload"], ["errorReason", "unexpected_settle_error"]]) {
    if (said[k] !== undefined && !CODE.test(String(said[k]))) { console.error(String(said[k])); said[k] = other; }
  }
  return said;
}
