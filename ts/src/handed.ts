// What a command that --start runs is handed: the address of the suite's stand-in for its payment service, in X402_FACILITATOR_URL and in
// every variable that --facilitator-env names. The value is always that one loopback address, never anything else. src/x402conf/start_option.py
// holds the same rules for the Python command.
export const FACILITATOR_VARIABLE = "X402_FACILITATOR_URL";

/** What the parser puts between the values of an option that is given more than once: no argument of a command can hold it. */
export const BETWEEN = "\0";
export const each = (given: string | undefined): string[] => (given === undefined ? [] : given.split(BETWEEN));

/** Why a name can't be used for --facilitator-env, or for another option that names a variable (`option`, and in `reads` what stands in it), or null. A name that a loader reads would change which programs run, not where the shop asks. */
export function variableProblem(name: string, option = "--facilitator-env", reads = "your server reads its payment service from"): string | null {
  const said = JSON.stringify(name.slice(0, 60));
  if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(name)) {
    return `${option} ${said} is no variable name: letters, digits and underscores alone, and no digit first. Nothing was started`;
  }
  if (name === "PATH" || name === "NODE_OPTIONS" || /^(LD_|DYLD_|PYTHON)/.test(name)) {
    return `${option} ${said} is refused: a loader reads that variable to find or change the programs it runs, so it can't hold an address. ` +
      `Name the variable ${reads}. Nothing was started`;
  }
  return null;
}

/** Why a value can't be used for --offers, or null: a CAIP-2 name, as an offer's `network` has it. */
export function networkProblem(network: string): string | null {
  return /^[-a-z0-9]{3,8}:[-_a-zA-Z0-9]{1,32}$/.test(network) ? null
    : `--offers ${JSON.stringify(network.slice(0, 60))} is no network name as an offer has it, e.g. eip155:8453. Nothing was started`;
}

/** The environment of the command: this run's own, and the stand-in's address in each of the variables. */
export function handedEnv(url: string, names: readonly string[] = []): NodeJS.ProcessEnv {
  return { ...process.env, ...Object.fromEntries([FACILITATOR_VARIABLE, ...names].map((n) => [n, url])) };
}
