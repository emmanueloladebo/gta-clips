import React from 'react';
import {
  X,
  Megaphone,
  FileText,
  Mic,
  Scissors,
  Users,
  UserCheck,
  PenLine,
  Palette,
  Mail,
  Zap,
  LayoutGrid,
  Tag,
  Swords,
  Smartphone,
  ShieldCheck,
  Maximize2,
} from 'lucide-react';

export const CHANGELOG_VERSION = '2026-12-27';
export const CHANGELOG_STORAGE_KEY = 'klypa_changelog_seen';
export const CHANGELOG_STORAGE_KEY_LEGACY = 'liveclips_changelog_seen';

interface ChangelogModalProps {
  open: boolean;
  onClose: () => void;
}

const UPDATES = [
  {
    date: 'Dec 27, 2026',
    icon: Maximize2,
    tag: 'New',
    tagTone: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    title: 'Faster skimming & quick preview in Collections',
    description:
      'Collection cards now show clear Headline, Prompt, and Caption copy buttons alongside the layout tag and Ready-to-Post score. Tap Preview on any thumbnail to watch the clip and copy its text in a popup without losing your place.',
  },
  {
    date: 'Dec 27, 2026',
    icon: ShieldCheck,
    tag: 'Fixed',
    tagTone: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
    title: 'Smoother downloads & locked audio sync',
    description:
      'Fixed an issue where some downloaded clips could freeze or lose audio sync in the middle. Downloads now play cleanly from start to finish.',
  },
  {
    date: 'Dec 27, 2026',
    icon: Smartphone,
    tag: 'New',
    tagTone: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    title: 'Install Klypa as an app (PWA)',
    description:
      'You can now install Klypa right to your phone or desktop home screen for full-screen access and faster loading. Includes an install popup on Android, Chrome, and Edge plus a quick Add to Home Screen tip on iOS Safari.',
  },
  {
    date: 'Dec 27, 2026',
    icon: Tag,
    tag: 'New',
    tagTone: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    title: 'One-click Content Focus presets',
    description:
      'Adding or editing a streamer now includes quick preset chips like Relationships & Dating, Comedy & Cruise, Gist & Drama, and Battles & Co-Host so you can fill the Content Focus field in one click.',
  },
  {
    date: 'Dec 25, 2026',
    icon: LayoutGrid,
    tag: 'New',
    tagTone: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    title: 'Cleaner dashboard streamer grid',
    description:
      'The platform status section now uses a clean responsive card grid that keeps recording and live streamers right at the top, with clear status badges and last capture times.',
  },
  {
    date: 'Dec 25, 2026',
    icon: Tag,
    tag: 'New',
    tagTone: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    title: 'Bottom-right guest name tags on multi-person clips',
    description:
      'Multi-guest clips now display small, crisp white handles in the bottom-right corner of each guest box with a soft shadow for readability — while keeping solo streams completely clean.',
  },
  {
    date: 'Dec 25, 2026',
    icon: Swords,
    tag: 'Improved',
    tagTone: 'bg-tally/15 text-tally border-tally/30',
    title: 'Sleeker battle points progress bar',
    description:
      'Trimmed down the height and font sizing of the battle bar and handle pills so the points bar sits cleanly above the video without taking up extra space.',
  },
  {
    date: 'Dec 25, 2026',
    icon: Users,
    tag: 'Improved',
    tagTone: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    title: 'Stronger speaker tracking for overlapping voices',
    description:
      'Speaker attribution now separates multi-person conversations more reliably so headlines credit the right person.',
  },
  {
    date: 'Dec 22, 2026',
    icon: Zap,
    tag: 'Improved',
    tagTone: 'bg-tally/15 text-tally border-tally/30',
    title: 'Clip rendering is now ultra fast',
    description:
      'Clips now render much faster while keeping the same visual quality, so fresh clips reach your collection sooner.',
  },
  {
    date: 'Dec 22, 2026',
    icon: Palette,
    tag: 'New',
    tagTone: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    title: '6 headline style templates & sharper text',
    description:
      'Pick from Classic White, Dark Glass, Creator Stroke, Highlight Yellow, Hot Red, or TikTok Hug inside Review Station. Headlines now render sharper with cleaner spacing and wrapping.',
  },
  {
    date: 'Dec 20, 2026',
    icon: FileText,
    tag: 'New',
    tagTone: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    title: 'Word-for-word Transcript Prompt for ChatGPT & Claude',
    description:
      'The old Hashtags button has been replaced with Transcript Prompt in Collections and Review. One tap copies the clip’s word-for-word transcript (with pause markers), the lines right before and after it, and a Nigerian clipper prompt that gives you 3 headline angles and a hashtag-free caption.',
  },
  {
    date: 'Dec 18, 2026',
    icon: Mail,
    tag: 'New',
    tagTone: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    title: 'Cleaner emails & trial reminders',
    description:
      'Emails now use a cleaner, modern layout across desktop and mobile. Trial accounts receive one-time heads-up reminders at 12 hours, 6 hours, and 30 minutes left.',
  },
  {
    date: 'Dec 16, 2026',
    icon: Users,
    tag: 'Fixed',
    tagTone: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
    title: 'Cleaner speaker names & disconnected guest handling',
    description:
      'Guest names are now checked against the actual transcript before saving, and guest swaps inside a segment are handled cleanly so unrelated names do not appear on clips.',
  },
  {
    date: 'Dec 16, 2026',
    icon: UserCheck,
    tag: 'Fixed',
    tagTone: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
    title: 'Streamer pronoun setting now saves properly',
    description:
      'Updating a streamer’s pronoun/gender setting now persists on refresh instead of resetting back to auto.',
  },
  {
    date: 'Dec 15, 2026',
    icon: Mic,
    tag: 'Fixed',
    tagTone: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
    title: 'Fewer dropped segments on timeouts or Yoruba speech',
    description:
      'Transcription now retries timeouts automatically and falls back smoothly when needed so fewer live moments are lost.',
  },
  {
    date: 'Dec 15, 2026',
    icon: Scissors,
    tag: 'Improved',
    tagTone: 'bg-tally/15 text-tally border-tally/30',
    title: 'Smoother clip endings',
    description:
      'Clips now keep a bit more breathing room at the end before snapping to a finished sentence, so jokes, reactions, and stories finish naturally.',
  },
  {
    date: 'Dec 14, 2026',
    icon: PenLine,
    tag: 'Improved',
    tagTone: 'bg-tally/15 text-tally border-tally/30',
    title: '3 headline angles & Ready to Post score',
    description:
      'Each clip includes alternative headline angles (curiosity, funny, debate) and a Ready to Post score built from hook strength, audio clarity, and pacing.',
  },
];

