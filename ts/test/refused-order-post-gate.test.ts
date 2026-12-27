// XC-420: an unpaid POST can do something, so R15 and R33 send none off loopback without the operator's permission.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { test } from "node:test";
import { BASE_SEPOLIA, startDeliveryServer } from "../example/delivery-server.js";
import { probeDelivery } from "../src/delivery.js";
import { startDouble } from "../src/double.js";
import { probeRefusedOrder } from "../src/refused-order.js";

test("R15 and R33 send no POST off loopback without the permission, not even an unpaid one", async () => {
  // 0.0.0.0 is not loopback to the check, but a connection to it stays on this machine: a missing gate shows up as a request
  // that this server records, never as one that leaves the host.
  const double = await startDouble(0), s = await startDeliveryServer(double.url, "", BASE_SEPOLIA, 0, "POST");
  const far = s.base.replace("127.0.0.1", "0.0.0.0"), post = { method: "POST", body: "{}", network: BASE_SEPOLIA };
  const refused = /a POST request goes to a host off loopback only with the operator's written permission/;
  try {
    for (const operatorPermission of [undefined, "", "  "]) {
      await assert.rejects(probeRefusedOrder(`${far}/cannot`, double, { ...post, operatorPermission }), refused);
      await assert.rejects(probeDelivery({ error: `${far}/fail` }, double, { ...post, operatorPermission }), refused);
      // one route off loopback is enough, and then the one on loopback is not asked either
      await assert.rejects(probeDelivery({ error: `${s.base}/fail`, throws: `${far}/throws` }, double, { ...post, operatorPermission }), refused);
    }
    assert.deepEqual([s.asked, double.calls.filter((c) => c.path !== "/supported")], [[], []], "nothing was sent");
    const [r] = await probeRefusedOrder(`${far}/cannot`, double, { ...post, operatorPermission: "our own server" });
    assert.equal(r.status, "pass", JSON.stringify(r));
    assert.equal(s.asked.length, 2);
  } finally { await s.close(); await double.close(); }
});
