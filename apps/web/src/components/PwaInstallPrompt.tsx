import React, { useEffect, useState } from 'react';
import { Download, Share, X, Smartphone } from 'lucide-react';

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed'; platform: string }>;
}

const DISMISS_KEY = 'klypa.pwa.dismissedAt';
const DISMISS_TTL_MS = 7 * 24 * 60 * 60 * 1000; // 7 days

const isStandalone = (): boolean => {
  if (typeof window === 'undefined') return false;
  return (
    window.matchMedia('(display-mode: standalone)').matches ||
    (window.navigator as Navigator & { standalone?: boolean }).standalone === true
  );
};

const isIosSafari = (): boolean => {
  if (typeof window === 'undefined') return false;
  const ua = window.navigator.userAgent;
  const isIos = /iPad|iPhone|iPod/.test(ua);
  const isSafari = /Safari/.test(ua) && !/CriOS|FxiOS|OPiOS|EdgiOS/.test(ua);
  return isIos && isSafari;
};

const wasRecentlyDismissed = (): boolean => {
  try {
    const raw = localStorage.getItem(DISMISS_KEY);
    if (!raw) return false;
    const ts = Number(raw);
    return Number.isFinite(ts) && Date.now() - ts < DISMISS_TTL_MS;
  } catch {
    return false;
  }
};

export const PwaInstallPrompt: React.FC = () => {
  const [deferredPrompt, setDeferredPrompt] = useState<BeforeInstallPromptEvent | null>(null);
  const [showIosTip, setShowIosTip] = useState(false);
  const [visible, setVisible] = useState(false);
  const [installing, setInstalling] = useState(false);

  useEffect(() => {
    if (isStandalone() || wasRecentlyDismissed()) return;

    const handleBeforeInstall = (event: Event) => {
      event.preventDefault();
      setDeferredPrompt(event as BeforeInstallPromptEvent);
      setShowIosTip(false);
      setVisible(true);
    };

    const handleInstalled = () => {
      setDeferredPrompt(null);
      setShowIosTip(false);
      setVisible(false);
    };

    window.addEventListener('beforeinstallprompt', handleBeforeInstall);
    window.addEventListener('appinstalled', handleInstalled);

    let iosTimer: number | undefined;
    if (isIosSafari()) {
      iosTimer = window.setTimeout(() => {
        if (!isStandalone() && !wasRecentlyDismissed()) {
          setShowIosTip(true);
          setVisible(true);
        }
      }, 2500);
    }

    return () => {
      window.removeEventListener('beforeinstallprompt', handleBeforeInstall);
      window.removeEventListener('appinstalled', handleInstalled);
      if (iosTimer) window.clearTimeout(iosTimer);
    };
  }, []);

  const dismiss = () => {
    try {
      localStorage.setItem(DISMISS_KEY, String(Date.now()));
    } catch {
      /* ignore storage errors */
    }
    setVisible(false);
  };

  const handleInstall = async () => {
    if (!deferredPrompt) return;
    setInstalling(true);
    try {
      await deferredPrompt.prompt();
      const choice = await deferredPrompt.userChoice;
      if (choice.outcome === 'accepted') {
        setVisible(false);
      } else {
        dismiss();
      }
      setDeferredPrompt(null);
    } finally {
      setInstalling(false);
    }
  };

  if (!visible) return null;

  return (
    <div
      role="dialog"
      aria-label="Install Klypa app"
      className="fixed bottom-20 left-3 right-3 sm:bottom-5 sm:left-auto sm:right-5 sm:w-[360px] z-50 rounded-2xl border border-line bg-surface/95 backdrop-blur-xl shadow-2xl p-4 animate-in fade-in slide-in-from-bottom-4 duration-300"
    >
      <div className="flex items-start gap-3">
        <div className="w-11 h-11 rounded-xl bg-accent/15 border border-accent/30 flex items-center justify-center shrink-0 overflow-hidden">
          <img
            src="/icon-192.png"
            alt="Klypa"
            className="w-full h-full object-cover"
          />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-start justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-ink leading-tight">Install Klypa</h3>
              <p className="text-xs text-muted mt-0.5 leading-snug">
                {showIosTip
                  ? 'Add Klypa to your Home Screen for quick, full-screen access.'
                  : 'Get faster access, full-screen viewing, and an app icon on your device.'}
              </p>
            </div>
            <button
              type="button"
              onClick={dismiss}
              aria-label="Close install prompt"
              className="p-1 -m-1 rounded-lg text-faint hover:text-ink hover:bg-surface2 transition-colors"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          {showIosTip ? (
            <div className="mt-3 flex items-center gap-2 rounded-xl bg-surface2 border border-line px-3 py-2 text-[11px] text-muted">
              <Smartphone className="w-4 h-4 text-accent shrink-0" />
              <span>
                Tap <Share className="w-3.5 h-3.5 inline-block mx-0.5 -mt-0.5 text-ink" />{' '}
                <strong className="text-ink font-medium">Share</strong>, then{' '}
                <strong className="text-ink font-medium">Add to Home Screen</strong>.
              </span>
            </div>
          ) : (
            <div className="mt-3 flex items-center gap-2">
              <button
                type="button"
                onClick={handleInstall}
                disabled={installing}
                className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-xl bg-accent hover:bg-accent/90 text-white text-xs font-semibold px-3.5 py-2 transition-colors disabled:opacity-60"
              >
                <Download className="w-3.5 h-3.5" />
                {installing ? 'Installing...' : 'Install App'}
              </button>
              <button
                type="button"
                onClick={dismiss}
                className="rounded-xl border border-line bg-surface2 hover:bg-surface3 text-muted hover:text-ink text-xs font-medium px-3 py-2 transition-colors"
              >
                Not now
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
