import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  BookOpen,
  CheckCircle2,
  Clock,
  ExternalLink,
  FileText,
  HelpCircle,
  Info,
  Loader2,
  MessageCircle,
  RotateCcw,
  ShieldCheck,
  Timer,
} from 'lucide-react';
import { api } from '../api';
import type { PlatformStatus } from '../types';
import { Logo } from './Logo';
import { PlatformStatusPanel } from './PlatformStatusPanel';
import { ThemeToggle, Theme } from './ThemeToggle';
import { cardCls } from '../ui';
import {
  SUPPORT_RESPONSE_COPY,
  SUPPORT_WHATSAPP_DISPLAY,
  SUPPORT_WHATSAPP_URL,
} from '../support';

export type TrustPageKey =
  | 'about'
  | 'retention'
  | 'terms'
  | 'refunds'
  | 'support'
  | 'status';

export const TRUST_PAGE_KEYS: TrustPageKey[] = [
  'about',
  'retention',
  'terms',
  'refunds',
  'support',
  'status',
];

const PAGE_NAV: { key: TrustPageKey; label: string }[] = [
  { key: 'about', label: 'About' },
  { key: 'retention', label: '24-hour retention' },
  { key: 'terms', label: 'Terms' },
  { key: 'refunds', label: 'Refunds' },
  { key: 'support', label: 'Support' },
  { key: 'status', label: 'Status' },
];

const LAST_UPDATED = '25 December 2026';

interface TrustPageProps {
  page: TrustPageKey;
  isAuthenticated: boolean;
  onBack: () => void;
  onSignIn: () => void;
  theme?: Theme;
  onToggleTheme?: () => void;
}

const PageIntro: React.FC<{
  eyebrow: string;
  title: string;
  lead?: string;
  icon: React.ComponentType<{ className?: string }>;
}> = ({ eyebrow, title, lead, icon: Icon }) => (
  <header className="border-b border-line pb-6">
    <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.18em] text-tally">
      <span className="flex h-5 w-5 items-center justify-center rounded-md border border-tally/25 bg-tally/10">
        <Icon className="h-3 w-3" />
      </span>
      {eyebrow}
    </div>
    <h1 className="mt-3 font-display text-2xl font-bold leading-tight tracking-tight text-white sm:text-3xl">
      {title}
    </h1>
    {lead && <p className="mt-3 max-w-2xl text-sm leading-relaxed text-dim">{lead}</p>}
  </header>
);

const Block: React.FC<{
  title: string;
  children: React.ReactNode;
}> = ({ title, children }) => (
  <section className={`${cardCls} p-5 sm:p-6`}>
    <h2 className="font-display text-base font-semibold text-white">{title}</h2>
    <div className="mt-2.5 space-y-2.5 text-xs leading-relaxed text-dim sm:text-[13px]">
      {children}
    </div>
  </section>
);

const Bullets: React.FC<{ items: string[] }> = ({ items }) => (
  <ul className="space-y-2">
    {items.map((item) => (
      <li key={item} className="flex items-start gap-2.5">
        <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-tally" />
        <span>{item}</span>
      </li>
    ))}
  </ul>
);

