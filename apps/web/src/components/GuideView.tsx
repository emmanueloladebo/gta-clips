import React from 'react';
import { BookOpen, Clock, Film } from 'lucide-react';
import { PageHeader, cardCls } from '../ui';

type Note = { label: string; text: string; tone: 'tip' | 'important' };

type GuideSection = {
  id: string;
  title: string;
  lead?: string;
  body?: string[];
  definitions?: { term: string; text: string }[];
  steps?: string[];
  notes?: Note[];
};

const SECTIONS: GuideSection[] = [
  {
    id: 'live-to-clip',
    title: 'From live stream to ready clip',
    lead: 'Klypa watches the streamers assigned to you, records them while they are live and turns the moments inside those streams into clips.',
    steps: [
      'A monitored streamer goes live. Klypa checks the streamer and starts recording the stream.',
      'The recording is saved in short segments: 10 minutes per segment on Twitch, and 5 minutes per segment on TikTok and YouTube.',
      'Each finished segment is transcribed and scored to find moments that could make a good clip.',
      'A chosen moment is cut into a clip using the streamer’s layout, with a headline and caption you can edit.',
      'The clip appears in your workspace. Watch it, choose a layout if needed, download it and post it yourself.',
    ],
    notes: [
      {
        label: 'Important',
        text: 'Capture, transcription and rendering can fail. Your Overview shows the current platform status, including failed or stalled work, and the team gets a queue of those failures to investigate.',
        tone: 'important',
      },
    ],
  },
  {
    id: 'platform-status',
    title: 'Reading platform status',
    lead: 'Your Overview shows what the capture pipeline is doing right now for the streamers assigned to you. It refreshes with the rest of the workspace.',
    definitions: [
      {
        term: 'Streamers live / offline',
        text: 'How many of your streamers are live or offline at this moment.',
      },
      {
        term: 'Recording in progress',
        text: 'How many live streams are currently being captured.',
      },
      {
        term: 'Segment processing',
        text: 'Recorded segments waiting on transcription or scoring before clips can be cut.',
      },
      {
        term: 'Clip ready',
        text: 'Unexpired clips waiting in the workspace for you to review and download.',
      },
      {
        term: 'Failed or stalled',
        text: 'Problems seen in the last 24 hours: a live capture that has gone quiet for about 20 minutes, or a capture, transcription or render that failed.',
      },
      {
        term: 'Last successful capture',
        text: 'The most recent segment that finished recording. If this time keeps getting older while a streamer is live, capture may be stalled.',
      },
    ],
    body: [
      'If a streamer is live and the last successful capture stops moving, check the Status page or message support with the streamer name and time.',
    ],
  },
  {
    id: 'clip-expiration',
    title: 'Clips expire after 24 hours',
    lead: 'Every generated clip is available for 24 hours before it is deleted automatically. The countdown starts the moment the clip is made.',
    body: [
      'Preview and download any clips you want to keep before the timer runs out.',
      'Raw recordings are also kept for 24 hours from capture. After that, the clip files and raw recordings cannot be recovered.',
    ],
    notes: [
      {
        label: 'Tip',
        text: "Don't wait until the last minute to download your favourite clips. Check the dashboard after streams you care about.",
        tone: 'tip',
      },
    ],
  },
  {
    id: 'clip-layouts',
    title: 'Choose a clip layout',
    lead: 'Every clip can be cut in more than one layout. Default Switch is a straight 16:9 cut of the live frame. The other layouts reframe the moment for vertical posting, and TikTok clips use the square-card default.',
    body: [
      'Open a clip in Review to preview the other layouts and apply the one that suits the moment. Your choice is saved with that clip.',
      'Some layouts can show a live score bar on TikTok battle clips when score data was recorded.',
    ],
  },
  {
    id: 'headlines',
    title: 'Headlines and descriptions',
    lead: 'Every generated clip comes with a headline and a description, so you can recognise the moment quickly.',
    definitions: [
      {
        term: 'Headline',
        text: 'A short summary of what happens in the clip. It may not always be worded perfectly. You can replace it with your own text, or switch to a layout that leaves the frame clean.',
      },
      {
        term: 'Description',
        text: 'Extra context about what happened, so you understand the moment before you download it.',
      },
    ],
    body: [
      'Use them as a guide, edit your own wording, or download the clip without relying on them at all.',
    ],
  },
  {
    id: 'segments',
    title: 'Segments find the moments that were missed',
    lead: 'On paid plans, if a moment never became a clip, the raw livestream recording is still available in Segments for a short while.',
    steps: [
      'Open the Segments section. Segments are available on paid plans only; free trials use clips.',
      'Search for a word or phrase that was said during the stream.',
      'The system searches the recording and finds the moment.',
      'Download the segment and re-clip it to your preference.',
    ],
    notes: [
      {
        label: 'Important',
        text: 'Raw recordings are kept for 24 hours before automatic deletion. That is separate from the 24-hour clip window.',
        tone: 'important',
      },
    ],
  },
  {
    id: 'download-promptly',
    title: 'Review, download and keep what you want',
    lead: "Don't leave your clips sitting in the dashboard. Download the moments you want to keep while they are still available.",
    steps: [
      'Open Review to watch a clip and check the moment before you use it.',
      'Edit the headline or caption if the automatic wording is not right.',
      'Download the clip you want to keep. Once a clip or raw recording is deleted after 24 hours, it cannot be recovered.',
      'Post the clip yourself, in your own style and on your own schedule.',
    ],
  },
  {
    id: 'streamer-availability',
    title: 'Streamer availability and changes',
    lead: 'The platform monitors the streamers you choose, but it cannot guarantee they go live every day.',
    body: [
      'You can only select streamers the admin has added to the catalogue. If the streamer you want is missing, send a request from the Streamers page and the admin can add them.',
      'Free trials stay locked to the first streamer you pick. Paid plans include 2 streamer changes per month, and the same creator on TikTok and Twitch counts as one streamer.',
    ],
  },
  {
    id: 'trials-plans-payment',
    title: 'Trial, plans and payment approval',
    lead: 'New accounts start with a free 24-hour trial, one locked streamer and clips scored 75 to 87.9. Paid plans are prepaid and do not renew automatically.',
    steps: [
      'Create an account and pick one streamer from the catalogue. That streamer stays locked for the trial. During the trial you see and download clips scored 75 to 87.9. Clips scored 88 and above, raw Segments and streamer changes are on paid plans.',
      'When the trial ends your workspace is locked until you choose a paid plan, but you can still sign in to pay.',
      'Pick a plan in Billing. Each paid plan runs for 30 days from activation and includes its streamer limit and features for that period.',
      'Pay through the payment link shown for the plan, then submit your transaction reference and optional screenshot as payment proof.',
      'An admin checks the proof. Access is added only after the proof is approved, so keep the reference you submitted.',
      'When your paid period ends, access simply stops. Nothing charges you automatically.',
    ],
    notes: [
      {
        label: 'Tip',
        text: 'If you paid but access has not appeared yet, check whether your proof is still pending in Billing before messaging support.',
        tone: 'tip',
      },
    ],
  },
  {
    id: 'review-before-publishing',
    title: 'Review before publishing',
    lead: 'AI-generated headlines and descriptions are there to help you understand and organise clips. Always watch a clip before publishing, check the context, and make any edits you need.',
    body: [
      'You have the final say over what you download and publish.',
      'Only post content you have the right to use, and respect streamer permissions and the rules of the platform you post on.',
    ],
  },
  {
    id: 'support-and-status',
    title: 'Support, status and refunds',
    lead: 'When something looks wrong, you can check the current status or message a real person on WhatsApp.',
    body: [
      'Support runs on WhatsApp at +234 901 992 8557. We reply within 1 business day, Monday to Friday. Messages sent on weekends or public holidays are answered on the next business day.',
      'The Status page shows live platform counts and any known-issue note the team has posted.',
      'Refunds: if you never downloaded any clip within 24 hours of payment, you can ask for a full refund. The Refund policy page explains the full terms and what to send with your request.',
    ],
  },
];

