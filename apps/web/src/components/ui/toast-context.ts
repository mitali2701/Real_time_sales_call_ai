import { createContext, useContext } from "react";

export type ToastTone = "success" | "info" | "warning" | "error";

export interface ToastItem {
  id: string;
  tone: ToastTone;
  title: string;
  description?: string;
}

export interface ToastContextValue {
  pushToast: (toast: Omit<ToastItem, "id">) => void;
  success: (title: string, description?: string) => void;
  info: (title: string, description?: string) => void;
  warning: (title: string, description?: string) => void;
  error: (title: string, description?: string) => void;
}

const NOOP = () => {};

const DEFAULT_CONTEXT: ToastContextValue = {
  pushToast: NOOP,
  success: NOOP,
  info: NOOP,
  warning: NOOP,
  error: NOOP,
};

export const ToastContext = createContext<ToastContextValue>(DEFAULT_CONTEXT);

export function useToast(): ToastContextValue {
  return useContext(ToastContext);
}
