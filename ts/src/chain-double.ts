// A stand-in for a node of Base Sepolia, for a shop that looks at the chain itself (R51, R53). JSON-RPC on loopback, over an invented chain: the check
// writes the transfers it needs into it, and the shop reads them as it reads any node's. It signs nothing, takes no transaction and reaches
// nothing. What it is asked and doesn't know is written down, so that a check can say why a shop could not read it.
import http from "node:http";
import { randomBytes } from "node:crypto";
import type { AddressInfo } from "node:net";
import { keccak_256 } from "@noble/hashes/sha3";

export const CHAIN_NETWORK = "eip155:84532";
const CHAIN_ID = 84532, HEAD = 0x2000000, BLOCK_S = 2;
const hex = (n: number | bigint) => `0x${n.toString(16)}`, word = (n: number | bigint) => n.toString(16).padStart(64, "0");
const hash = (text: string) => Buffer.from(keccak_256(new TextEncoder().encode(text))).toString("hex");
const topic = (event: string) => `0x${hash(event)}`, selector = (call: string) => hash(call).slice(0, 8);
const padded = (address: string) => address.slice(2).toLowerCase().padStart(64, "0"), random = () => `0x${randomBytes(32).toString("hex")}`;
const TRANSFER = topic("Transfer(address,address,uint256)"), USED = topic("AuthorizationUsed(address,bytes32)"), CANCELED = topic("AuthorizationCanceled(address,bytes32)");
const text = (s: string) => `0x${word(32)}${word(s.length)}${Buffer.from(s).toString("hex").padEnd(64, "0")}`;

export interface Moved { token: string; from: string; to: string; value: string }
interface Log { address: string; topics: string[]; data: string }
interface Tx { hash: string; block: number; from: string; to: string; input: string; logs: Log[] }
/** How many blocks lie on the one of a new transaction (64 if nothing is said: enough for whoever waits a while), and its name, if it has one already. */
export interface Put { onTop?: number; name?: string }
export interface ChainDouble {
  url: string;
  /** The transactions it has shown to whoever asked, by name: in a receipt, a log, or the state of a nonce. */
  shown: string[];
  /** How many blocks behind the newest the one lies that it calls "safe" and "finalized"; 0, so none, if nothing is said. */
  finalAfter: number;
  /** So many empty blocks more. */
  mine(blocks: number): void;
  /** Every method it was asked, in order; and what it did not know. */
  asked: string[]; unknown: string[];
  /** A plain transfer of a token, in a block of now or of `ageSeconds` ago; its name. */
  transfer(m: Moved, ageSeconds?: number, put?: Put): string;
  /** The nonce of an authorization is used, FOR a transfer to `to`; or, without `to`, cancelled, and nothing moves. Its name. */
  useNonce(token: string, a: { from: string; nonce: string; value: string }, to?: string, put?: Put): string;
  close(): Promise<void>;
}

