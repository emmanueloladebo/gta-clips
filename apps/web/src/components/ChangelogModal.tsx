import React from 'react';
import {
  X,
  Megaphone,
  Sparkles,
  PenLine,
  Scissors,
  CheckCheck,
  Copy,
  Send,
  Trash2,
  Keyboard,
  BarChart3,
} from 'lucide-react';

export const CHANGELOG_VERSION = '2026-12-16';
export const CHANGELOG_STORAGE_KEY = 'liveclips_changelog_seen';

interface ChangelogModalProps {
  open: boolean;
  onClose: () => void;
}

const UPDATES = [
  {
    icon: Scissors,
    tag: 'New',
    tagTone: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    title: 'Clip straight from a segment',
    description:
      'Found a moment in Segments that never became a clip? Open it, drag the two handles to the exact spot you want, preview just that part, pick a layout and a headline, and cut it. The clip is saved to that streamer’s collection for everyone with access, just like a normal clip.',
  },
  {
    icon: CheckCheck,
    tag: 'New',
    tagTone: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    title: 'Approve many clips at once',
    description:
      'The Review Station now has an Approve button next to Delete. Tick the clips you want, then approve them all in one go instead of clicking through them one by one.',
  },
  {
    icon: Copy,
    tag: 'New',
    tagTone: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    title: 'Copy headline, caption and hashtags',
    description:
      'Every clip now has one-tap copy buttons for its headline, caption, hashtags, or caption and hashtags together — ready to paste wherever you post. They are on each clip in Collections and in the Review Station.',
  },
  {
    icon: Trash2,
    tag: 'New',
    tagTone: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    title: 'Delete clips from Collections',
    description:
      'You can now tick individual clips inside a streamer’s collection, or select every visible clip, and delete them from there — no need to go through the Review Station first. Selection follows your search and filters, so “select all” only grabs what you can see.',
  },
  {
    icon: Send,
    tag: 'Improved',
    tagTone: 'bg-tally/15 text-tally border-tally/30',
    title: 'Publishing keeps your clip safe',
    description:
      'A posted clip is no longer deleted straight away, so a post the platform later rejects can still be retried or re-uploaded. Publishing also checks back with the platform for the real status of each post, and there is now a “Check status” button.',
  },
  {
    icon: Keyboard,
    tag: 'Improved',
    tagTone: 'bg-tally/15 text-tally border-tally/30',
    title: 'Keyboard shortcuts in Review',
    description:
      'A approves, R rejects, the arrow keys move between clips, D downloads, and Space plays or pauses. Reviewing a big queue no longer needs the mouse.',
  },
  {
    icon: BarChart3,
    tag: 'New',
    tagTone: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    title: 'See value per clipper',
    description:
      'Settings now shows what each account actually uses — downloads, views, approvals, active days and last seen — over 7, 30 or 90 days.',
  },
  {
    icon: Sparkles,
    tag: 'Improved',
    tagTone: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    title: 'A stronger, more robust system',
    description:
      'The system has been improved and upgraded to a more robust system. Messages and confirmations now appear inside the app instead of as pop-up browser alerts, so nothing blocks your screen.',
  },
  {
    icon: PenLine,
    tag: 'Important',
    tagTone: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
    title: 'Always review headlines before posting',
    description:
      'Please always review headlines that have been burned onto a clip before posting. You can always crop it out and rewrite it in your own way, because AI can make mistakes. Most times the headline does not actually give what is best for a TikTok viral video — they are just there to help and guide you on what actually happened and what to write. Sometimes you will get a perfect headline that is suitable for direct posting, but make sure that you always review before posting.',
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
                What&apos;s New in Clip Studio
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
                <div className="min-w-0 space-y-1">
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-bold text-white">{item.title}</h3>
                    <span
                      className={`rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider ${item.tagTone}`}
                    >
                      {item.tag}
                    </span>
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
