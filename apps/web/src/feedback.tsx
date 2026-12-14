import React, { createContext, useCallback, useContext, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { CheckCircle2, AlertTriangle, Info, X } from 'lucide-react';

/* ─────────────────────────────────────────────────────────────
   Toasts and confirmation dialogs.

   Native alert()/confirm() are blocking, unstyled and look nothing like the
   studio. Everything here is in-app, accessible, non-blocking and dismissible.
   ───────────────────────────────────────────────────────────── */

export type ToastTone = 'success' | 'error' | 'info';

interface Toast {
  id: number;
  tone: ToastTone;
  message: string;
}

interface ConfirmOptions {
  title: string;
  message?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  /** Paints the confirm button red for destructive actions. */
  danger?: boolean;
}

interface FeedbackApi {
  toast: (message: string, tone?: ToastTone) => void;
  success: (message: string) => void;
  error: (message: string) => void;
  info: (message: string) => void;
  confirm: (options: ConfirmOptions) => Promise<boolean>;
}

const FeedbackContext = createContext<FeedbackApi | null>(null);

const TOAST_LIFETIME_MS = 4500;

const TOAST_STYLES: Record<ToastTone, { icon: React.ComponentType<{ className?: string }>; ring: string; text: string }> = {
  success: { icon: CheckCircle2, ring: 'border-emerald-500/40 bg-emerald-500/10', text: 'text-emerald-300' },
  error: { icon: AlertTriangle, ring: 'border-rose-500/40 bg-rose-500/10', text: 'text-rose-300' },
  info: { icon: Info, ring: 'border-sky-500/40 bg-sky-500/10', text: 'text-sky-300' },
};

export const FeedbackProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [dialog, setDialog] = useState<ConfirmOptions | null>(null);
  const resolverRef = useRef<((value: boolean) => void) | null>(null);
  const nextId = useRef(1);

  const dismiss = useCallback((id: number) => {
    setToasts((current) => current.filter((t) => t.id !== id));
  }, []);

  const toast = useCallback((message: string, tone: ToastTone = 'info') => {
    const id = nextId.current++;
    setToasts((current) => [...current.slice(-3), { id, tone, message }]);
    window.setTimeout(() => dismiss(id), TOAST_LIFETIME_MS);
  }, [dismiss]);

  const success = useCallback((message: string) => toast(message, 'success'), [toast]);
  const error = useCallback((message: string) => toast(message, 'error'), [toast]);
  const info = useCallback((message: string) => toast(message, 'info'), [toast]);

  const confirm = useCallback((options: ConfirmOptions) => {
    return new Promise<boolean>((resolve) => {
      resolverRef.current = resolve;
      setDialog(options);
    });
  }, []);

  const settle = useCallback((value: boolean) => {
    resolverRef.current?.(value);
    resolverRef.current = null;
    setDialog(null);
  }, []);

  return (
    <FeedbackContext.Provider value={{ toast, success, error, info, confirm }}>
      {children}

      {typeof document !== 'undefined' &&
        createPortal(
          <>
            <div className="pointer-events-none fixed inset-x-0 bottom-4 z-[60] flex flex-col items-center gap-2 px-4 sm:bottom-6">
              {toasts.map((t) => {
                const style = TOAST_STYLES[t.tone];
                const Icon = style.icon;
                return (
                  <div
                    key={t.id}
                    role="status"
                    className={`pointer-events-auto flex w-full max-w-md items-start gap-2.5 rounded-xl border px-3.5 py-2.5 text-sm shadow-lg backdrop-blur ${style.ring}`}
                  >
                    <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${style.text}`} />
                    <p className="flex-1 leading-snug text-slate-100">{t.message}</p>
                    <button
                      type="button"
                      onClick={() => dismiss(t.id)}
                      aria-label="Dismiss"
                      className="shrink-0 rounded-md p-0.5 text-dim hover:text-white"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                );
              })}
            </div>

            {dialog && (
              <div
                className="fixed inset-0 z-[70] flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
                role="dialog"
                aria-modal="true"
                onClick={() => settle(false)}
              >
                <div
                  className="w-full max-w-sm overflow-hidden rounded-2xl border border-line bg-panel shadow-2xl"
                  onClick={(e) => e.stopPropagation()}
                >
                  <div className="px-5 pt-5">
                    <h2 className="font-display text-base font-bold text-white">{dialog.title}</h2>
                    {dialog.message && (
                      <p className="mt-2 text-sm leading-relaxed text-dim">{dialog.message}</p>
                    )}
                  </div>
                  <div className="mt-5 flex justify-end gap-2 border-t border-line bg-panel2/60 px-4 py-3">
                    <button
                      type="button"
                      onClick={() => settle(false)}
                      className="rounded-xl border border-line bg-panel px-3.5 py-2 text-xs font-semibold text-dim transition-colors hover:text-white"
                    >
                      {dialog.cancelLabel || 'Cancel'}
                    </button>
                    <button
                      type="button"
                      autoFocus
                      onClick={() => settle(true)}
                      className={`rounded-xl px-3.5 py-2 text-xs font-bold transition-colors ${
                        dialog.danger
                          ? 'bg-rose-500/90 text-white hover:bg-rose-500'
                          : 'bg-tally text-white hover:bg-tally-dim'
                      }`}
                    >
                      {dialog.confirmLabel || 'Confirm'}
                    </button>
                  </div>
                </div>
              </div>
            )}
          </>,
          document.body,
        )}
    </FeedbackContext.Provider>
  );
};

/** Access toasts + confirm dialogs. Safe to call only inside FeedbackProvider. */
export const useFeedback = (): FeedbackApi => {
  const ctx = useContext(FeedbackContext);
  if (!ctx) {
    throw new Error('useFeedback must be used inside <FeedbackProvider>');
  }
  return ctx;
};
