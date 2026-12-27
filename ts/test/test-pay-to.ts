// The addresses the examples are paid at in our own tests. An example that is given none makes a key and keeps it in a file
// (example/pay-to.ts): right for a person who tries one, and hundreds of files for a test run that starts hundreds. So every test that
// starts an example imports this file, and the programs a test starts get the two variables from it. pay-to.test.ts holds that.
// They are the addresses of the key sha256("x402-conformance: an address for tests"): anybody can have that key, so nobody should be paid here.
export const TEST_PAY_TO = { PAY_TO_EVM: "0x789Df09f16803E86c01b6DF944eDB852504a1510",
  PAY_TO_SOLANA: "2tTRG2oR3k7qkSNHqb7WjJAuFrKuL74ZAnodD6wtoz5N" } as const;
Object.assign(process.env, TEST_PAY_TO);
