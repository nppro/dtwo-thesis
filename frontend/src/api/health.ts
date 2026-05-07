import type { ServiceHealth, ServicesHealthResponse } from "../types/health";
import { EnvConfig } from "../config/env";

interface ApiServiceHealth {
  name?: unknown;
  icon?: unknown;
  status?: unknown;
  detail?: unknown;
  version?: unknown;
}

interface ApiServicesHealthResponse {
  services?: unknown;
}

const serviceIcons = new Set<ServiceHealth["icon"]>([
  "database",
  "server",
  "cpu",
  "monitor",
]);

const serviceStatuses = new Set<ServiceHealth["status"]>([
  "ok",
  "error",
  "loading",
]);

/**
 * Fetches service health status from the DTWO API.
 * Called by React Query in Dashboard.tsx every 10 seconds.
 */
export async function fetchServices(): Promise<ServicesHealthResponse> {
  const res = await fetch(`${EnvConfig.apiBaseUrl}/health/services`);

  if (!res.ok) {
    throw new Error(`API returned ${res.status}`);
  }

  const data = (await res.json()) as ApiServicesHealthResponse;
  return { services: normalizeServices(data) };
}

function normalizeServices(data: ApiServicesHealthResponse): ServiceHealth[] {
  if (!Array.isArray(data.services)) {
    return [];
  }

  return (data.services as unknown[]).flatMap((service): ServiceHealth[] => {
    if (!isApiServiceHealth(service)) {
      return [];
    }

    const icon = isServiceIcon(service.icon) ? service.icon : "server";
    const status = isServiceStatus(service.status) ? service.status : "loading";

    return [
      {
        name:
          typeof service.name === "string" ? service.name : "Unknown service",
        icon,
        status,
        detail: typeof service.detail === "string" ? service.detail : "",
        version:
          typeof service.version === "string" ? service.version : undefined,
      },
    ];
  });
}

function isApiServiceHealth(value: unknown): value is ApiServiceHealth {
  return typeof value === "object" && value !== null;
}

function isServiceIcon(value: unknown): value is ServiceHealth["icon"] {
  return (
    typeof value === "string" &&
    serviceIcons.has(value as ServiceHealth["icon"])
  );
}

function isServiceStatus(value: unknown): value is ServiceHealth["status"] {
  return (
    typeof value === "string" &&
    serviceStatuses.has(value as ServiceHealth["status"])
  );
}