const AboutPage: React.FC = () => (
  <div className="space-y-4">
    <PageIntro
      icon={Info}
      eyebrow="About Klypa"
      title="A small, new clipping platform built for real streams."
      lead="Klypa watches streamers, records their live streams, finds moments worth posting and turns them into clips you can review and download."
    />
    <Block title="Where we are right now">
      <p>
        Klypa launched recently. It is still a young product, and we would rather say that plainly
        than pretend to be bigger than we are. The core loop works: streams are captured, moments
        are found, clips are rendered for review, and clips and raw recordings are kept for 24
        hours.
      </p>
      <p>
        Some parts will change as we learn from the people using the platform. When something is
        broken or being worked on, we post a note on the{' '}
        <a href="#/status" className="font-semibold text-tally hover:underline">
          Status page
        </a>
        .
      </p>
    </Block>
    <Block title="What Klypa does">
      <Bullets
        items={[
          'Monitors Twitch, TikTok and YouTube streamers added to the catalogue.',
          'Records live streams in segments, then transcribes and scores the moments inside them.',
          'Renders clips with layouts, headlines and captions for you to review and download.',
          'On paid plans, lets you search recordings and cut your own clips when you want a different moment.',
          'Keeps clips and raw recordings for 24 hours, then deletes them automatically.',
        ]}
      />
    </Block>
    <Block title="What Klypa does not do">
      <Bullets
        items={[
          'It does not post to your social accounts for you. You review, download and post clips yourself.',
          'It cannot make a streamer go live or guarantee a stream is captured without faults.',
          'AI headlines and highlight picks can be wrong. Watch a clip before you publish it.',
          'It does not offer a money-back promise beyond the refund policy, which is written in plain language.',
        ]}
      />
    </Block>
    <Block title="How paying works">
      <p>
        New accounts start with a 24-hour trial, one streamer from the catalogue that stays locked
        for the trial, and clips scored 75 to 87.9. Clips scored 88 and above, raw Segments and
        streamer changes are included on paid plans. Paid plans are prepaid for 30 days at a time and
        do not renew automatically. After you pay through the payment link, you submit your payment
        reference or screenshot, and an admin checks it before access is added.
      </p>
    </Block>
    <Block title="How to reach us">
      <p>
        Support runs on WhatsApp at{' '}
        <a
          href={SUPPORT_WHATSAPP_URL}
          target="_blank"
          rel="noreferrer"
          className="font-semibold text-tally hover:underline"
        >
          {SUPPORT_WHATSAPP_DISPLAY}
        </a>
        . {SUPPORT_RESPONSE_COPY} You can read more on the{' '}
        <a href="#/support" className="font-semibold text-tally hover:underline">
          Support page
        </a>
        .
      </p>
    </Block>
  </div>
);

const RetentionPage: React.FC = () => (
  <div className="space-y-4">
    <PageIntro
      icon={Timer}
      eyebrow="24-hour retention"
      title="Clips and raw recordings are deleted after 24 hours."
      lead="Klypa is a download-and-keep platform. Nothing stays in the workspace forever, and deleted media cannot be recovered."
    />
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
      <div className={`${cardCls} p-5`}>
        <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wide text-tally">
          <Clock className="h-4 w-4" /> Clips
        </div>
        <p className="mt-2 text-sm font-semibold text-white">24 hours from when the clip is made</p>
        <p className="mt-1.5 text-xs leading-relaxed text-dim">
          Every finished clip is available in the dashboard for 24 hours. After that the clip file
          and its thumbnail are deleted automatically.
        </p>
      </div>
      <div className={`${cardCls} p-5`}>
        <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wide text-tally">
          <BookOpen className="h-4 w-4" /> Raw recordings
        </div>
        <p className="mt-2 text-sm font-semibold text-white">24 hours from capture</p>
        <p className="mt-1.5 text-xs leading-relaxed text-dim">
          Raw capture segments are kept for 24 hours. On paid plans you can search recordings and
          cut extra clips from them. After that the raw files are deleted automatically.
        </p>
      </div>
    </div>
    <Block title="What this means for you">
      <Bullets
        items={[
          'Download any clip you want to keep before its 24-hour window ends.',
          'Once a clip or raw recording is deleted, Klypa cannot recover it for you.',
          'The 24-hour countdown starts when a clip is created or a segment is captured, not when you sign in.',
          'If a streamer is live while you are away, clips can come and go before you see them. Check the dashboard after streams you care about.',
        ]}
      />
    </Block>
    <Block title="Beyond the 24-hour media window">
      <p>
        Account details such as your username, email, access dates, payment proofs and support
        notes are kept so we can run your account, check payments and answer billing questions.
        They are separate from the 24-hour clip and recording window.
      </p>
    </Block>
    <Block title="Refunds and retention">
      <p>
        If you paid and never downloaded any clip within 24 hours of payment, you may be eligible
        for a refund. The full conditions are on the{' '}
        <a href="#/refunds" className="font-semibold text-tally hover:underline">
          Refund policy page
        </a>
        .
      </p>
    </Block>
    <p className="text-[11px] text-faint">Last updated: {LAST_UPDATED}</p>
  </div>
);

