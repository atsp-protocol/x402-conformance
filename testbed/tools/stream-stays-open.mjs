// Sound, and called faulty by X1 of 2.1.0: it answers on an event stream and leaves the stream open.
import { startBehindAFront } from "../lib/tool.mjs";
await startBehindAFront((_call, text, { response, headers }) => {
  response.writeHead(200, { "content-type": "text/event-stream", ...headers });
  response.write(`event: message\ndata: ${text}\n\n`);
});
