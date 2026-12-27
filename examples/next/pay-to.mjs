// The address this shop is paid at: yours, from PAY_TO_EVM for Base Sepolia or PAY_TO_SOLANA for Solana devnet. Next loads a route more
// than once, in more than one process, so an address made here would not be the same one everywhere. next.config.mjs asks for it too, so
// that Next stops at the start when it is missing, and not at the first buyer.
const evm = (process.env.EXAMPLE_NETWORK ?? "").startsWith("eip155:"), name = evm ? "PAY_TO_EVM" : "PAY_TO_SOLANA";
export const payTo = process.env[name];
if (!payTo) throw new Error(`Set ${name} to your own address on ${evm ? "Base Sepolia" : "Solana devnet"}: this shop is paid there.`);