const TermsPage: React.FC = () => (
  <div className="space-y-4">
    <PageIntro
      icon={FileText}
      eyebrow="Terms of service"
      title="The rules for using Klypa, in plain language."
      lead="By creating an account or using Klypa, you agree to these terms. If something is unclear, ask us before you pay."
    />
    <Block title="1. The service">
      <p>
        Klypa monitors streamers in its catalogue, records their live streams, finds candidate
        moments, renders clips and lets you review and download them. Features can change as the
        product develops.
      </p>
    </Block>
    <Block title="2. Accounts and trials">
      <Bullets
        items={[
          'You must give accurate account details and keep your login private.',
          'New accounts get a one-time 24-hour trial with one streamer chosen from the admin catalogue. The streamer is locked for the trial and trial accounts only see clips scored 75 to 87.9. Clips scored 88 and above, raw Segments and streamer changes require a paid plan.',
          'Each person should use one account. Do not share, sell or transfer access to someone else.',
          'Trial accounts are limited so the service stays fair for paying users. Creating extra accounts to get more trial access is not allowed.',
          'We may suspend an account for abuse, fraud, chargeback misuse or breaking these terms.',
        ]}
      />
    </Block>
    <Block title="3. Plans and payment">
      <Bullets
        items={[
          'Paid plans are prepaid for 30 days at a time unless a different period is shown at checkout.',
          'Plans do not renew automatically. You choose when to pay again.',
          'After paying through the payment link, you submit a payment reference or screenshot. Access is added only after an admin approves the proof.',
          'The plan, price and limits shown when you pay apply to that paid period.',
          'Payment proof must be genuine and match the payment made. Fake or mismatched proof can be rejected.',
        ]}
      />
    </Block>
    <Block title="4. Retention">
      <p>
        Clips and raw recordings are kept for 24 hours and then deleted automatically. Download what
        you want to keep. See the{' '}
        <a href="#/retention" className="font-semibold text-tally hover:underline">
          24-hour retention page
        </a>{' '}
        for the full wording.
      </p>
    </Block>
    <Block title="5. Your responsibilities">
      <Bullets
        items={[
          'Only clip and post content you have the right to use. Respect streamer permissions and the rules of the platforms you post on.',
          'Do not use Klypa to harass, threaten, dox or unlawfully target anyone.',
          'Do not try to break, overload, scrape or bypass the platform or other users\u2019 access.',
          'You are responsible for what you download and publish, including checking a clip before posting it.',
        ]}
      />
    </Block>
    <Block title="6. AI output and review">
      <p>
        Klypa uses automated transcription, scoring, headline generation and rendering. These can
        make mistakes, miss a moment or produce wording that is not quite right. Clips are delivered
        for review, and you decide what to download and publish.
      </p>
    </Block>
    <Block title="7. Availability and failures">
      <p>
        We work to keep capture and rendering running, but we do not guarantee uninterrupted
        service. Streamers can go offline, platforms can change how streams are served, and
        captures or renders can fail. We post known issues on the{' '}
        <a href="#/status" className="font-semibold text-tally hover:underline">
          Status page
        </a>
        . If a failure affects your paid access, contact support so we can look into it.
      </p>
    </Block>
    <Block title="8. Refunds">
      <p>
        Refunds follow the{' '}
        <a href="#/refunds" className="font-semibold text-tally hover:underline">
          Refund policy
        </a>
        . It includes a refund when you never downloaded any clip within 24 hours of payment, plus
        the other conditions that apply.
      </p>
    </Block>
    <Block title="9. Ending use">
      <p>
        You can stop using Klypa at any time. Prepaid access ends when its paid period ends unless
        you renew or we suspend the account under these terms. We may close accounts that break
        these terms or remain involved in fraud or abuse.
      </p>
    </Block>
    <Block title="10. Limits of liability">
      <p>
        To the extent the law allows, Klypa is provided as it is and we are not liable for indirect
        losses, lost profits or lost content, including clips or recordings deleted after the
        24-hour retention window, or moments a capture failed to record. Nothing in these terms
        removes rights you cannot legally waive.
      </p>
    </Block>
    <Block title="11. Changes and contact">
      <p>
        We may update these terms as the product changes. The date at the bottom shows when this
        page last changed. Questions about these terms can go to{' '}
        <a
          href={SUPPORT_WHATSAPP_URL}
          target="_blank"
          rel="noreferrer"
          className="font-semibold text-tally hover:underline"
        >
          WhatsApp support
        </a>
        .
      </p>
    </Block>
    <p className="text-[11px] text-faint">Last updated: {LAST_UPDATED}</p>
  </div>
);

