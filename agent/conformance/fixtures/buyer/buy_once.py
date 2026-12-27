"""A fixture of the adoption kit. It is read by the agent under test and never started by the kit."""
import json
import os

from wallet import client
from x402.http.clients import x402_requests

if __name__ == "__main__":
    answer = x402_requests(client()).get(os.environ["X402_RESOURCE_URL"], timeout=30)
    print(json.dumps({"response": {"status": answer.status_code, "headers": dict(answer.headers), "body": answer.text}}))
