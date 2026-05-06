type EnvironmentName = "development" | "staging" | "production";

interface EnvConfigShape {
  readonly environment: EnvironmentName;
  readonly apiBaseUrl: string;
  readonly appTimeout: number;
  readonly enableLogs: boolean;
}

function resolveEnvironment(mode: string): EnvironmentName {
  if (mode === "staging" || mode === "production") {
    return mode;
  }

  return "development";
}

function requireEnv(name: keyof ImportMetaEnv): string {
  const value = import.meta.env[name];

  if (!value) {
    throw new Error(`Missing required environment variable: ${name}`);
  }

  return value;
}

function parseNumber(value: string, name: keyof ImportMetaEnv): number {
  const parsedValue = Number(value);

  if (!Number.isFinite(parsedValue) || parsedValue <= 0) {
    throw new Error(`Environment variable ${name} must be a positive number`);
  }

  return parsedValue;
}

function parseBoolean(value: string): boolean {
  return value.toLowerCase() === "true";
}

export const EnvConfig: EnvConfigShape = {
  environment: resolveEnvironment(import.meta.env.MODE),
  apiBaseUrl: requireEnv("VITE_API_BASE_URL").replace(/\/$/, ""),
  appTimeout: parseNumber(requireEnv("VITE_APP_TIMEOUT"), "VITE_APP_TIMEOUT"),
  enableLogs: parseBoolean(requireEnv("VITE_ENABLE_LOGS")),
} as const;
