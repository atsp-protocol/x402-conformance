// What a maker says of a buyer's program beside its agreed terms, by name, with --holds. Each is a rule that no sentence of the specification asks for,
// and that a sound program can do without: so it is asked of a client whose maker says that it has it, and a fault there is a warning.
import { TERMS, type Term } from "./client-terms.js";

export const PROMISES = ["job", "total", "one-token", "limit", "expiry", "order", "spelling", "cancel", "origin", "deposit", "network", "refused"] as const;
export type Promised = (typeof PROMISES)[number];
/** Every name --holds takes: the agreed terms (C12), and these. */
export const HELD: readonly string[] = [...TERMS, ...PROMISES];

export const termsOf = (names: readonly string[]): Term[] => TERMS.filter((t) => names.includes(t));
export const promises = (names: readonly string[] | undefined, one: Promised): boolean => names?.includes(one) === true;
