// XC-353: the EIP-712 signing name and version of the token contracts the suite knows, for P15. The same rows as
// src/x402conf/token_domains.py (tests/test_token_domain.py holds the two files to each other). Every row was read
// from the contract itself: name(), version() and DOMAIN_SEPARATOR() at the block it names, on the day it names; the
// separator recorded is the one those four values hash to. A token that is not here is not graded.
export interface TokenDomain { network: string; asset: string; name: string; version: string; block: number; read: string; separator: string }

export const TOKEN_DOMAINS: TokenDomain[] = [
 {"network": "eip155:8453", "asset": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913", "name": "USD Coin", "version": "2", "block": 73720518, "read": "2026-12-22", "separator": "0x02fa7265e7c5d81118673727957699e4d68f74cd74b7db77da710fe8a2c7834f"},
 {"network": "eip155:84532", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "name": "USDC", "version": "2", "block": 75063060, "read": "2026-12-22", "separator": "0x71f17a3b2ff373b803d70a5a07c046c1a2bc8e89c09ef722fcb047abe94c9818"},
 {"network": "eip155:1", "asset": "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48", "name": "USD Coin", "version": "2", "block": 26685271, "read": "2026-12-22", "separator": "0x06c37168a7db5138defc7866392bb87a741f9b3d104deb5094588ce041cae335"},
 {"network": "eip155:11155111", "asset": "0x1c7D4B196Cb0C7B01d743Fbc6116a902379C7238", "name": "USDC", "version": "2", "block": 12389037, "read": "2026-12-22", "separator": "0xb90e5057db141a932946e64d09ccb7ffc9b00bd79fec26f698d29af0c83320a6"},
 {"network": "eip155:10", "asset": "0x0b2C639c533813f4Aa9D7837CAf62653d097Ff85", "name": "USD Coin", "version": "2", "block": 161167855, "read": "2026-12-22", "separator": "0x26d9c34bb1a1c312f69c53b2d93b8be20faafba63af2438c6811713c9b1f933f"},
 {"network": "eip155:11155420", "asset": "0x5fd84259d66Cd46123540766Be93DFE6D43130D7", "name": "USDC", "version": "2", "block": 53065974, "read": "2026-12-22", "separator": "0x09d038a3e46040fc37eb01174dbbcdb7981fbd8eafd9e1a857b1c67805dfb29e"},
 {"network": "eip155:42161", "asset": "0xaf88d065e77c8cC2239327C5EDb3A432268e5831", "name": "USD Coin", "version": "2", "block": 535636472, "read": "2026-12-22", "separator": "0x08d11903f8419e68b1b8721bcbe2e9fc68569122a77ef18c216f10b3b5112c78"},
 {"network": "eip155:421614", "asset": "0x75faf114eafb1BDbe2F0316DF893fd58CE46AA4d", "name": "USD Coin", "version": "2", "block": 339899116, "read": "2026-12-22", "separator": "0x85944e1292d007732838d6eadfa67589b78ffcededbd4df60488d0af251308bb"},
 {"network": "eip155:137", "asset": "0x3c499c542cEF5E3811e1192ce70d8cC03d5c3359", "name": "USD Coin", "version": "2", "block": 99485973, "read": "2026-12-22", "separator": "0xcaa2ce1a5703ccbe253a34eb3166df60a705c561b44b192061e28f2a985be2ca"},
 {"network": "eip155:80002", "asset": "0x41E94Eb019C0762f9Bfcf9Fb1E58725BfB0e7582", "name": "USDC", "version": "2", "block": 56111905, "read": "2026-12-22", "separator": "0x5cddc98319864e897e4469bd1d13c2288c677047b54b8cca12bd342adb6be9eb"},
 {"network": "eip155:43114", "asset": "0xB97EF9Ef8734C71904D8002F8b6Bc66Dd9c48a6E", "name": "USD Coin", "version": "2", "block": 103788740, "read": "2026-12-22", "separator": "0xbbea200329a938bc3438984a49cb0732e66d66d7bd59c127abacc1710e77f7b3"},
 {"network": "eip155:43113", "asset": "0x5425890298aed601595a70AB815c96711a31Bc65", "name": "USD Coin", "version": "2", "block": 63068772, "read": "2026-12-22", "separator": "0xfe9fa105a0e9629446730e544caa6b8d05d8d4fc93451750dc50e2ddd6d374b3"}
];

const BY_TOKEN = new Map(TOKEN_DOMAINS.map((r) => [`${r.network} ${r.asset.toLowerCase()}`, r]));

/** The recorded row of a token on a network, or null when the table does not hold it. An EVM address means the same
 * in any letter case. domain_of in token_domains.py is the same. */
export function domainOf(network: unknown, asset: unknown): TokenDomain | null {
  if (typeof network !== "string" || typeof asset !== "string") return null;
  return BY_TOKEN.get(`${network} ${asset.toLowerCase()}`) ?? null;
}
