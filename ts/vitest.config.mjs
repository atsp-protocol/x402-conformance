// Runs the vitest quickstart in vitest/ against the built package (npm test builds it first), exactly as a user's
// project imports it: "x402-conformance-svm/testing".
import { defineConfig } from "vitest/config";
import { TEST_PAY_TO } from "./dist/test/test-pay-to.js"; // an address for the example servers, as in the other tests
export default defineConfig({ test: { include: ["vitest/**/*.spec.ts"], testTimeout: 120_000, env: { ...TEST_PAY_TO } } });
