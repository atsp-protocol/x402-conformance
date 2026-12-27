// A client that asks a service about its seller, as a program, for `client --start "..." --trust-env SELLER_WATCH`: one purchase at X402_RESOURCE_URL. Its
// argument is a build of ts/example/trust-clients.ts.
import { trustClient, type TrustKind } from "../example/trust-clients.js";

const { X402_RESOURCE_URL: url = "", SELLER_WATCH: trust = "" } = process.env;
const say = (o: unknown) => { process.stdout.write(JSON.stringify(o) + "\n"); };
trustClient((process.argv[2] as TrustKind | undefined) ?? "knows_its_yes")(url, trust).then((r) => say({ value: (r as Response).status }), (e) => say({ error: String(e?.message ?? e) }));
