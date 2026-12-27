// ONE FAULT: its 402 breaks off inside the body it announced.
import http from "node:http";
http.createServer((_q, r) => { r.writeHead(402, { "content-type": "application/json", "content-length": "4000" }); r.write('{"error":'); setTimeout(() => r.destroy(), 50); })
  .listen(Number(process.env.PORT), "127.0.0.1");