const numbered = (index: number) => String(index + 1).padStart(2, '0');

const scrollToSection = (id: string) => {
  const target = document.getElementById(id);
  if (!target) return;
  const reduceMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  target.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' });
};

const NoteBlock: React.FC<{ note: Note }> = ({ note }) => {
  const important = note.tone === 'important';
  return (
    <div
      className={`mt-4 rounded-xl border p-4 ${
        important ? 'border-amber-500/25 bg-amber-500/10' : 'border-line bg-panel2'
      }`}
    >
      <p
        className={`text-[10px] font-bold uppercase tracking-[0.18em] ${
          important ? 'text-amber-300' : 'text-accent'
        }`}
      >
        {note.label}
      </p>
      <p className="mt-1 text-xs leading-relaxed text-dim">{note.text}</p>
    </div>
  );
};

export const GuideView: React.FC = () => (
  <div className="mx-auto w-full max-w-4xl space-y-7">
    <PageHeader
      icon={BookOpen}
      eyebrow="Clipper guide"
      title="How Klypa works"
      subtitle="Capture, clips, status, retention, payments and support, in plain language."
    />

    {/* The two retention numbers worth remembering up front. */}
    <div className={`${cardCls} p-4 sm:p-5`}>
      <div className="grid grid-cols-1 gap-3 min-[360px]:grid-cols-2 sm:flex sm:items-center sm:gap-4">
        <div className="flex min-w-0 items-center gap-2.5 sm:gap-3">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-line bg-ink text-tally sm:h-9 sm:w-9">
            <Film className="h-4 w-4" />
          </span>
          <div className="min-w-0">
            <p className="text-[10px] font-bold uppercase tracking-[0.18em] text-faint">Clips</p>
            <p className="text-[13px] font-semibold text-white sm:text-sm">Kept for 24 hours</p>
          </div>
        </div>
        <div className="hidden h-8 w-px bg-line sm:block" />
        <div className="flex min-w-0 items-center gap-2.5 sm:gap-3">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-line bg-ink text-tally sm:h-9 sm:w-9">
            <Clock className="h-4 w-4" />
          </span>
          <div className="min-w-0">
            <p className="text-[10px] font-bold uppercase tracking-[0.18em] text-faint">
              Raw segments
            </p>
            <p className="text-[13px] font-semibold text-white sm:text-sm">Kept for 24 hours</p>
          </div>
        </div>
        <p className="text-xs leading-relaxed text-dim min-[360px]:col-span-2 sm:col-span-1 sm:ml-auto sm:max-w-[14rem] sm:text-right">
          Download what you want to keep.
        </p>
      </div>
    </div>

    <div className="grid grid-cols-1 gap-7 lg:grid-cols-[13rem_minmax(0,1fr)]">
      {/* On this page */}
      <aside className="hidden lg:block">
        <div className="sticky top-4">
          <p className="px-2 pb-2 text-[10px] font-bold uppercase tracking-[0.18em] text-faint">
            On this page
          </p>
          <nav aria-label="Guide sections" className="border-l border-line">
            {SECTIONS.map((section, index) => (
              <button
                key={section.id}
                type="button"
                onClick={() => scrollToSection(section.id)}
                className="group flex w-full items-start gap-2.5 border-l-2 border-transparent py-1.5 pl-3 pr-2 text-left transition-colors hover:border-lineS hover:bg-panel2"
              >
                <span className="font-mono text-[10px] leading-5 text-faint group-hover:text-tally">
                  {numbered(index)}
                </span>
                <span className="text-xs leading-5 text-dim group-hover:text-white">
                  {section.title}
                </span>
              </button>
            ))}
          </nav>
        </div>
      </aside>

      {/* Guide body */}
      <div className="min-w-0 space-y-4">
        {SECTIONS.map((section, index) => (
          <section key={section.id} id={section.id} className={`${cardCls} scroll-mt-24 p-6`}>
            <div className="flex items-baseline gap-3">
              <span className="font-mono text-[11px] font-bold text-tally">
                {numbered(index)}
              </span>
              <h2 className="font-display text-base font-semibold leading-snug text-white">
                {section.title}
              </h2>
            </div>

            {section.lead && (
              <p className="mt-3 text-xs leading-relaxed text-dim">{section.lead}</p>
            )}

            {section.body?.map((paragraph) => (
              <p key={paragraph} className="mt-3 text-xs leading-relaxed text-dim">
                {paragraph}
              </p>
            ))}

            {section.definitions && (
              <dl className="mt-4 space-y-3.5">
                {section.definitions.map((entry) => (
                  <div key={entry.term}>
                    <dt className="text-xs font-semibold text-white">{entry.term}</dt>
                    <dd className="mt-0.5 text-xs leading-relaxed text-dim">{entry.text}</dd>
                  </div>
                ))}
              </dl>
            )}

            {section.steps && (
              <ol className="mt-4 space-y-2.5">
                {section.steps.map((step, stepIndex) => (
                  <li key={step} className="flex items-start gap-3">
                    <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-md border border-line bg-ink font-mono text-[10px] font-bold text-tally">
                      {stepIndex + 1}
                    </span>
                    <span className="text-xs leading-relaxed text-dim">{step}</span>
                  </li>
                ))}
              </ol>
            )}

            {section.notes?.map((note) => (
              <NoteBlock key={note.text} note={note} />
            ))}
          </section>
        ))}

        <div className="rounded-2xl border border-tally/25 bg-tally/[0.07] p-6">
          <p className="text-[10px] font-bold uppercase tracking-[0.18em] text-tally">
            A little tip
          </p>
          <p className="mt-2 text-xs leading-relaxed text-white">
            Check your dashboard regularly, especially after your selected streamers have been
            live. The best moments are easy to miss if you wait too long.
          </p>
          <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1.5 text-xs font-semibold">
            <a href="#/status" className="text-tally hover:underline">Platform status</a>
            <a href="#/support" className="text-tally hover:underline">Support</a>
            <a href="#/refunds" className="text-tally hover:underline">Refund policy</a>
            <a href="#/retention" className="text-tally hover:underline">24-hour retention</a>
          </div>
        </div>
      </div>
    </div>
  </div>
);
