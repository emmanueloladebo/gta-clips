import React, { useState, useEffect, useRef } from 'react';
import { LogOut } from 'lucide-react';
import { api, getAuthToken, removeAuthToken } from './api';
import { Streamer, Clip, Candidate, DestinationAccount, PublishJob, StorageUsage, SystemMetrics, CostReport, HealthStatus, AiModelSettings, UserProfile, PlatformStatus } from './types';
import { Header } from './components/Header';
import { Sidebar } from './components/Sidebar';
import { BillingView } from './components/BillingView';
import { PricingPage } from './components/PricingPage';
import { CheckoutResult } from './components/CheckoutResult';
import { AdminBillingView } from './components/AdminBillingView';
import { AdminHub } from './components/AdminHub';
import { TeamView } from './components/TeamView';
import { SystemView } from './components/SystemView';
import { OverviewView } from './components/OverviewView';
import { StreamersView } from './components/StreamersView';
import { CollectionsView } from './components/CollectionsView';
import { ReviewView } from './components/ReviewView';
import { SegmentsView } from './components/SegmentsView';
import { GuideView } from './components/GuideView';
import { OperationsView } from './components/OperationsView';
import { TrustPage, TrustPageKey, TRUST_PAGE_KEYS } from './components/TrustPages';
import { PublishingView } from './components/PublishingView';
import { StorageView } from './components/StorageView';
import { SettingsView } from './components/SettingsView';
import { LoginModal } from './components/LoginModal';
import { ChangelogModal, CHANGELOG_STORAGE_KEY, CHANGELOG_STORAGE_KEY_LEGACY, CHANGELOG_VERSION } from './components/ChangelogModal';
import { ChristmasOverlay } from './components/ChristmasOverlay';
import { PwaInstallPrompt } from './components/PwaInstallPrompt';
import { ThemeToggle, Theme } from './components/ThemeToggle';
import { Badge } from './ui';

const THEME_KEY = 'klypa.theme';
const LEGACY_THEME_KEY = 'clipstudio.theme';

const readTheme = (): Theme => {
  try {
    const saved = localStorage.getItem(THEME_KEY) || localStorage.getItem(LEGACY_THEME_KEY);
    return saved === 'light' ? 'light' : 'dark';
  } catch {
    return 'dark';
  }
};

interface CheckoutCallback {
  outcome: 'success' | 'failed';
  itemType: 'plan' | 'addon' | null;
  itemCode: string | null;
}

const readCheckoutCallback = (): CheckoutCallback | null => {
  const params = new URLSearchParams(window.location.search);
  const value = (params.get('billing') || '').toLowerCase();
  const outcome: CheckoutCallback['outcome'] | null =
    value === 'success'
      ? 'success'
      : value === 'failed' || value === 'failure' || value === 'cancelled' || value === 'cancel'
        ? 'failed'
        : null;
  if (!outcome) return null;
  const rawItem = (params.get('item') || '').toLowerCase();
  const itemType = rawItem === 'plan' || rawItem === 'addon' ? rawItem : null;
  const itemCode = itemType ? (params.get('code') || '').trim() || null : null;
  return { outcome, itemType, itemCode };
};

const clearCheckoutCallbackParams = () => {
  const url = new URL(window.location.href);
  url.searchParams.delete('billing');
  url.searchParams.delete('item');
  url.searchParams.delete('code');
  window.history.replaceState({}, '', url.toString());
};

// Public trust pages use hash routes so the existing static SPA mount can
// serve them without adding server-side catch-all routing.
const readTrustPage = (): TrustPageKey | null => {
  const hash = window.location.hash.split('?')[0].toLowerCase();
  const key = hash.startsWith('#/') ? hash.slice(2) : '';
  return (TRUST_PAGE_KEYS as string[]).includes(key) ? (key as TrustPageKey) : null;
};

const clearTrustHash = () => {
  const url = new URL(window.location.href);
  if (!url.hash) return;
  url.hash = '';
  window.history.replaceState({}, '', url.toString());
};

