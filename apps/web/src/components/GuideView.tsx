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
    id: 'clip-expiration',
    title: 'Clips expire after 24 hours',
    lead: 'Every generated clip is available for 24 hours before it is deleted automatically. The countdown starts the moment the clip is made.',
    body: ['Preview and download any clips you want to keep before the timer runs out.'],
    notes: [
      {
        label: 'Tip',
        text: "Don't wait until the last minute to download your favourite clips.",
        tone: 'tip',
      },
    ],
  },
  {
    id: 'clip-layouts',
    title: 'Choose a clip layout',
    lead: 'Every clip can be cut in more than one layout. Twitch and YouTube clips arrive as a straight cut of the live frame. TikTok clips keep the vertical default.',
    body: [
      'Open a clip in Review to preview the other layouts and apply the one that suits the moment. Your choice is saved with that clip.',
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
    lead: 'If a moment never became a clip, the raw livestream recording is still available in Segments for a short while.',
    steps: [
      'Open the Segments section.',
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
    title: 'Download your clips promptly',
    lead: "Don't leave your clips sitting in the dashboard. Download the moments you want to keep while they are still available.",
    body: ['Once a clip or a raw recording is purged, it may not be recoverable.'],
  },
  {
    id: 'streamer-availability',
    title: 'Streamer availability',
    lead: 'The platform monitors the streamers you choose, but it cannot guarantee they go live every day.',
    body: [
      'If a streamer stays offline for an extended period, you can use one of your streamer changes to switch to another streamer. Ask your administrator if you need more.',
    ],
  },
  {
    id: 'review-before-publishing',
    title: 'Review before publishing',
    lead: 'AI-generated headlines and descriptions are there to help you understand and organise clips. Always watch a clip before publishing, check the context, and make any edits you need.',
    body: ['You have the final say over what you download and publish.'],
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
      eyebrow="Platform Guide"
      title="How Klypa works"
      subtitle="Clips, layouts, segments and retention, in plain language."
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
        </div>
      </div>
    </div>
  </div>
);
