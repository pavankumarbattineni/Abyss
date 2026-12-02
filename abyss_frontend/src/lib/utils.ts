import { clsx, type ClassValue } from "clsx"
import { twMerge } from "tailwind-merge"
import { AxiosError } from "axios"

import type { ApiError } from "@/lib/axios"

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

/** A name the API refused as taken (409), with the name that was sent: its field shows the message until the name changes. */
export interface NameConflict {
  name: string;
  message: string;
}

export function nameConflictFrom(error: unknown, name: string): NameConflict | null {
  if (!(error instanceof AxiosError) || error.response?.status !== 409) return null;
  return { name, message: getApiErrorMessage(error, "This name is already taken.") };
}

export function getApiErrorMessage(error: unknown, fallback: string): string {
  if (!(error instanceof AxiosError)) return fallback

  const data = error.response?.data as ApiError | undefined
  if (data?.message) return data.message

  if (typeof data?.detail === "string") return data.detail
  if (Array.isArray(data?.detail) && data.detail.length > 0) {
    return data.detail.map((item) => item.msg).join(", ")
  }

  return fallback
}
