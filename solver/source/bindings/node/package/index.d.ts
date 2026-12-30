export interface SolveOptions {
  proxy?: string;
  secondaryProxy?: string;
  wait?: number;
  seed?: number | bigint | string;
  country?: string;
  detectCountry?: boolean;
  synthetic?: boolean;
  unsafeGpu?: boolean;
  turnstile?: boolean;
  sitekey?: string;
  action?: string;
  cdata?: string;
  clearanceOnly?: boolean;
  rounds?: number;
  machine?: string;
  v8Flags?: string;
}

export type Verdict = 'unchallenged' | 'passed' | 'escalated' | 'blocked' | 'failed' | 'not_cleared';

export interface Outcome {
  cleared: boolean;
  status: number;
  protocol: string;
  verdict: Verdict;
  verdictText: string;
  vendor: string | null;
  elapsedMs: number;
  url: string;
  body: string;
  responseHeaders: [string, string][];
  host: string;
  cookies: { name: string; value: string }[];
  cookieHeader: string | null;
  headers: [string, string][];
  userAgent: string;
  exitAddress: string | null;
  exit: { address: string; country: string; colo: string } | null;
  seed: string;
  fingerprint: {
    machine: string;
    platform: string;
    chrome: string;
    gpu: string;
    cores: number;
    memoryGb: number;
    screen: { width: number; height: number };
    devicePixelRatio: number;
    tls: string;
  };
  turnstile: string | null;
}

export function solve(url: string, options?: SolveOptions): Promise<Outcome>;
