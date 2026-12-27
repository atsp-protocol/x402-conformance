// What R0 says of a shop that answered with a price and with no offer the probe can pay: the networks it saw, and the one line that makes
// a copy of the shop testable. A network's name is a server's text: one the suite knows is named, any other is counted.
import { BASE_SEPOLIA, DEVNET, LISTED_NETWORKS, NETWORKS } from "./double.js";

const known = (n: unknown): n is string => typeof n === "string" && (([...NETWORKS, ...LISTED_NETWORKS] as string[]).includes(n) || /^eip155:[0-9]{1,12}$/.test(n));

/** `offered`: the network of each offer, as it came. `asked`: the network of --network, when one was named. */
export function offersNoTestNetwork(offered: readonly unknown[], asked?: string): string {
  const all = [...new Set(offered)], named = all.filter(known), rest = all.length - named.length;
  const shown = named.slice(0, 8), more = [...(named.length > shown.length ? [`${named.length - shown.length} more`] : []),
    ...(rest ? [`${rest}${named.length ? " more" : ""} that the suite doesn't know by name`] : [])];
  const saw = [...(shown.length ? [shown.join(", ")] : []), ...more].join(" and ") || "no network at all";
  const network = asked ?? (named.length > 0 && named.every((n) => n.startsWith("solana:")) ? DEVNET : BASE_SEPOLIA);
  return `this server offers no exact payment on ${asked ? `${network}, the network of --network` : "a network the probe can grade"}; nothing was tested. Offer ${asked ?? `${DEVNET} or ${BASE_SEPOLIA}`} on a test build of the route. `
    + `It offers ${saw} now. `
    + `Add one line to its offers in a copy of your shop, beside the others: { scheme: "exact", price: "$0.001", network: "${network}", payTo: "<YOUR_TEST_ADDRESS>" }. `
    + `If the shop registers each network by itself, register this one too. The suite pays on test networks alone`;
}
