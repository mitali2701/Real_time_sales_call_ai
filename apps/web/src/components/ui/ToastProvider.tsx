import { AlertTriangle, CheckCircle2, Info, X, XCircle } from "lucide-react";
import {
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  ToastContext,
  type ToastContextValue,
  type ToastItem,
  type ToastTone,
} from "./toast-context";

const TONE_STYLES: Record<ToastTone, string> = {
  success: "border-[#a7e9d7] bg-[#fffdf9] text-[#1c1726] shadow-xl ring-1 ring-[#0f766e]/15",
  info: "border-[#d9c7ff] bg-[#fffdf9] text-[#1c1726] shadow-xl ring-1 ring-[#6d28d9]/15",
  warning: "border-[#f7dca2] bg-[#fffdf9] text-[#1c1726] shadow-xl ring-1 ring-[#d97706]/20",
  error: "border-[#f8c2ba] bg-[#fffdf9] text-[#1c1726] shadow-xl ring-1 ring-[#dc4a38]/20",
};

const TONE_ICONS: Record<ToastTone, typeof CheckCircle2> = {
  success: CheckCircle2,
  info: Info,
  warning: AlertTriangle,
  error: XCircle,
};

const ICON_COLORS: Record<ToastTone, string> = {
  success: "bg-[#e9fbf6] text-[#0f766e]",
  info: "bg-[#f4efff] text-[#6d28d9]",
  warning: "bg-[#fef6e4] text-[#b45309]",
  error: "bg-[#fff0ed] text-[#dc4a38]",
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const timersRef = useRef<Map<string, ReturnType<typeof setTimeout>>>(new Map());

  useEffect(() => {
    const timers = timersRef.current;
    return () => {
      for (const timer of timers.values()) {
        clearTimeout(timer);
      }
      timers.clear();
    };
  }, []);

  const dismiss = useCallback((id: string) => {
    const existing = timersRef.current.get(id);
    if (existing) {
      clearTimeout(existing);
      timersRef.current.delete(id);
    }
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const pushToast = useCallback(
    (toast: Omit<ToastItem, "id">) => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      setToasts((prev) => [...prev.slice(-3), { ...toast, id }]);
      const timer = setTimeout(() => {
        dismiss(id);
      }, 4500);
      timersRef.current.set(id, timer);
    },
    [dismiss],
  );

  const value = useMemo<ToastContextValue>(
    () => ({
      pushToast,
      success: (title, description) => pushToast({ tone: "success", title, description }),
      info: (title, description) => pushToast({ tone: "info", title, description }),
      warning: (title, description) => pushToast({ tone: "warning", title, description }),
      error: (title, description) => pushToast({ tone: "error", title, description }),
    }),
    [pushToast],
  );

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div
        role="region"
        aria-live="polite"
        aria-label="Workspace notifications"
        className="pointer-events-none fixed inset-x-4 bottom-4 z-50 flex flex-col gap-2 sm:inset-x-auto sm:right-4 sm:w-full sm:max-w-sm"
      >
        {toasts.map((item) => {
          const Icon = TONE_ICONS[item.tone];
          return (
            <div
              key={item.id}
              role="status"
              className={`pointer-events-auto flex items-start gap-3 rounded-2xl border p-3.5 text-sm ${TONE_STYLES[item.tone]}`}
            >
              <span
                className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-lg ${ICON_COLORS[item.tone]}`}
                aria-hidden="true"
              >
                <Icon className="h-4 w-4" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="font-semibold text-[#1c1726]">{item.title}</p>
                {item.description ? (
                  <p className="mt-0.5 text-xs leading-relaxed text-[#554c66]">{item.description}</p>
                ) : null}
              </div>
              <button
                type="button"
                aria-label="Dismiss notification"
                onClick={() => dismiss(item.id)}
                className="rounded-lg p-1 text-[#716784] transition hover:bg-[#f3efe8] hover:text-[#1c1726]"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}