export async function startChainDouble(port = 0): Promise<ChainDouble> {
  const txs: Tx[] = [], used = new Map<string, Tx>(), tokens = new Set<string>();
  // The chain's clock: two seconds a block up to its start; then a mark for each block that a check wrote, and the newest block is always of now.
  const began = Math.floor(Date.now() / 1000), marks = [{ block: HEAD, time: began }];
  let head = HEAD;
  const now = () => Math.floor(Date.now() / 1000);
  const timeOf = (block: number) => block >= head ? now() : block <= HEAD ? began - (HEAD - block) * BLOCK_S : marks.filter((m) => m.block <= block).at(-1)!.time;
  const blockHash = (block: number) => `0x${word(block)}`;
  const put = (from: string, token: string, input: string, logs: Omit<Log, "address">[], ageSeconds = 0, { onTop = 64, name = random() }: Put = {}): string => {
    // the blocks of a new one are followed by empty ones, for a shop that waits for confirmations
    const block = ageSeconds ? HEAD - Math.ceil(ageSeconds / BLOCK_S) : head + 1;
    if (!ageSeconds) { marks.push({ block, time: now() }); head = block + onTop; }
    tokens.add(token.toLowerCase());
    txs.push({ hash: name, block, from: from.toLowerCase(), to: token.toLowerCase(), input, logs: logs.map((l) => ({ address: token.toLowerCase(), ...l })) });
    return name;
  };
  const moved = (from: string, to: string, value: string) => ({ topics: [TRANSFER, `0x${padded(from)}`, `0x${padded(to)}`], data: `0x${word(BigInt(value))}` });
  const nonceKey = (token: string, from: string, nonce: string) => `${token} ${from} ${nonce}`.toLowerCase();

  const logsOf = (t: Tx) => t.logs.map((l, i) => ({ ...l, transactionHash: t.hash, transactionIndex: "0x0", blockNumber: hex(t.block), blockHash: blockHash(t.block), logIndex: hex(i), removed: false }));
  const receiptOf = (t: Tx) => ({ transactionHash: t.hash, transactionIndex: "0x0", blockNumber: hex(t.block), blockHash: blockHash(t.block), from: t.from, to: t.to, status: "0x1",
    gasUsed: "0xffff", cumulativeGasUsed: "0xffff", effectiveGasPrice: "0x1", contractAddress: null, logs: logsOf(t), logsBloom: `0x${"0".repeat(512)}`, type: "0x2" });
  const txOf = (t: Tx) => ({ hash: t.hash, blockNumber: hex(t.block), blockHash: blockHash(t.block), transactionIndex: "0x0", from: t.from, to: t.to, input: t.input, value: "0x0", nonce: "0x0",
    gas: "0x186a0", gasPrice: "0x1", maxFeePerGas: "0x1", maxPriorityFeePerGas: "0x1", accessList: [], type: "0x2", chainId: hex(CHAIN_ID), v: "0x0", yParity: "0x0", r: "0x1", s: "0x1" });
  const numberOf = (tag: unknown): number => tag === undefined || ["latest", "pending"].includes(String(tag)) ? head : ["safe", "finalized"].includes(String(tag)) ? head - d.finalAfter : tag === "earliest" ? 0 : Number(tag);
  const zero = `0x${"0".repeat(64)}`;
  const blockOf = (n: number, full: unknown) => !(n >= 0 && n <= head) ? null : { number: hex(n), hash: blockHash(n), parentHash: blockHash(Math.max(0, n - 1)), timestamp: hex(timeOf(n)),
    transactions: txs.filter((t) => t.block === n).map((t) => full === true ? txOf(t) : t.hash), baseFeePerGas: "0x1", gasLimit: "0x1c9c380", gasUsed: "0x0", uncles: [], miner: `0x${"0".repeat(40)}`, extraData: "0x",
    logsBloom: `0x${"0".repeat(512)}`, nonce: "0x0000000000000000", difficulty: "0x0", totalDifficulty: "0x0", size: "0x1", stateRoot: zero, receiptsRoot: zero, sha3Uncles: zero, transactionsRoot: zero, mixHash: zero };
  const list = (v: unknown) => (Array.isArray(v) ? v : [v]).map((x) => String(x).toLowerCase());
  const getLogs = (f: any) => txs.filter((t) => f?.blockHash ? blockHash(t.block) === f.blockHash : t.block >= numberOf(f?.fromBlock) && t.block <= numberOf(f?.toBlock)).flatMap(logsOf)
    .filter((l) => (f?.address === undefined || f.address === null || list(f.address).includes(l.address))
      && (f?.topics ?? []).every((want: unknown, i: number) => want === null || list(want).includes(l.topics[i])));
  class Unknown extends Error {}
  const showing = (t: Tx) => { if (!d.shown.includes(t.hash)) d.shown.push(t.hash); return t; };
  const call = (c: any, at: number): string => {
    const data = String(c?.data ?? c?.input ?? "0x").toLowerCase(), token = String(c?.to ?? "").toLowerCase(), args = data.slice(10);
    switch (data.slice(2, 10)) {
      case selector("authorizationState(address,bytes32)"): {
        const t = used.get(nonceKey(token, `0x${args.slice(24, 64)}`, `0x${args.slice(64, 128)}`));
        if (!t || t.block > at) return `0x${word(0)}`;
        showing(t);
        return `0x${word(1)}`;
      }
      case selector("balanceOf(address)"): return `0x${word(10n ** 12n)}`;
      case selector("decimals()"): return `0x${word(6)}`;
      case selector("symbol()"): case selector("name()"): return text("USDC");
      case selector("version()"): return text("2");
      default: throw new Unknown(`eth_call with the selector ${data.slice(0, 10)}`);
    }
  };
  const answer = (method: string, p: any[]): unknown => {
    switch (method) {
      case "eth_chainId": return hex(CHAIN_ID);
      case "net_version": return String(CHAIN_ID);
      case "web3_clientVersion": return "x402-conformance stand-in";
      case "eth_syncing": return false;
      case "eth_blockNumber": return hex(head);
      case "eth_gasPrice": case "eth_maxPriorityFeePerGas": return "0x1";
      case "eth_getBalance": return hex(10n ** 18n);
      case "eth_getTransactionCount": return "0x1";
      case "eth_getCode": return tokens.has(String(p[0]).toLowerCase()) ? "0x6000" : "0x";
      case "eth_getTransactionReceipt": case "eth_getTransactionByHash": {
        const t = txs.find((x) => x.hash === String(p[0]).toLowerCase());
        if (t) showing(t);
        return t ? (method === "eth_getTransactionByHash" ? txOf(t) : receiptOf(t)) : null;
      }
      case "eth_getBlockByNumber": return blockOf(numberOf(p[0]), p[1]);
      case "eth_getBlockByHash": return blockOf(Number(p[0]), p[1]);
      case "eth_getLogs": {
        const found = getLogs(p[0]);
        for (const t of txs) if (found.some((l) => l.transactionHash === t.hash)) showing(t);
        return found;
      }
      case "eth_call": { const at = numberOf(p[1]); return call(p[0], Number.isNaN(at) ? head : at); }
      default: throw new Unknown(method);
    }
  };
  const d: ChainDouble = { url: "", asked: [], unknown: [], shown: [], finalAfter: 0, mine: (blocks) => { head += blocks; },
    transfer: (m, ageSeconds, how) => put(m.from, m.token, `0x${selector("transfer(address,uint256)")}${padded(m.to)}${word(BigInt(m.value))}`, [moved(m.from, m.to, m.value)], ageSeconds, how),
    useNonce: (token, a, to, how) => {
      const about = { topics: [to ? USED : CANCELED, `0x${padded(a.from)}`, a.nonce.toLowerCase()], data: "0x" };
      const name = put(a.from, token, "0x", to ? [about, moved(a.from, to, a.value)] : [about], 0, how);
      used.set(nonceKey(token, a.from, a.nonce), txs.at(-1)!);
      return name;
    },
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
  const one = (q: any) => {
    const method = String(q?.method), head = { jsonrpc: "2.0", id: q?.id ?? null };
    d.asked.push(method);
    try { return { ...head, result: answer(method, Array.isArray(q?.params) ? q.params : []) }; } catch (e) {
      const known = e instanceof Unknown;
      d.unknown.push(known ? e.message : `${method} in a form it can't read`);
      return { ...head, error: known ? { code: -32601, message: `the stand-in for the chain does not have ${e.message}` } : { code: -32602, message: "the stand-in can't read this call" } };
    }
  };
  const server = http.createServer(async (rq, rs) => {
    let sent = "";
    try { for await (const c of rq) sent += c; } catch { return; }   // its sender is gone, and there is nobody to answer
    let q: any = null;
    try { q = JSON.parse(sent); } catch { /* answered below */ }
    rs.writeHead(q ? 200 : 400, { "content-type": "application/json" });
    rs.end(JSON.stringify(Array.isArray(q) ? q.map(one) : one(q)));
  });
  await new Promise<void>((ok, no) => { server.once("error", no); server.listen(port, "127.0.0.1", ok); });
  d.url = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  return d;
}

/** For the double's onPaid: every payment that is settled there stands on this chain, with so many blocks on it. A shop that reads the chain after a yes of
 *  /settle finds it, in every check of the run. */
export const writesPayments = (chain: ChainDouble, onTop: number) => (payment: any, terms: any, tx: string): void => {
  const a = payment?.payload?.authorization;
  if (terms?.network === CHAIN_NETWORK && a?.from && a.nonce && a.value) chain.useNonce(String(terms.asset), a, String(terms.payTo), { onTop, name: tx });
};