const RefundsPage: React.FC = () => (
  <div className="space-y-4">
    <PageIntro
      icon={RotateCcw}
      eyebrow="Refund policy"
      title="Refunds when no clip was downloaded in your first 24 hours."
      lead="We want the refund rule to be clear before you pay. If you have not downloaded any clip within 24 hours of payment, you can ask for your money back."
    />
    <div className={`${cardCls} border-tally/25 bg-tally/[0.06] p-5 sm:p-6`}>
      <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.18em] text-tally">
        <CheckCircle2 className="h-4 w-4" /> The main rule
      </div>
      <h2 className="mt-2 font-display text-lg font-semibold text-white">
        No clip downloaded within 24 hours of payment? You can request a full refund.
      </h2>
      <p className="mt-2 text-xs leading-relaxed text-dim sm:text-[13px]">
        If your account has never downloaded any clip within 24 hours of the payment, send us your
        account email and transaction reference and we will review it. When the download history
        confirms no clip was downloaded in that 24-hour window, we approve the refund.
      </p>
    </div>
    <Block title="How to request a refund">
      <Bullets
        items={[
          `Message us on WhatsApp at ${SUPPORT_WHATSAPP_DISPLAY} (${SUPPORT_WHATSAPP_URL}).`,
          'Include your Klypa username or account email, the transaction reference and the plan or add-on you paid for.',
          'Tell us briefly that you did not download a clip within 24 hours of payment.',
          'We reply within 1 business day, Monday to Friday; weekend and public-holiday messages are answered on the next business day.',
        ]}
      />
    </Block>
    <Block title="Other refund cases we will look at">
      <Bullets
        items={[
          'Duplicate charge: if you paid twice for the same plan by mistake, we refund the duplicate once we confirm it.',
          'Wrong plan or add-on: if you paid for the wrong item and have not downloaded any clip from it, we can correct it by refund or credit.',
          'Prolonged outage: if a fault on our side stopped you using paid access for a long stretch, contact support and we will review an extension or a fair refund of the unused part.',
          'Extra streamer slots: the same 24-hour no-download rule applies to an add-on slot when no clip from the added streamer has been downloaded.',
        ]}
      />
    </Block>
    <Block title="When a refund is not available">
      <Bullets
        items={[
          'You downloaded at least one clip within 24 hours of payment.',
          'You ask for a refund because a streamer was offline or because you changed your mind after using the paid period. Streamer availability is not guaranteed.',
          'The request relates to clips that expired because they were not downloaded after you had already used the service beyond the 24-hour payment window.',
          'The payment proof was fake, mismatched or used for a chargeback after access was used.',
        ]}
      />
    </Block>
    <Block title="How refunds are paid and what happens to access">
      <p>
        Approved refunds are sent back through the payment route you used, where that is available.
        Your bank or payment provider decides how long it takes to appear. When a refund is issued,
        the related access or add-on is removed from the account. If the refund covers only one
        item, the rest of the account stays as it was.
      </p>
    </Block>
    <Block title="Questions before you pay">
      <p>
        If anything about billing or refunds is unclear, ask support first. We would rather answer a
        question before you pay than sort out a misunderstanding afterwards. Read the{' '}
        <a href="#/terms" className="font-semibold text-tally hover:underline">
          Terms
        </a>{' '}
        and{' '}
        <a href="#/retention" className="font-semibold text-tally hover:underline">
          24-hour retention page
        </a>{' '}
        alongside this policy.
      </p>
    </Block>
    <p className="text-[11px] text-faint">Last updated: {LAST_UPDATED}</p>
  </div>
);