export const ChangelogModal: React.FC<ChangelogModalProps> = ({ open, onClose }) => {
  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="changelog-title"
    >
      <div className="w-full max-w-lg overflow-hidden rounded-2xl border border-line bg-panel shadow-2xl">
        <div className="flex items-center justify-between border-b border-line bg-panel2 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-tally/15 text-tally">
              <Megaphone className="h-4 w-4" />
            </div>
            <div>
              <h2 id="changelog-title" className="font-display text-base font-bold text-white">
                What&apos;s New in Klypa
              </h2>
              <p className="text-xs text-dim">Recent updates to your clipping workspace</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-line bg-panel text-dim hover:text-white"
            aria-label="Close updates"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="max-h-[65vh] space-y-3 overflow-y-auto p-5">
          {UPDATES.map((item) => {
            const Icon = item.icon;
            return (
              <div
                key={item.title}
                className="flex gap-3.5 rounded-xl border border-line bg-panel2/70 p-3.5"
              >
                <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-line bg-panel text-white">
                  <Icon className="h-4 w-4" />
                </div>
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-sm font-bold text-white">{item.title}</h3>
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider ${item.tagTone}`}
                      >
                        {item.tag}
                      </span>
                    </div>
                    <span className="text-[11px] text-faint whitespace-nowrap">{item.date}</span>
                  </div>
                  <p className="text-xs leading-relaxed text-dim">{item.description}</p>
                </div>
              </div>
            );
          })}
        </div>

        <div className="flex items-center justify-between border-t border-line bg-panel2 px-5 py-3.5">
          <span className="text-[11px] text-faint">Updated {CHANGELOG_VERSION}</span>
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl bg-tally px-4 py-2 text-xs font-bold text-white hover:opacity-95"
          >
            Got it
          </button>
        </div>
      </div>
    </div>
  );
};
