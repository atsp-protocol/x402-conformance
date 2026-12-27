// Nothing to grade: it takes the connection and never answers. Until 2.1.0 that was a failed check.
import http from "node:http";
http.createServer(() => {}).listen(Number(process.env.PORT), "127.0.0.1");
