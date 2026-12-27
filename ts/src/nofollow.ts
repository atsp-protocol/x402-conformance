// No live request follows a redirect (XC-156). fetch follows a 3xx inside the call by default: the follow-up is not
// counted, not spaced, not recorded, can go to another origin, and for a paid probe it carries PAYMENT-SIGNATURE there.
// Every fetch in ts/src goes through fetchNoFollow, or names redirect: "manual" itself; tools/no_follow_guard.py checks
// it. With "manual", Node returns the 3xx itself (status, headers and Location), so the check grades the answer it got.

/** fetch with redirects not followed: a 3xx is returned to the caller as the answer, and nothing is sent to Location. */
// Typed as fetch itself, so it can stand wherever the global fetch is passed as a value (a default, an option).
export const fetchNoFollow: typeof fetch = (input, init = {}) => (recorder ?? send)(input, init);
// redirect comes last, so no caller's init can turn following back on.
const send: typeof fetch = (input, init = {}) => fetch(input, { ...init, redirect: "manual" });

/** In a request's init: true for a text that repeats a secret of that request, which probe --log then does not write (R43). fetch ignores it. */
export const NOT_WRITTEN = Symbol("not written");

/** The host as node:http wants it: a URL writes an IPv6 address in brackets, and with them it is looked up as a name and never found. */
export const hostOf = (u: URL) => u.hostname.replace(/^\[|\]$/g, "");

let recorder: typeof fetch | undefined;
/** probe --log: from now on every request that goes through fetchNoFollow goes through `wrap(send)`; undefined ends it. */
export function recordRequests(wrap: ((base: typeof fetch) => typeof fetch) | undefined): void { recorder = wrap?.(send); }

/** True for a redirect status the probe no longer follows. */
export const isRedirect = (status: number | null | undefined): boolean => !!status && status >= 300 && status < 400;

/** The detail a check adds when it met a 3xx: the status, the Location it was sent to, and why nothing went there. A 3xx
 * is never graded a failure for itself: a seller whose paid route redirects (http to https, a trailing slash) is told
 * where the route answered, and is not graded on a request the probe did not send (XC-156). */
export function redirectDetail(status: number, location: string | null | undefined): { redirect: Record<string, unknown> } {
  return { redirect: { status, location: location ?? null,
    reason: `the route answered ${status} to ${location ?? "(no Location)"}; the probe does not follow redirects` } };
}
