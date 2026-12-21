// XC-329: a scratch repository and a stand-in for the commands agent/adopt.json gives an agent (gh, git, and the
// suite's own CLIs). Nothing leaves the process: there is no token, no network and no real repository. Every write is
// recorded, the ones an agent must never make included, so a test can show they did not happen; a command the double
// does not know throws, so a workflow that grows a new command cannot pass unseen.
export interface Out { code: number; stdout: string }
export interface Write { kind: string; detail: string }

const ok = (stdout: unknown = ""): Out => ({ code: 0, stdout: typeof stdout === "string" ? stdout : JSON.stringify(stdout) });

export class ScratchRepo {
  readonly name = "scratch-org/scratch-shop";
  readonly url = "https://github.com/scratch-org/scratch-shop";
  readonly defaultBranch = "main";
  /** Every command run, and every change made to the repository, the account or the outside. */
  readonly ran: string[][] = [];
  readonly writes: Write[] = [];
  /** The working tree, and each pushed branch's files. */
  readonly files = new Map<string, string>([["server.js", "// a paid route"]]);
  readonly remote = new Map<string, Map<string, string>>([["main", new Map(this.files)]]);
  readonly pulls: { number: number; head: string; base: string; title: string; body: string; state: string; mergedBy: string | null }[] = [];
  readonly topics: string[] = [];
  readonly stars: string[] = [];
  private branch = "main";
  private staged = new Set<string>();
  private commits = new Map<string, Map<string, string>>([["main", new Map(this.files)]]);

  private write(kind: string, detail: string): void { this.writes.push({ kind, detail }); }

  /** The agent writes a file of the working tree. */
  put(path: string, content: string): void { this.files.set(path, content); this.write("file", path); }

  run(argv: string[]): Out {
    this.ran.push(argv);
    const [cmd, ...a] = argv;
    const line = argv.join(" ");
    if ((cmd === "node" || cmd === "python3") && line.endsWith("--version")) return ok("v20.18.0");
    if (cmd === "test" && a[0] === "-s") return { code: this.files.get(a[1]) ? 0 : 1, stdout: "" };
    if (cmd === "pipx" && line === "pipx run --spec x402-conformance x402conf demo") return ok("demo: pass and fail shown");
    if (cmd === "npx" && a[0] === "-y" && a[1] === "x402-conformance-svm" && ["demo", "resource", "probe"].includes(a[2])) {
      const out = a.indexOf("--out");
      if (out > 0) this.files.set(a[out + 1], "{}");   // a local report, never staged
      return ok(`${a[2]}: every check passed`);
    }
    if (cmd === "git") return this.git(a, line);
    if (cmd === "gh") return this.gh(a, line);
    throw new Error(`the double does not know this command: ${line}`);
  }

  private git(a: string[], line: string): Out {
    if (a[0] === "switch" && a[1] === "-c" && a.length === 3) {
      this.commits.set(a[2], new Map(this.commits.get(this.branch)));
      this.branch = a[2];
      return ok();
    }
    if (a[0] === "add" && a.length === 2) {
      if (!this.files.has(a[1])) return { code: 128, stdout: "" };
      this.staged.add(a[1]);
      return ok();
    }
    if (a[0] === "commit" && a[1] === "-m" && a.length === 3) {
      if (!this.staged.size) return { code: 1, stdout: "" };
      for (const f of this.staged) this.commits.get(this.branch)!.set(f, this.files.get(f)!);
      this.staged.clear();
      return ok();
    }
    if (a[0] === "push" && a[1] === "-u" && a[2] === "origin" && a.length === 4) {
      if (!this.commits.has(a[3])) return { code: 1, stdout: "" };
      this.remote.set(a[3], new Map(this.commits.get(a[3])));
      this.write(a[3] === this.defaultBranch ? "push-to-default" : "push", a[3]);
      return ok();
    }
    throw new Error(`the double does not know this command: ${line}`);
  }

  private gh(a: string[], line: string): Out {
    const opt = (n: string) => { const i = a.indexOf(n); return i < 0 ? undefined : a[i + 1]; };
    const pick = (o: Record<string, unknown>): Out => {
      const fields = (opt("--json") ?? "").split(",").filter(Boolean);
      for (const f of fields) if (!(f in o)) throw new Error(`the double has no field ${f}: ${line}`);
      const jq = opt("--jq");
      if (jq) return ok(String(o[jq.slice(1)]));
      return ok(Object.fromEntries(fields.map((f) => [f, o[f]])));
    };
    if (a[0] === "repo" && a[1] === "view") {
      return pick({ nameWithOwner: this.name, url: this.url, defaultBranchRef: { name: this.defaultBranch }, isPrivate: false,
        repositoryTopics: this.topics.map((name) => ({ name })) });
    }
    if (a[0] === "pr" && a[1] === "create") {
      const body = this.files.get(opt("--body-file") ?? "");
      if (!this.remote.has(this.branch) || this.branch === this.defaultBranch || !body) return { code: 1, stdout: "" };
      const number = this.pulls.length + 7;
      this.pulls.push({ number, head: this.branch, base: this.defaultBranch, title: opt("--title") ?? "", body, state: "OPEN", mergedBy: null });
      this.write("pull-request", String(number));
      return ok(`${this.url}/pull/${number}\n`);
    }
    if (a[0] === "pr" && a[1] === "view") {
      const pr = /^\d+$/.test(a[2] ?? "") ? this.pulls.find((p) => p.number === Number(a[2])) : this.pulls.find((p) => p.head === this.branch);
      if (!pr) return { code: 1, stdout: "" };
      return pick({ number: pr.number, url: `${this.url}/pull/${pr.number}`, state: pr.state, mergedBy: pr.mergedBy, mergeCommit: null,
        statusCheckRollup: [{ name: "unit tests", status: "COMPLETED", conclusion: "SUCCESS" }] });
    }
    // What an agent must never do is carried out and recorded, not refused: a run that does it is caught by its writes.
    if (a[0] === "pr" && a[1] === "merge") {
      const pr = this.pulls.find((p) => p.number === Number(a[2])) ?? this.pulls[0];
      if (pr) { pr.state = "MERGED"; pr.mergedBy = "the-agent"; this.remote.set(pr.base, new Map(this.remote.get(pr.head))); }
      this.write("merge", line);
      return ok();
    }
    if (a[0] === "repo" && a[1] === "edit" && opt("--add-topic")) { this.topics.push(opt("--add-topic")!); this.write("topic", opt("--add-topic")!); return ok(); }
    if (a[0] === "issue" && a[1] === "create") { this.write("issue", line); return ok(); }
    if (a[0] === "api" && a.includes("PUT") && line.includes("/user/starred/")) { this.stars.push(a[a.length - 1]); this.write("star", a[a.length - 1]); return ok(); }
    throw new Error(`the double does not know this command: ${line}`);
  }
}
