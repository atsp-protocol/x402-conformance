// No live request follows a redirect (XC-156). fetch follows a 3xx inside the call by default: the follow-up is not
// counted, not spaced, not recorded, can go to another origin, and for a paid probe it carries PAYMENT-SIGNATURE there.
// Every fetch in ts/src goes through fetchNoFollow, or names redirect: "manual" itself; tools/no_follow_guard.py checks
// it. With "manual", Node returns the 3xx itself (status, headers and Location), so the check grades the answer it got.

/** fetch with redirects not followed: a 3xx is returned to the caller as the answer, and nothing is sent to Location. */
// Typed as fetch itself, so it can stand wherever the global fetch is passed as a value (a default, an option).
export const fetchNoFollow: typeof fetch = (input, init = {}) =>
  // redirect comes last, so no caller's init can turn following back on.
  fetch(input, { ...init, redirect: "manual" });

/** True for a redirect status the probe no longer follows. */
export const isRedirect = (status: number | null | undefined): boolean => !!status && status >= 300 && status < 400;

/** The detail a check adds when it met a 3xx: the status, the Location it was sent to, and why nothing went there. A 3xx
 * is never graded a failure for itself: a seller whose paid route redirects (http to https, a trailing slash) is told
 * where the route answered, and is not graded on a request the probe did not send (XC-156). */
export function redirectDetail(status: number, location: string | null | undefined): { redirect: Record<string, unknown> } {
  return { redirect: { status, location: location ?? null,
    reason: `the route answered ${status} to ${location ?? "(no Location)"}; the probe does not follow redirects` } };
}
