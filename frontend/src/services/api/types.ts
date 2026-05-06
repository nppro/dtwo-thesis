import type { AxiosRequestConfig } from "axios";

export interface ApiResponse<T> {
  readonly data: T;
  readonly success: boolean;
  readonly statusCode: number;
  readonly message?: string;
  readonly errors?: Record<string, readonly string[]>;
}

export interface IHttpClient {
  get<T>(url: string, config?: AxiosRequestConfig): Promise<ApiResponse<T>>;
  post<TRequest, TResponse>(
    url: string,
    data?: TRequest,
    config?: AxiosRequestConfig,
  ): Promise<ApiResponse<TResponse>>;
  put<TRequest, TResponse>(
    url: string,
    data?: TRequest,
    config?: AxiosRequestConfig,
  ): Promise<ApiResponse<TResponse>>;
  patch<TRequest, TResponse>(
    url: string,
    data?: TRequest,
    config?: AxiosRequestConfig,
  ): Promise<ApiResponse<TResponse>>;
  delete<T>(url: string, config?: AxiosRequestConfig): Promise<ApiResponse<T>>;
}

export interface ApiErrorBody {
  readonly message?: string;
  readonly errors?: Record<string, readonly string[]>;
}