export const App: React.FC = () => {
  const [theme, setTheme] = useState<Theme>(readTheme);
  const [isAuthenticated, setIsAuthenticated] = useState<boolean>(Boolean(getAuthToken()));
  const [currentUser, setCurrentUser] = useState<UserProfile | null>(null);
  const [booting, setBooting] = useState<boolean>(true);
  // Public pricing is shown before sign-in; the login modal is one step in.
  const [showPricing, setShowPricing] = useState<boolean>(true);
  const [showLogin, setShowLogin] = useState<boolean>(false);
  const [referralCode, setReferralCode] = useState<string>(
    () => new URLSearchParams(window.location.search).get('ref') || ''
  );
  // Set when the payment provider sends the customer back from checkout.
  const [checkoutOutcome, setCheckoutOutcome] = useState<CheckoutCallback | null>(
    readCheckoutCallback,
  );
  const [currentTab, setCurrentTab] = useState<string>('overview');
  const [trustPage, setTrustPage] = useState<TrustPageKey | null>(readTrustPage);
  const [mobileMenuOpen, setMobileMenuOpen] = useState<boolean>(false);
  const [reviewClipId, setReviewClipId] = useState<number | null>(null);
  const [changelogOpen, setChangelogOpen] = useState<boolean>(() => {
    try {
      const seen =
        localStorage.getItem(CHANGELOG_STORAGE_KEY) ??
        localStorage.getItem(CHANGELOG_STORAGE_KEY_LEGACY);
      return seen !== CHANGELOG_VERSION;
    } catch {
      return false;
    }
  });

  const handleCloseChangelog = () => {
    setChangelogOpen(false);
    try {
      localStorage.setItem(CHANGELOG_STORAGE_KEY, CHANGELOG_VERSION);
    } catch {
      // ignore storage errors
    }
  };

  // Core Data States
  const [streamers, setStreamers] = useState<Streamer[]>([]);
  const [clips, setClips] = useState<Clip[]>([]);
  const [trialHiddenClips, setTrialHiddenClips] = useState<number>(0);
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [destinations, setDestinations] = useState<DestinationAccount[]>([]);
  const [jobs, setJobs] = useState<PublishJob[]>([]);
  const [storage, setStorage] = useState<StorageUsage | null>(null);
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [platformStatus, setPlatformStatus] = useState<PlatformStatus | null>(null);
  const [metrics, setMetrics] = useState<SystemMetrics | null>(null);
  const [costReport, setCostReport] = useState<CostReport | null>(null);
  const [autoPostEnabled, setAutoPostEnabled] = useState<boolean>(false);
  const [aiSettings, setAiSettings] = useState<AiModelSettings | null>(null);

  useEffect(() => {
    const onHashChange = () => {
      const next = readTrustPage();
      setTrustPage(next);
      if (next) window.scrollTo(0, 0);
    };
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  const closeTrustPage = () => {
    clearTrustHash();
    setTrustPage(null);
  };

  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle('dark', theme === 'dark');
    root.style.colorScheme = theme;
    try {
      localStorage.setItem(THEME_KEY, theme);
    } catch {
      /* private mode — theme still applies for this session */
    }
  }, [theme]);

  const fetchInFlightRef = useRef(false);
  const fetchQueuedRef = useRef(false);

  const loadData = async () => {
    try {
      // Always re-read the profile first: it carries the access grant, so an
      // expired trial is caught on the next poll instead of lingering.
      let me: UserProfile | null = null;
      try {
        me = await api.getMe();
        setCurrentUser(me);
      } catch (err: any) {
        const message = String(err?.message || '');
        if (/trial has ended|Authentication required|Inactive user|Could not validate credentials/i.test(message)) {
          removeAuthToken();
          setCurrentUser(null);
          setIsAuthenticated(false);
          return;
        }
        // Transient failure: keep the session, skip this refresh.
        return;
      }

      // Expired clippers stay signed in only to see billing and pay. Working
      // endpoints are locked server-side, so do not call them from here.
      if (!me.is_admin && me.access_expired) {
        setStreamers([]);
        setClips([]);
        setTrialHiddenClips(0);
        setCandidates([]);
        setPlatformStatus(null);
        return;
      }

      // Everything a clipper is allowed to read.
      const core = await Promise.allSettled([
        api.getStreamers(),
        api.getClips(),
        api.getCandidates(),
        api.getPlatformStatus(),
      ]);
      const [streamersData, clipsData, candidatesData, statusData] = core;
      if (streamersData.status === 'fulfilled') setStreamers(streamersData.value);
      if (clipsData.status === 'fulfilled') {
        setClips(clipsData.value.clips);
        setTrialHiddenClips(clipsData.value.hiddenCount);
      }
      if (candidatesData.status === 'fulfilled') setCandidates(candidatesData.value);
      if (statusData.status === 'fulfilled') setPlatformStatus(statusData.value);

      // Operator-only data. Skipped entirely for clippers so the browser never
      // fires requests that would be refused.
      if (!me.is_admin) return;

      const [
        destinationsData,
        jobsData,
        storageData,
        healthData,
        metricsData,
        costData,
        autoPostData,
        aiSettingsData,
      ] = await Promise.allSettled([
        api.getDestinations(),
        api.getPublishJobs(),
        api.getStorageUsage(),
        api.getHealth(),
        api.getMetrics(),
        api.getCostReport(),
        api.getAutoPostStatus(),
        api.getAiModelSettings(),
      ]);

      if (destinationsData.status === 'fulfilled') setDestinations(destinationsData.value);
      if (jobsData.status === 'fulfilled') setJobs(jobsData.value);
      if (storageData.status === 'fulfilled') setStorage(storageData.value);
      if (healthData.status === 'fulfilled') setHealth(healthData.value);
      if (metricsData.status === 'fulfilled') setMetrics(metricsData.value);
      if (costData.status === 'fulfilled') setCostReport(costData.value);
      if (autoPostData.status === 'fulfilled') setAutoPostEnabled(autoPostData.value.auto_post_enabled);
      if (aiSettingsData.status === 'fulfilled') setAiSettings(aiSettingsData.value);
    } catch (err) {
      console.error('Fetch error:', err);
    }
  };

  // One refresh at a time: on a slow connection the 10-second poll could
  // otherwise stack overlapping full-dashboard fetches. Action-triggered
  // refreshes queue one follow-up instead of being lost.
  const fetchData = async (queueIfBusy = true) => {
    if (!isAuthenticated) return;
    if (fetchInFlightRef.current) {
      if (queueIfBusy) fetchQueuedRef.current = true;
      return;
    }
    fetchInFlightRef.current = true;
    try {
      await loadData();
      while (fetchQueuedRef.current) {
        fetchQueuedRef.current = false;
        await loadData();
      }
    } finally {
      fetchInFlightRef.current = false;
      setBooting(false);
    }
  };

  useEffect(() => {
    if (!isAuthenticated) return;
    fetchData();
    const tick = () => {
      // Skip background refreshes while the tab is hidden (or a refresh is still
      // running) so we do not keep polling or re-fetching media when nobody is
      // looking.
      if (document.visibilityState === 'visible') fetchData(false);
    };
    const interval = setInterval(tick, 10000); // 10s auto refresh
    const onVisibility = () => {
      if (document.visibilityState === 'visible') fetchData(false);
    };
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      clearInterval(interval);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [isAuthenticated]);

  const handleLogin = async (user: string, pass: string) => {
    await api.login(user, pass);
    setIsAuthenticated(true);
    fetchData();
  };

  const handleLogout = () => {
    // Best effort: record the logout before the token is dropped.
    api.logout().catch(() => undefined);
    removeAuthToken();
    setCurrentUser(null);
    setPlatformStatus(null);
    setIsAuthenticated(false);
  };

  const handleAddStreamer = async (data: any) => {
    await api.addStreamer(data);
    await fetchData();
  };

  const handleCheckLive = async (id: number) => {
    await api.checkStreamerLive(id);
    await fetchData();
  };

  const handleToggleStreamerRecording = async (id: number) => {
    await api.toggleStreamerRecording(id);
    await fetchData();
  };

  const handleInstantCapture = async (id: number) => {
    await api.triggerInstantCapture(id, 60);
    await fetchData();
  };

  const handleUpdateStreamer = async (id: number, data: Partial<Streamer>) => {
    await api.updateStreamer(id, data);
    await fetchData();
  };

  const handleDeleteStreamer = async (id: number) => {
    await api.deleteStreamer(id);
    await fetchData();
  };

  const handleUpdatePermission = async (id: number, data: any) => {
    await api.updatePermission(id, data);
    await fetchData();
  };

  const handleReviewClip = async (id: number, action: 'approve' | 'reject', meta?: any) => {
    await api.reviewClip(id, action, meta);
    await fetchData();
  };

  const handleDeleteClips = async (ids: number[]) => {
    const result = await api.deleteClips(ids);
    await fetchData();
    return result;
  };

  const handleReRenderClip = async (
    id: number,
    headline: string,
    caption?: string,
    tags?: string,
    layout?: string,
    headlineStyle?: string,
    editStyle?: string,
  ) => {
    const updated = await api.reRenderClip(id, headline, caption, tags, layout, headlineStyle, editStyle);
    await fetchData();
    return updated;
  };

  const handleBulkApproveClips = async (ids: number[]) => {
    const result = await api.bulkApproveClips(ids);
    await fetchData();
    return result;
  };

  const handleBulkReRenderClips = async (ids: number[], layout: string) => {
    const res = await api.bulkReRenderClips(ids, layout);
    await fetchData();
    return res;
  };

  const handleAddDestination = async (data: any) => {
    await api.addDestination(data);
    await fetchData();
  };

  const handleDeleteDestination = async (id: number) => {
    await api.deleteDestination(id);
    await fetchData();
  };

  const handleSyncZernio = async () => {
    await api.syncZernioDestinations();
    await fetchData();
  };

  const handlePublishClip = async (clipId: number, destId: number) => {
    await api.publishClip(clipId, destId);
    await fetchData();
  };

  const handleRetryJob = async (jobId: number) => {
    await api.retryPublishJob(jobId);
    await fetchData();
  };

  const handleRefreshJob = async (jobId: number) => {
    await api.refreshPublishJob(jobId);
    await fetchData();
  };

  const handleTriggerCleanup = async () => {
    const res = await api.triggerCleanup();
    await fetchData();
    return res;
  };

  const handleToggleRouter = async () => {
    const updated = await api.toggleRouterEngine();
    setAiSettings(updated);
  };

  const handleUpdateAiSettings = async (data: Partial<AiModelSettings>) => {
    const updated = await api.updateAiModelSettings(data);
    setAiSettings(updated);
  };

  if (!isAuthenticated) {
    if (checkoutOutcome) {
      if (checkoutOutcome.outcome === 'success') {
        return (
          <LoginModal
            onLogin={handleLogin}
            theme={theme}
            onToggleTheme={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
            initialReferral={referralCode}
            notice="Sign in or create your account to submit your payment proof and activate your purchase."
            onSignedUp={() => {
              setReferralCode('');
              setCurrentTab('billing');
            }}
          />
        );
      }
      return (
        <CheckoutResult
          outcome="failed"
          itemType={checkoutOutcome.itemType}
          itemCode={checkoutOutcome.itemCode}
          onDone={() => {
            clearCheckoutCallbackParams();
            setCheckoutOutcome(null);
          }}
          onBuyPlan={() => {
            clearCheckoutCallbackParams();
            setCheckoutOutcome(null);
            setShowPricing(true);
            setShowLogin(false);
          }}
        />
      );
    }
    if (trustPage) {
      return (
        <TrustPage
          page={trustPage}
          isAuthenticated={false}
          onBack={closeTrustPage}
          onSignIn={() => {
            closeTrustPage();
            setShowLogin(true);
          }}
          theme={theme}
          onToggleTheme={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
        />
      );
    }
    // Public pricing is the first thing a visitor sees; sign-in is one click
    // away and a referral code from the URL is remembered for signup.
    if (showPricing && !showLogin) {
      return (
        <PricingPage
          isAuthenticated={false}
          onSignIn={() => setShowLogin(true)}
          theme={theme}
          onToggleTheme={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
        />
      );
    }
    return (
      <LoginModal
        onLogin={handleLogin}
        theme={theme}
        onToggleTheme={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
        onBackToPricing={() => { setShowLogin(false); setShowPricing(true); }}
        initialReferral={referralCode}
        onSignedUp={() => {
          setReferralCode('');
          setCurrentTab('streamers');
        }}
      />
    );
  }

  // One short gate so a clipper never sees admin chrome flash before their
  // profile arrives.
  if (booting && !currentUser) {
    return (
      <div className="app-canvas flex min-h-screen items-center justify-center">
        <div className="flex items-center gap-3 text-sm text-dim">
          <span className="h-4 w-4 animate-spin rounded-full border-2 border-line border-t-tally" />
          Loading your Klypa workspace…
        </div>
      </div>
    );
  }

  if (checkoutOutcome) {
    return (
      <CheckoutResult
        outcome={checkoutOutcome.outcome}
        itemType={checkoutOutcome.itemType}
        itemCode={checkoutOutcome.itemCode}
        onDone={() => {
          clearCheckoutCallbackParams();
          setCheckoutOutcome(null);
          setCurrentTab('billing');
          fetchData();
        }}
        onBuyPlan={() => {
          clearCheckoutCallbackParams();
          setCheckoutOutcome(null);
          setCurrentTab('billing');
        }}
      />
    );
  }

  if (trustPage) {
    return (
      <TrustPage
        page={trustPage}
        isAuthenticated
        onBack={closeTrustPage}
        onSignIn={() => undefined}
        theme={theme}
        onToggleTheme={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
      />
    );
  }

  const isAdmin = currentUser?.is_admin ?? false;
  const isTrial = Boolean(currentUser && !isAdmin && currentUser.access_type === 'trial');
  const billingOnly = Boolean(currentUser && !isAdmin && currentUser.access_expired);

  if (billingOnly) {
    return (
      <div className="app-canvas relative flex min-h-screen flex-col text-slate-100">
        <header className="flex h-[72px] shrink-0 items-center justify-between border-b border-line bg-panel px-4 sm:px-8">
          <div className="flex items-center gap-3">
            <span className="font-display text-lg font-bold tracking-tight text-white">Klypa</span>
            <Badge tone="warn">Billing only</Badge>
          </div>
          <div className="flex items-center gap-3">
            <ThemeToggle
              theme={theme}
              onToggle={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
            />
            <button
              type="button"
              onClick={handleLogout}
              className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-panel2 px-3 py-1.5 text-xs font-semibold text-dim transition-colors hover:border-lineS hover:text-white"
            >
              <LogOut className="h-3.5 w-3.5" /> Sign out
            </button>
          </div>
        </header>
        <main className="flex-1 px-4 pb-16 pt-6 sm:px-6 lg:px-8 lg:pt-8">
          <div className="mx-auto w-full max-w-5xl animate-fade-up">
            <BillingView />
          </div>
        </main>
      </div>
    );
  }

  const pendingClipsCount = clips.filter((c) => c.approval_status === 'pending_review').length;
  const liveStreamersCount = streamers.filter((s) => s.live_status === 'live').length;
  const sectionLabels: Record<string, string> = {
    overview: 'Overview',
    streamers: 'Streamers',
    collections: 'Collections',
    review: 'Review Station',
    segments: 'Segments',
    guide: 'Platform Guide',
    operations: 'Operations',
    admin: 'Admin',
    team: 'Team & access',
    system: 'System health',
    revenue: 'Revenue & billing',
    billing: 'Billing',
    publishing: 'Publishing',
    storage: 'Storage',
    settings: 'Settings',
  };
  const currentSection = sectionLabels[currentTab] || 'Workspace';

  return (
    <div className="app-canvas relative flex min-h-screen text-slate-100">
      <ChristmasOverlay />
      <PwaInstallPrompt />
      <Sidebar
        currentTab={currentTab}
        onTabChange={setCurrentTab}
        pendingClipsCount={pendingClipsCount}
        liveStreamersCount={liveStreamersCount}
        totalClipsCount={clips.length}
        isAdmin={isAdmin}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
        storage={storage}
        user={currentUser}
        onLogout={handleLogout}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <Header
          health={health}
          currentSection={currentSection}
          mobileMenuOpen={mobileMenuOpen}
          onToggleMobileMenu={() => setMobileMenuOpen((v) => !v)}
          liveCount={liveStreamersCount}
          theme={theme}
          onToggleTheme={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
        />

        <header className="hidden h-[72px] shrink-0 items-center justify-between border-b border-line bg-panel px-8 lg:flex xl:px-10">
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-faint">
              Workspace
            </p>
            <p className="mt-1 font-display text-sm font-semibold text-white">{currentSection}</p>
          </div>
          <div className="flex items-center gap-3">
            <span className="text-xs text-dim">Capture status</span>
            <Badge
              tone={liveStreamersCount > 0 ? 'tally' : 'neutral'}
              dot={liveStreamersCount > 0 ? 'bg-tally' : 'bg-faint'}
            >
              {liveStreamersCount > 0 ? `${liveStreamersCount} live` : 'Monitoring'}
            </Badge>
            <button
              type="button"
              onClick={() => setChangelogOpen(true)}
              className="rounded-xl border border-line bg-panel2 px-3 py-1.5 text-xs font-semibold text-dim transition-colors hover:border-lineS hover:text-white"
            >
              What&apos;s New
            </button>
            <ThemeToggle
              theme={theme}
              onToggle={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
            />
          </div>
        </header>

        <ChangelogModal open={isAuthenticated && changelogOpen} onClose={handleCloseChangelog} />

        <main className="flex-1 px-4 pb-24 pt-6 sm:px-6 lg:px-8 lg:pb-12 lg:pt-8 xl:px-10">
          <div className="mx-auto w-full max-w-[1560px] animate-fade-up" key={currentTab}>
            {currentTab === 'overview' && (
              <OverviewView
                metrics={metrics}
                costReport={costReport}
                storage={storage}
                streamers={streamers}
                clips={clips}
                candidates={candidates}
                platformStatus={platformStatus}
                onSelectTab={setCurrentTab}
                isAdmin={isAdmin}
                currentUser={currentUser}
                trialHiddenClips={trialHiddenClips}
              />
            )}

            {currentTab === 'streamers' && (
              <StreamersView
                streamers={streamers}
                onAddStreamer={handleAddStreamer}
                onCheckLive={handleCheckLive}
                onToggleRecording={handleToggleStreamerRecording}
                onInstantCapture={handleInstantCapture}
                onDeleteStreamer={handleDeleteStreamer}
                onUpdatePermission={handleUpdatePermission}
                onUpdateStreamer={handleUpdateStreamer}
                onRefresh={() => fetchData()}
                isAdmin={isAdmin}
                isTrial={isTrial}
              />
            )}

            {currentTab === 'collections' && (
              <CollectionsView
                streamers={streamers}
                clips={clips}
                onDeleteClips={handleDeleteClips}
                isAdmin={isAdmin}
                isTrial={isTrial}
                hiddenTrialClips={trialHiddenClips}
                onOpenBilling={() => setCurrentTab('billing')}
                onOpenInReview={(clipId) => {
                  setReviewClipId(clipId);
                  setCurrentTab('review');
                }}
              />
            )}

            {currentTab === 'review' && (
              <ReviewView
                clips={clips}
                initialClipId={reviewClipId}
                isAdmin={isAdmin}
                isTrial={isTrial}
                hiddenTrialClips={trialHiddenClips}
                onOpenBilling={() => setCurrentTab('billing')}
                onReviewClip={handleReviewClip}
                onReRenderClip={handleReRenderClip}
                onBulkReRenderClips={handleBulkReRenderClips}
                onBulkApproveClips={handleBulkApproveClips}
                onDeleteClips={handleDeleteClips}
              />
            )}

            {currentTab === 'segments' && (
              <SegmentsView
                streamers={streamers}
                onClipCreated={fetchData}
                isTrial={isTrial}
                onOpenBilling={() => setCurrentTab('billing')}
              />
            )}

            {currentTab === 'guide' && <GuideView />}

            {isAdmin && currentTab === 'revenue' && <AdminBillingView />}
            {currentTab === 'billing' && (isAdmin ? <BillingView /> : <BillingView />)}

            {isAdmin && currentTab === 'publishing' && (
              <PublishingView
                destinations={destinations}
                jobs={jobs}
                clips={clips}
                autoPostEnabled={autoPostEnabled}
                onAddDestination={handleAddDestination}
                onDeleteDestination={handleDeleteDestination}
                onSyncZernio={handleSyncZernio}
                onPublishClip={handlePublishClip}
                onRetryJob={handleRetryJob}
                onRefreshJob={handleRefreshJob}
              />
            )}

            {isAdmin && currentTab === 'storage' && (
              <StorageView storage={storage} onTriggerCleanup={handleTriggerCleanup} />
            )}

            {isAdmin && currentTab === 'admin' && (
              <AdminHub
                user={currentUser}
                health={health}
                streamerCount={streamers.length}
                onOpen={setCurrentTab}
              />
            )}

            {isAdmin && currentTab === 'operations' && <OperationsView />}

            {isAdmin && currentTab === 'team' && (
              <TeamView
                streamers={streamers}
                clips={clips}
                onOpenInReview={(clipId) => {
                  setReviewClipId(clipId);
                  setCurrentTab('review');
                }}
              />
            )}

            {isAdmin && currentTab === 'system' && (
              <SystemView health={health} aiSettings={aiSettings} onRefresh={fetchData} />
            )}

            {isAdmin && currentTab === 'settings' && (
              <SettingsView
                aiSettings={aiSettings}
                onToggleRouter={handleToggleRouter}
                onUpdateAiSettings={handleUpdateAiSettings}
              />
            )}
          </div>
        </main>
      </div>
    </div>
  );
};

export default App;
