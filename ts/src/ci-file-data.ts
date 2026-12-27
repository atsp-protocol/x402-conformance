// The same text as src/x402conf/fixtures/ci-file.json; tests/test_ci_file.py holds the two equal, and the first template equal to
// agent/templates/github-actions.yml.
type Side = Record<"github" | "gitlab", string>;
interface Shop { about: string; carry: { option: string; input: string; flag: string; form?: string; asks?: string; many?: boolean }[]; by_hand: string[]; at: Side; hint: Side; left_out: Side; script: string }
export const DATA: { templates: Record<string, Record<string, string>>; commands: Record<string, string>; rules: Record<string, string>; shop: Shop } = {
 "templates": {
  "github": {
   "resource-server": "# x402-conformance in CI, written by `x402conf ci-file` from a report of a run.\n# It runs the checks and nothing else: it reads this repository, uses no secret, never pays, and publishes nothing.\nname: x402-conformance\non:\n  push:\n    branches: [<DEFAULT_BRANCH>]\n  release:\n    types: [published]\n  schedule:\n    - cron: \"41 4 * * 2\"\n  workflow_dispatch:\npermissions:\n  contents: read\njobs:\n  x402:\n    runs-on: ubuntu-latest\n    timeout-minutes: 15\n    steps:\n      - uses: actions/checkout@v4\n      - name: Install the project\n        run: |\n          <INSTALL_COMMAND>\n      - uses: atsp-protocol/x402-conformance@v2\n        with:\n          resource-url: <LOCAL_PAID_URL>\n          start: <START_COMMAND>\n          # every check that fits a shop: to see whether a payment gets lost, it ends the server it started on purpose and\n          # starts it again\n          all: \"true\"\n          # your server sells one paid route alone? Say so with one-route: \"true\"; without that word the report is not complete\n",
   "resource-402": "# x402-conformance in CI, written by `x402conf ci-file` from a report of a run.\n# It runs the checks and nothing else: it reads this repository, uses no secret, never pays, and publishes nothing.\nname: x402-conformance\non:\n  push:\n    branches: [<DEFAULT_BRANCH>]\n  release:\n    types: [published]\n  schedule:\n    - cron: \"41 4 * * 2\"\n  workflow_dispatch:\npermissions:\n  contents: read\njobs:\n  x402:\n    runs-on: ubuntu-latest\n    timeout-minutes: 15\n    steps:\n      - uses: actions/checkout@v4\n      - uses: atsp-protocol/x402-conformance@v2\n        with:\n          # one unpaid GET for each address\n          resources: <PAID_URL>\n          offline: \"false\"\n",
   "facilitator-supported": "# x402-conformance in CI, written by `x402conf ci-file` from a report of a run.\n# It runs the checks and nothing else: it reads this repository, uses no secret, never pays, and publishes nothing.\nname: x402-conformance\non:\n  push:\n    branches: [<DEFAULT_BRANCH>]\n  release:\n    types: [published]\n  schedule:\n    - cron: \"41 4 * * 2\"\n  workflow_dispatch:\npermissions:\n  contents: read\njobs:\n  x402:\n    runs-on: ubuntu-latest\n    timeout-minutes: 15\n    steps:\n      - uses: actions/checkout@v4\n      - uses: atsp-protocol/x402-conformance@v2\n        with:\n          # one GET of /supported for each address\n          facilitators: <FACILITATOR_URL>\n          offline: \"false\"\n",
   "self-test": "# x402-conformance in CI, written by `x402conf ci-file` from a report of a run.\n# It runs the checks and nothing else: it reads this repository, uses no secret, never pays, and publishes nothing.\nname: x402-conformance\non:\n  push:\n    branches: [<DEFAULT_BRANCH>]\n  release:\n    types: [published]\n  schedule:\n    - cron: \"41 4 * * 2\"\n  workflow_dispatch:\npermissions:\n  contents: read\njobs:\n  x402:\n    runs-on: ubuntu-latest\n    timeout-minutes: 15\n    steps:\n      - uses: actions/checkout@v4\n      - uses: atsp-protocol/x402-conformance@v2\n        with:\n          offline: \"true\"\n",
   "client": "# x402-conformance in CI, written by `x402conf ci-file` from a report of a run.\n# It runs the checks and nothing else: it reads this repository, uses no secret, never pays, and publishes nothing.\nname: x402-conformance\non:\n  push:\n    branches: [<DEFAULT_BRANCH>]\n  release:\n    types: [published]\n  schedule:\n    - cron: \"41 4 * * 2\"\n  workflow_dispatch:\npermissions:\n  contents: read\njobs:\n  x402:\n    runs-on: ubuntu-latest\n    timeout-minutes: 15\n    steps:\n      - uses: actions/checkout@v4\n      - uses: actions/setup-node@v4\n        with:\n          node-version: \"22\"\n      - run: <INSTALL_COMMAND>\n      # your buyer against the suite's own sellers on this runner: a key it is given for the run, no real money\n      - run: npx -y x402-conformance-svm@2 client<CLIENT_FLAGS> --start '<CLIENT_COMMAND>'\n",
   "mcp-tool": "# x402-conformance in CI, written by `x402conf ci-file` from a report of a run.\n# It runs the checks and nothing else: it reads this repository, uses no secret, never pays, and publishes nothing.\nname: x402-conformance\non:\n  push:\n    branches: [<DEFAULT_BRANCH>]\n  release:\n    types: [published]\n  schedule:\n    - cron: \"41 4 * * 2\"\n  workflow_dispatch:\npermissions:\n  contents: read\njobs:\n  x402:\n    runs-on: ubuntu-latest\n    timeout-minutes: 15\n    steps:\n      - uses: actions/checkout@v4\n      - uses: actions/setup-node@v4\n        with:\n          node-version: \"22\"\n      - run: <INSTALL_COMMAND>\n      # your paid tool on this runner, paid with test payments through the suite's own stand-in: no real money\n      - run: <COMMAND_LINE>\n",
   "mcp-tool-unpaid": "# x402-conformance in CI, written by `x402conf ci-file` from a report of a run.\n# It runs the checks and nothing else: it reads this repository, uses no secret, never pays, and publishes nothing.\nname: x402-conformance\non:\n  push:\n    branches: [<DEFAULT_BRANCH>]\n  release:\n    types: [published]\n  schedule:\n    - cron: \"41 4 * * 2\"\n  workflow_dispatch:\npermissions:\n  contents: read\njobs:\n  x402:\n    runs-on: ubuntu-latest\n    timeout-minutes: 15\n    steps:\n      - uses: actions/checkout@v4\n      - uses: actions/setup-node@v4\n        with:\n          node-version: \"22\"\n      - run: <INSTALL_COMMAND>\n      # your paid tool on this runner, asked once without a payment\n      - run: |\n          (<START_COMMAND>) &\n          for i in $(seq 60); do curl -s -o /dev/null <LOCAL_MCP_URL> && break; sleep 1; done\n          <COMMAND_LINE>\n",
   "mcp-tool-remote": "# x402-conformance in CI, written by `x402conf ci-file` from a report of a run.\n# It runs the checks and nothing else: it reads this repository, uses no secret, never pays, and publishes nothing.\nname: x402-conformance\non:\n  push:\n    branches: [<DEFAULT_BRANCH>]\n  release:\n    types: [published]\n  schedule:\n    - cron: \"41 4 * * 2\"\n  workflow_dispatch:\npermissions:\n  contents: read\njobs:\n  x402:\n    runs-on: ubuntu-latest\n    timeout-minutes: 15\n    steps:\n      - uses: actions/checkout@v4\n      - uses: actions/setup-node@v4\n        with:\n          node-version: \"22\"\n      # one unpaid call of your paid tool at its address\n      - run: <COMMAND_LINE>\n",
   "facilitator": "# x402-conformance in CI, written by `x402conf ci-file` from a report of a run.\n# It runs the checks and nothing else: it reads this repository, uses no secret, never pays, and publishes nothing.\nname: x402-conformance\non:\n  push:\n    branches: [<DEFAULT_BRANCH>]\n  release:\n    types: [published]\n  schedule:\n    - cron: \"41 4 * * 2\"\n  workflow_dispatch:\npermissions:\n  contents: read\njobs:\n  x402:\n    runs-on: ubuntu-latest\n    timeout-minutes: 15\n    steps:\n      - uses: actions/checkout@v4\n      - uses: actions/setup-python@v5\n        with:\n          python-version: \"3.12\"\n      - run: <INSTALL_COMMAND>\n      # your payment service on this runner, against the suite's own stand-in for a chain: no real money\n      - run: <COMMAND_LINE>\n",
   "resource-402-method": "# x402-conformance in CI, written by `x402conf ci-file` from a report of a run.\n# It runs the checks and nothing else: it reads this repository, uses no secret, never pays, and publishes nothing.\nname: x402-conformance\non:\n  push:\n    branches: [<DEFAULT_BRANCH>]\n  release:\n    types: [published]\n  schedule:\n    - cron: \"41 4 * * 2\"\n  workflow_dispatch:\npermissions:\n  contents: read\njobs:\n  x402:\n    runs-on: ubuntu-latest\n    timeout-minutes: 15\n    steps:\n      - uses: actions/checkout@v4\n      - uses: actions/setup-node@v4\n        with:\n          node-version: \"22\"\n      # one unpaid request to the address, with the method and the body it takes\n      - run: <COMMAND_LINE>\n",
   "resource-server-method": "# x402-conformance in CI, written by `x402conf ci-file` from a report of a run.\n# It runs the checks and nothing else: it reads this repository, uses no secret, never pays, and publishes nothing.\nname: x402-conformance\non:\n  push:\n    branches: [<DEFAULT_BRANCH>]\n  release:\n    types: [published]\n  schedule:\n    - cron: \"41 4 * * 2\"\n  workflow_dispatch:\npermissions:\n  contents: read\njobs:\n  x402:\n    runs-on: ubuntu-latest\n    timeout-minutes: 15\n    steps:\n      - uses: actions/checkout@v4\n      - name: Install the project\n        run: |\n          <INSTALL_COMMAND>\n      - uses: atsp-protocol/x402-conformance@v2\n        with:\n          resource-url: <LOCAL_ROUTE_URL>\n          resource-method: <METHOD>\n          resource-body: <BODY_FILE>\n          start: <START_COMMAND>\n          # every check that fits a shop: to see whether a payment gets lost, it ends the server it started on purpose and\n          # starts it again\n          all: \"true\"\n          # your server sells one paid route alone? Say so with one-route: \"true\"; without that word the report is not complete\n"
  },
  "gitlab": {
   "resource-server": "# x402-conformance in GitLab CI, written by `x402conf ci-file` from a report of a run. Put it into .gitlab-ci.yml.\ninclude:\n  - remote: https://raw.githubusercontent.com/atsp-protocol/x402-conformance/v2/ts/ci/gitlab/x402-conformance.gitlab-ci.yml\nx402-conformance:\n  variables:\n    X402_RESOURCE_URL: <LOCAL_PAID_URL>\n    X402_START: <START_COMMAND>\n  before_script:\n    - <INSTALL_COMMAND>\n  script:\n    # every check that fits a shop: to see whether a payment gets lost, it ends the server it started on purpose and\n    # starts it again. Your server sells one paid route alone? Add --one-route; without that word the report is not complete\n    - mkdir -p \"$X402_RESULTS_DIR\"\n    - rc=0; x402conf-svm probe --resource \"$X402_RESOURCE_URL\" --start \"$X402_START\" --all --out \"$X402_RESULTS_DIR/resource-server.json\" > /dev/null || rc=$?; x402conf report --dir \"$X402_RESULTS_DIR\" --junit \"$X402_RESULTS_DIR/junit.xml\" --sarif \"$X402_RESULTS_DIR/x402-conformance.sarif\" || rc=1; exit $rc\n",
   "resource-402": "# x402-conformance in GitLab CI, written by `x402conf ci-file` from a report of a run. Put it into .gitlab-ci.yml.\ninclude:\n  - remote: https://raw.githubusercontent.com/atsp-protocol/x402-conformance/v2/ts/ci/gitlab/x402-conformance.gitlab-ci.yml\nx402-conformance:\n  variables:\n    X402_RESOURCES: <PAID_URL>\n"
  }
 },
 "commands": {
  "mcp-tool": "npx -y x402-conformance-svm@2 mcp --paid --url <LOCAL_MCP_URL> --tool <TOOL_NAME><TOOL_FLAGS> --start '<START_COMMAND>'",
  "mcp-tool-unpaid": "npx -y x402-conformance-svm@2 mcp --url <LOCAL_MCP_URL> --tool <TOOL_NAME><TOOL_FLAGS>",
  "mcp-tool-remote": "npx -y x402-conformance-svm@2 mcp --url <MCP_URL> --tool <TOOL_NAME><TOOL_FLAGS> --operator-permission '<PERMISSION>'",
  "facilitator": "pipx run --spec 'x402-conformance==2.*' x402conf facilitator --start '<FACILITATOR_COMMAND>' --url <LOCAL_FACILITATOR_URL>",
  "resource-402-method": "npx -y x402-conformance-svm@2 resource --url <PAID_URL><METHOD_FLAGS> --operator-permission '<PERMISSION>'",
  "resource-server-method": "npx -y x402-conformance-svm@2 probe --resource <LOCAL_ROUTE_URL><METHOD_FLAGS> --start '<START_COMMAND>' --all"
 },
 "rules": {
  "DEFAULT_BRANCH": "The repository's default branch: gh repo view --json defaultBranchRef",
  "INSTALL_COMMAND": "The command the project's own CI installs with; without one, its package manager's locked form (npm ci for a package-lock.json); without a lock file, pip install -r requirements.txt or npm install.",
  "START_COMMAND": "npm start when the project's package.json has a start script (or the same with the package manager whose lock file is there); without one, what its Procfile runs for web; without that, the command its README gives. In the workflow file it stands without quotes, so it fits on one line.",
  "CLIENT_COMMAND": "The command you gave to --start: the one that buys once with your program. What it is told and what it has to print: npx -y x402-conformance-svm client --help. It isn't taken from the report. A single quote in it has to be written as '\\''.",
  "LOCAL_PAID_URL": "http://127.0.0.1, the port the server listens on after START_COMMAND, and the path of a GET route the project's own code puts behind a payment. A project with no such route has nothing to adopt: change nothing and say so.",
  "LOCAL_ROUTE_URL": "http://127.0.0.1, the port the server listens on after START_COMMAND, and the path of the route that takes this method and that the project's own code puts behind a payment.",
  "PAID_URL": "The https address of your paid route that this CI can reach, for a GET. It isn't taken from the report when it is on the machine that ran it, or has a query or a piece that may be a key.",
  "FACILITATOR_URL": "The https base address of your facilitator that this CI can reach. It isn't taken from the report when it is on the machine that ran it, or has a query or a piece that may be a key.",
  "LOCAL_MCP_URL": "http://127.0.0.1, the port your MCP server listens on after START_COMMAND, and its path, such as /mcp.",
  "MCP_URL": "The https address of your MCP server that this CI can reach. It isn't taken from the report when it is on the machine that ran it, or has a query or a piece that may be a key.",
  "TOOL_NAME": "The name of the paid tool, as tools/list says it.",
  "ARGUMENTS": "The JSON object with the arguments that this tool takes, the one your run was given. It isn't taken from the report. A single quote in it has to be written as '\\''.",
  "FACILITATOR_COMMAND": "The command that starts your payment service. It has to read its chain's address from X402_RPC_URL. A single quote in it has to be written as '\\''.",
  "LOCAL_FACILITATOR_URL": "http://127.0.0.1 and the port your payment service listens on after FACILITATOR_COMMAND.",
  "BODY_FILE": "A file of this repository with the JSON body that the route takes. The body of your run isn't in the report.",
  "PERMISSION": "Where the operator of this address allowed these requests, such as the address of an issue. If the server is yours, say so.",
  "PAYMENT_SERVICE_URL": "The address of your payment service as it stands in your code, the one you gave to --facilitator-is. It isn't taken from the report.",
  "LET_OUT": "host:port of what your shop dials on another machine, a database or a price feed; several with a comma between them. It isn't taken from the report."
 },
 "shop": {
  "about": "what a shop's run was given and its file has to give again: the Action's input and the command's flag; a value of the report is taken in this form alone",
  "carry": [
   {
    "option": "network",
    "input": "network",
    "flag": "--network",
    "form": "eip155:84532|solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
   },
   {
    "option": "facilitator_env",
    "input": "facilitator-env",
    "flag": "--facilitator-env",
    "form": "[A-Za-z_][A-Za-z0-9_]{0,63}",
    "many": true
   },
   {
    "option": "facilitator_is",
    "input": "facilitator-is",
    "flag": "--facilitator-is",
    "asks": "PAYMENT_SERVICE_URL"
   },
   {
    "option": "let_out",
    "input": "let-out",
    "flag": "--let-out",
    "asks": "LET_OUT"
   },
   {
    "option": "offers",
    "input": "offers",
    "flag": "--offers",
    "form": "eip155:[0-9]{1,12}|solana:[1-9A-HJ-NP-Za-km-z]{32}",
    "many": true
   },
   {
    "option": "cheap",
    "input": "binding-cheap-url",
    "flag": "--cheap",
    "form": "http://(?:127\\.0\\.0\\.1|localhost)(?::[0-9]{1,5})?/[A-Za-z0-9._~/%-]{0,500}"
   },
   {
    "option": "expensive",
    "input": "binding-expensive-url",
    "flag": "--expensive",
    "form": "http://(?:127\\.0\\.0\\.1|localhost)(?::[0-9]{1,5})?/[A-Za-z0-9._~/%-]{0,500}"
   },
   {
    "option": "pays_for_a_time",
    "input": "pays-for-a-time",
    "flag": "--pays-for-a-time"
   },
   {
    "option": "one_route",
    "input": "one-route",
    "flag": "--one-route"
   },
   {
    "option": "private_goods",
    "input": "private-goods",
    "flag": "--private-goods"
   },
   {
    "option": "sign_in_opens_the_path",
    "input": "sign-in-opens-the-path",
    "flag": "--sign-in-opens-the-path"
   },
   {
    "option": "goods_from",
    "input": "goods-from",
    "flag": "--goods-from",
    "form": "0|[1-9][0-9]{0,11}"
   }
  ],
  "by_hand": [
   "by_method",
   "by_query",
   "param",
   "free",
   "siwx_cheap",
   "replica",
   "executed",
   "error_route",
   "redirect_route",
   "throws_route",
   "status_route",
   "fault_hook",
   "item_cheap",
   "orders_url",
   "chain_env",
   "payments_between",
   "behind",
   "effects_url",
   "effects_taken_back",
   "location_is_the_goods",
   "refuses_payer",
   "waits_for_blocks"
  ],
  "at": {
   "github": "          all: \"true\"\n",
   "gitlab": " --all"
  },
  "hint": {
   "github": "          # your server sells one paid route alone? Say so with one-route: \"true\"; without that word the report is not complete\n",
   "gitlab": " Your server sells one paid route alone? Add --one-route; without that word the report is not complete"
  },
  "left_out": {
   "github": "          # not taken over from your run, add them by hand where this step has a place for them: ",
   "gitlab": "    # not taken over from your run, add them by hand: "
  },
  "script": "    - mkdir -p \"$X402_RESULTS_DIR\"\n"
 }
};