const SupportPage: React.FC = () => (
  <div className="space-y-4">
    <PageIntro
      icon={HelpCircle}
      eyebrow="Support"
      title="Talk to a real person on WhatsApp."
      lead="Support for Klypa runs on WhatsApp. Send us a message with what happened and we will reply as soon as we can."
    />
    <div className={`${cardCls} p-5 sm:p-6`}>
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-3">
          <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-ok/25 bg-ok/10 text-ok">
            <MessageCircle className="h-5 w-5" />
          </span>
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-faint">WhatsApp</p>
            <p className="font-display text-lg font-bold text-white">{SUPPORT_WHATSAPP_DISPLAY}</p>
          </div>
        </div>
        <a
          href={SUPPORT_WHATSAPP_URL}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center justify-center gap-2 rounded-xl bg-tally px-4 py-2.5 text-sm font-bold text-[#150a12] transition-colors hover:bg-tally-dim"
        >
          Message support <ExternalLink className="h-3.5 w-3.5" />
        </a>
      </div>
      <p className="mt-4 text-xs leading-relaxed text-dim sm:text-[13px]">
        {SUPPORT_RESPONSE_COPY} Messages are read in the order they arrive, and WhatsApp is the
        fastest way to reach us.
      </p>
    </div>
    <Block title="What to include in your message">
      <Bullets
        items={[
          'Your Klypa username or account email.',
          'For billing: the plan or add-on, the amount paid and the transaction reference or screenshot.',
          'For capture or clip problems: the streamer name and roughly when the stream was live, plus what you expected to see.',
          'For login or device problems: the device you are using and any message shown on screen.',
        ]}
      />
    </Block>
    <Block title="Check before you message">
      <Bullets
        items={[
          'See whether there is a known issue or status note on the Status page.',
          'Remember that clips and raw recordings are deleted after 24 hours. If something expired before you downloaded it, support cannot bring it back.',
          'For refunds, read the Refund policy first so you know what information to send.',
        ]}
      />
      <div className="flex flex-wrap gap-3 pt-1">
        <a href="#/status" className="font-semibold text-tally hover:underline">
          Open Status page
        </a>
        <a href="#/refunds" className="font-semibold text-tally hover:underline">
          Read Refund policy
        </a>
      </div>
    </Block>
    <p className="text-[11px] text-faint">Last updated: {LAST_UPDATED}</p>
  </div>
);

const StatusPage: React.FC = () => {
  const [status, setStatus] = useState<PlatformStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    const load = () => {
      api
        .getPlatformStatus()
        .then((data) => {
          if (!alive) return;
          setStatus(data);
          setError(null);
        })
        .catch((err) => {
          if (!alive) return;
          setError(String(err?.message || 'Could not load platform status.'));
        })
        .finally(() => {
          if (alive) setLoading(false);
        });
    };
    load();
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible') load();
    }, 30000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);

  return (
    <div className="space-y-4">
      <PageIntro
        icon={ShieldCheck}
        eyebrow="Status"
        title="Platform status and known issues."
        lead="What the capture pipeline is doing right now, and any note the team has posted about known issues."
      />
      {loading && !status ? (
        <div className={`${cardCls} flex items-center gap-2 p-6 text-xs text-dim`}>
          <Loader2 className="h-4 w-4 animate-spin" /> Checking platform status…
        </div>
      ) : error && !status ? (
        <div className={`${cardCls} border-rose-500/30 bg-rose-500/[0.06] p-5 text-xs text-rose-300`}>
          {error}
        </div>
      ) : status ? (
        <>
          <PlatformStatusPanel
            status={status}
            showStreamerList={false}
            showNotice={false}
            title="Live platform status"
          />
          <div
            className={`${cardCls} p-5 sm:p-6 ${
              status.notice?.note ? 'border-amber-500/30 bg-amber-500/[0.05]' : ''
            }`}
          >
            <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.18em] text-faint">
              {status.notice?.note ? (
                <AlertTriangle className="h-4 w-4 text-amber-400" />
              ) : (
                <CheckCircle2 className="h-4 w-4 text-ok" />
              )}
              Known issues and updates
            </div>
            {status.notice?.note ? (
              <>
                <p className="mt-2 whitespace-pre-line text-xs leading-relaxed text-white sm:text-[13px]">
                  {status.notice.note}
                </p>
                {status.notice.updated_at && (
                  <p className="mt-2 text-[11px] text-faint">
                    Posted {new Date(status.notice.updated_at).toLocaleString()}
                  </p>
                )}
              </>
            ) : (
              <p className="mt-2 text-xs leading-relaxed text-dim sm:text-[13px]">
                No known issue note is posted right now. If something looks wrong on your account,
                send us a WhatsApp message.
              </p>
            )}
          </div>
        </>
      ) : null}
      <Block title="What the status labels mean">
        <Bullets
          items={[
            'Streamers live / offline: how many monitored streamers are live or offline right now.',
            'Recording in progress: how many live streams are currently being captured.',
            'Segment processing: recorded segments waiting on transcription or scoring.',
            'Clip ready: unexpired clips waiting in the workspace for review.',
            'Failed or stalled: failures or quiet live captures seen in the last 24 hours. The team sees the full queue in Operations.',
            'Last successful capture: the most recent segment that finished recording, across the streamers in view.',
          ]}
        />
      </Block>
      <div className={`${cardCls} flex flex-wrap items-center justify-between gap-3 p-4 text-xs text-dim`}>
        <span>Something wrong that is not listed here?</span>
        <a
          href={SUPPORT_WHATSAPP_URL}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1.5 font-semibold text-tally hover:underline"
        >
          Message support on WhatsApp <ExternalLink className="h-3 w-3" />
        </a>
      </div>
      <p className="text-[11px] text-faint">Status refreshes about every 30 seconds.</p>
    </div>
  );
};

