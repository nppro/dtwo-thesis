import axios, {
  AxiosError,
  type AxiosInstance,
  type AxiosRequestConfig,
  type AxiosResponse,
  type InternalAxiosRequestConfig,
} from "axios";

import { EnvConfig } from "../../config/env";
import type { ApiErrorBody, ApiResponse, IHttpClient } from "./types";

const ACCESS_TOKEN_STORAGE_KEY = "accessToken";

export abstract class BaseService implements IHttpClient {
  protected readonly http: AxiosInstance;

  protected constructor(resourcePath = "") {
    this.http = axios.create({
      baseURL: this.buildBaseUrl(resourcePath),
      timeout: EnvConfig.appTimeout,
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
      },
    });

    this.setupInterceptors();
  }

  public async get<T>(
    url: string,
    config?: AxiosRequestConfig,
  ): Promise<ApiResponse<T>> {
    const response = await this.http.get<T | ApiResponse<T>>(url, config);
    return this.normalizeResponse<T>(response);
  }

  public async post<TRequest, TResponse>(
    url: string,
    data?: TRequest,
    config?: AxiosRequestConfig,
  ): Promise<ApiResponse<TResponse>> {
    const response = await this.http.post<TResponse | ApiResponse<TResponse>>(
      url,
      data,
      config,
    );
    return this.normalizeResponse<TResponse>(response);
  }

  public async put<TRequest, TResponse>(
    url: string,
    data?: TRequest,
    config?: AxiosRequestConfig,
  ): Promise<ApiResponse<TResponse>> {
    const response = await this.http.put<TResponse | ApiResponse<TResponse>>(
      url,
      data,
      config,
    );
    return this.normalizeResponse<TResponse>(response);
  }

  public async patch<TRequest, TResponse>(
    url: string,
    data?: TRequest,
    config?: AxiosRequestConfig,
  ): Promise<ApiResponse<TResponse>> {
    const response = await this.http.patch<TResponse | ApiResponse<TResponse>>(
      url,
      data,
      config,
    );
    return this.normalizeResponse<TResponse>(response);
  }

  public async delete<T>(
    url: string,
    config?: AxiosRequestConfig,
  ): Promise<ApiResponse<T>> {
    const response = await this.http.delete<T | ApiResponse<T>>(url, config);
    return this.normalizeResponse<T>(response);
  }

  protected getAccessToken(): string | null {
    return window.localStorage.getItem(ACCESS_TOKEN_STORAGE_KEY);
  }

  private buildBaseUrl(resourcePath: string): string {
    const normalizedResourcePath = resourcePath.replace(/^\/|\/$/g, "");
    return normalizedResourcePath
      ? `${EnvConfig.apiBaseUrl}/${normalizedResourcePath}`
      : EnvConfig.apiBaseUrl;
  }

  private setupInterceptors(): void {
    this.http.interceptors.request.use(
      (config: InternalAxiosRequestConfig): InternalAxiosRequestConfig => {
        const token = this.getAccessToken();

        if (token) {
          config.headers.set("Authorization", `Bearer ${token}`);
        }

        return config;
      },
    );

    this.http.interceptors.response.use(
      (response: AxiosResponse): AxiosResponse => response,
      (error: AxiosError<ApiErrorBody>): Promise<never> => {
        if (EnvConfig.enableLogs) {
          this.logError(error);
        }

        return Promise.reject(error);
      },
    );
  }

  private normalizeResponse<T>(
    response: AxiosResponse<T | ApiResponse<T>>,
  ): ApiResponse<T> {
    if (this.isApiResponse<T>(response.data)) {
      return response.data;
    }

    return {
      data: response.data,
      success: response.status >= 200 && response.status < 300,
      statusCode: response.status,
    };
  }

  private isApiResponse<T>(value: T | ApiResponse<T>): value is ApiResponse<T> {
    return (
      typeof value === "object" &&
      value !== null &&
      "data" in value &&
      "success" in value &&
      "statusCode" in value
    );
  }

  private logError(error: AxiosError<ApiErrorBody>): void {
    const status = error.response?.status;
    const method = error.config?.method?.toUpperCase();
    const url = error.config?.url;
    const message = error.response?.data?.message ?? error.message;

    console.error("[API Error]", {
      method,
      url,
      status,
      message,
      errors: error.response?.data?.errors,
    });
  }
}
