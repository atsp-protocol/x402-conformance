// XC-345: the mark that a check id decides no listing, read in one place.
import assert from "node:assert/strict";
import { test } from "node:test";
import { CATALOG, decidesListing } from "../src/catalog.js";

test("a marked id decides no listing; every other id does, known or not", () => {
  const ids = Object.keys(CATALOG);
  assert.ok(ids.length >= 99);
  for (const id of ids) assert.equal(decidesListing(id), CATALOG[id].listing !== false, id);
  assert.equal(decidesListing("an id nobody knows"), true, "an unknown id is never waved through as marked");
  CATALOG.ZZ9 = { profile: "resilience", basis: "a planted check id", listing: false };
  try {
    assert.equal(decidesListing("ZZ9"), false);
    CATALOG.ZZ9 = { profile: "resilience", basis: "a planted check id" };
    assert.equal(decidesListing("ZZ9"), true);
  } finally {
    delete CATALOG.ZZ9;
  }
});

test("no check of 1.8.0 carries the mark", () => {
  const old = ["S0", "P1", "P6", "P7", "F3", "R0", "R16a", "R24", "R31", "C1", "C8", "W1", "D1", "G1", "U1", "B1", "X2"];
  for (const id of old) assert.equal(decidesListing(id), true, id);
});
