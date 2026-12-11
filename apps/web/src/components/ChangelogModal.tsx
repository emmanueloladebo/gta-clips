import React from 'react';
import { X, Megaphone, Swords, Music, FolderArchive, LayoutGrid, Search, Languages } from 'lucide-react';

export const CHANGELOG_VERSION = '2026-12-11';
export const CHANGELOG_STORAGE_KEY = 'liveclips_changelog_seen';

interface ChangelogModalProps {
  open: boolean;
  onClose: () => void;
}

const UPDATES = [
  {
    icon: Languages,
    tag: 'New',
    tagTone: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    title: 'Yoruba & Mixed-Language Understanding',
    description:
      'Clip Studio now automatically detects when streamers switch to Yoruba or Nigerian Pidgin and transcribes those moments accurately.',
  },
  {
    icon: Search,
    tag: 'New',
    tagTone: 'bg-tally/15 text-tally border-tally/30',
    title: 'Search & Watch Live Segments',
    description:
      'Search recent stream recordings by what was said, jump straight to that moment in the player, or join back-to-back parts into one MP4 download.',
  },
  {
    icon: Swords,
    tag: 'Improved',
    tagTone: 'bg-tally/15 text-tally border-tally/30',
    title: 'Animated Live Battle Score Bar',
    description:
      'Battle clips — including 1v1, 3-way, 4-way, and team battles — now feature a moving score bar and animated clash divider that react as points climb.',
  },
  {
    icon: Music,
    tag: 'New',
    tagTone: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    title: 'Dance & Non-Speech Moments',
    description:
      'Funny dances, welcoming skits, and physical moments without talking are now detected and clipped automatically.',
  },
  {
    icon: FolderArchive,
    tag: 'New',
    tagTone: 'bg-sky-500/15 text-sky-400 border-sky-500/30',
    title: 'Bulk Zip Downloads',
    description:
      'Select multiple clips at once and download all of them together in a single zip file instead of saving one by one.',
  },
  {
    icon: LayoutGrid,
    tag: 'Improved',
    tagTone: 'bg-panel2 text-dim border-line',
    title: 'Cleaner Headlines & Studio Layouts',
    description:
      'Easier-to-read sentence-case headlines, sharper framing across all 7 video layouts, and a dark/light studio theme toggle.',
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
