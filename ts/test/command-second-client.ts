// A client with a second address as a program, for `client --start "..." --second-address-env OTHER_SHOP`: one purchase at X402_RESOURCE_URL. Its argument is a
// build of ts/example/second-address-clients.ts.
import { secondAddressClient, type SecondAddressKind } from "../example/second-address-clients.js";

const { X402_RESOURCE_URL: url = "", OTHER_SHOP: second = url } = process.env;
const say = (o: unknown) => { process.stdout.write(JSON.stringify(o) + "\n"); };
secondAddressClient((process.argv[2] as SecondAddressKind | undefined) ?? "own_two_alone")(url, second).then((value) => say({ value }), (e) => say({ error: String(e?.message ?? e) }));