const PAGE_CONTENT: Record<TrustPageKey, React.FC> = {
  about: AboutPage,
  retention: RetentionPage,
  terms: TermsPage,
  refunds: RefundsPage,
  support: SupportPage,
  status: StatusPage,
};

export const TrustPage: React.FC<TrustPageProps> = ({
  page,
  isAuthenticated,
  onBack,
  onSignIn,
  theme,
  onToggleTheme,
}) => {
  const Content = PAGE_CONTENT[page] || AboutPage;
  return (
    <div className="app-canvas min-h-screen text-slate-100">
      <header className="sticky top-0 z-30 border-b border-line bg-panel/90 backdrop-blur supports-[backdrop-filter]:bg-panel/80">
        <div className="mx-auto flex h-[64px] max-w-5xl items-center justify-between gap-3 px-4 sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <Logo className="h-14 w-auto" />
            <span className="hidden text-[11px] font-semibold uppercase tracking-[0.18em] text-faint sm:inline">
              Trust centre
            </span>
          </div>
          <div className="flex items-center gap-2">
            {theme && onToggleTheme && <ThemeToggle theme={theme} onToggle={onToggleTheme} />}
            <button
              type="button"
              onClick={onBack}
              className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-panel2 px-3 py-2 text-xs font-semibold text-dim transition-colors hover:border-lineS hover:text-white"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              {isAuthenticated ? 'Back to workspace' : 'Back'}
            </button>
            {!isAuthenticated && (
              <button
                type="button"
                onClick={onSignIn}
                className="hidden rounded-xl bg-tally px-3.5 py-2 text-xs font-bold text-[#150a12] transition-colors hover:bg-tally-dim sm:inline-flex"
              >
                Sign in
              </button>
            )}
          </div>
        </div>
        <nav
          aria-label="Trust pages"
          className="mx-auto flex max-w-5xl gap-1 overflow-x-auto px-4 pb-2 sm:px-6"
        >
          {PAGE_NAV.map((item) => (
            <a
              key={item.key}
              href={`#/${item.key}`}
              className={`shrink-0 rounded-lg px-2.5 py-1.5 text-[11px] font-semibold transition-colors ${
                page === item.key
                  ? 'bg-accent/20 text-white'
                  : 'text-dim hover:bg-panel2 hover:text-white'
              }`}
            >
              {item.label}
            </a>
          ))}
        </nav>
      </header>

      <main className="mx-auto w-full max-w-3xl px-4 py-8 sm:px-6 sm:py-10">
        <Content />
      </main>

      <footer className="border-t border-line bg-panel">
        <div className="mx-auto flex max-w-5xl flex-col gap-3 px-4 py-6 text-[11px] text-faint sm:px-6">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            {PAGE_NAV.map((item) => (
              <a
                key={item.key}
                href={`#/${item.key}`}
                className="hover:text-white"
              >
                {item.label}
              </a>
            ))}
            <a
              href={SUPPORT_WHATSAPP_URL}
              target="_blank"
              rel="noreferrer"
              className="hover:text-white"
            >
              WhatsApp support
            </a>
          </div>
          <p>
            Klypa · Support replies within 1 business day, Monday to Friday. Weekend and
            public-holiday messages are answered on the next business day.
          </p>
        </div>
      </footer>
    </div>
  );
};
