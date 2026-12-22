"""XC-360: every 429 and 503 of the hosted server is built by one function, on each side, and the OpenAPI document names its
facts. The behaviour is in ts/mcp/test/refusal.test.ts and deploy/cloudflare/mcp-container/test/front.test.mjs."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER, FRONT = "ts/mcp/src/refusal.ts", "deploy/cloudflare/mcp-container/src/front.mjs"
INDEX, STATS = "deploy/cloudflare/mcp-container/src/index.js", "deploy/cloudflare/stats.js"
GENERATED = {"deploy/cloudflare/well-known/openapi.js", "deploy/cloudflare/well-known/catalog.js"}
# Comments and strings are no code; a template's ${...} is dropped with it, and none here holds a status.
NOISE = re.compile(r"""/\*.*?\*/|(?<!:)//[^\n]*|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`""", re.S)
STATUS = re.compile(r"(?<![\w.])(?:429|503)(?![\w.])")


def code(text: str) -> str:
    return NOISE.sub(" ", text)


def sources() -> dict[str, str]:
    out = {}
    for folder in ("ts/mcp/src", "deploy/cloudflare"):
        for p in sorted((ROOT / folder).rglob("*")):
            rel = p.relative_to(ROOT).as_posix()
            skip = "node_modules" in rel or "/test/" in rel or rel in GENERATED
            if p.suffix in (".ts", ".js", ".mjs") and not skip:
                out[rel] = p.read_text(encoding="utf-8")
    return out


def bare(files: dict[str, str]) -> list[str]:
    """Each line that writes a 429 or a 503 and does not hand it to `refusal(`."""
    found = []
    for rel, text in files.items():
        for line in code(text).splitlines():
            if STATUS.search(re.sub(r"\brefusal\((?:429|503)\b", "refusal(", line)):
                found.append(f"{rel}: {line.strip()[:120]}")
    return found


# Where the two numbers may stand, each with its reason.
ALLOWED = {
    SERVER: ["export const LIMITED = 429;", "export const BUSY = 503;"],
    # the counters' own answer, which the front replaces by a refusal before a caller sees it (test below)
    STATS: ['return Response.json({ error:   }, { status: 503,'],
    INDEX: ["if (s?.status === 503) return refusal(503, { error:  , notDone:  ,"],
}


class Refusals(unittest.TestCase):
    def test_every_answer_of_429_or_503_is_built_by_the_one_function(self) -> None:
        files = sources()
        self.assertIn(SERVER, files)
        self.assertGreater(len(files), 20)
        flat = {rel: ["".join(a.split()) for a in lines] for rel, lines in ALLOWED.items()}
        rest = [f for f in bare(files) if not any(a in "".join(f.split()) for a in flat.get(f.split(": ")[0], []))]
        self.assertEqual(rest, [], "a refusal written outside refusal()")
        # the server's constants go to the one function, and to the paid path's own status, which goes there too
        for rel, text in files.items():
            for line in code(text).splitlines():
                if re.search(r"\b(?:LIMITED|BUSY)\b", line) and rel != SERVER and "import" not in line:
                    self.assertRegex(line, r"refusal\((?:LIMITED|BUSY)|status === BUSY|\? BUSY : 400", f"{rel}: {line.strip()}")
        # what stats.js answers never reaches a caller as it stands
        self.assertRegex(files[INDEX], r"if \(s\?\.status === 503\) return refusal\(503,")

    def test_a_planted_bare_503_fails(self) -> None:
        for plant in ("res.writeHead(503, {});", "return new Response(null, { status: 429 });", "const s = 503;",
                      "send(503, { error }); // busy"):
            self.assertEqual(len(bare({"ts/mcp/src/planted.ts": plant})), 1, plant)
            index = sources()[INDEX]
            self.assertEqual(len(bare({INDEX: f"{index}\n{plant}\n"})), len(bare({INDEX: index})) + 1, plant)
        for fine in ("// a 503 with Retry-After", 'const t = "a 503 body";', "refusal(503, facts)", "const n = 1503;",
                     "/* 429 */"):
            self.assertEqual(bare({"ts/mcp/src/planted.ts": fine}), [], fine)

    def test_the_openapi_document_names_the_three_fields_of_a_refusal(self) -> None:
        doc = json.loads((ROOT / "docs" / "site" / "openapi.json").read_text(encoding="utf-8"))
        schema = doc["components"]["schemas"]["Refusal"]
        self.assertLessEqual({"ran", "retry_after_s", "request_id"}, set(schema["required"]))
        self.assertLessEqual({"ran", "retry_after_s", "request_id"}, set(schema["properties"]))
        seen = 0
        for path, ops in doc["paths"].items():
            for op in ops.values():
                for status, answer in (op.get("responses") or {}).items():
                    if status in ("429", "503"):
                        seen += 1
                        got = answer["content"]["application/json"]["schema"]
                        self.assertEqual(got, {"$ref": "#/components/schemas/Refusal"}, f"{path} {status}")
        self.assertGreaterEqual(seen, 6)


if __name__ == "__main__":
    unittest.main()
