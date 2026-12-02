import React from 'react';
import { Radio, Users, Film, FolderOpen, Send, HardDrive, Sliders, PlayCircle } from 'lucide-react';

interface SidebarProps {
  currentTab: string;
  onTabChange: (tab: string) => void;
  pendingClipsCount: number;
  liveStreamersCount: number;
  totalClipsCount?: number;
  isAdmin?: boolean;
  mobileOpen?: boolean;
  onCloseMobile?: () => void;
}

export const Sidebar: React.FC<SidebarProps> = ({
  currentTab,
  onTabChange,
  pendingClipsCount,
  liveStreamersCount,
  totalClipsCount = 0,
  isAdmin = true,
  mobileOpen = false,
  onCloseMobile,
}) => {
  const navItems = [
    {
      id: 'overview',
      label: 'Live Feeds',
      icon: Radio,
      badge: liveStreamersCount > 0 ? `${liveStreamersCount} live` : null,
      badgeColor: 'bg-emerald-500/20 text-emerald-400 border-emerald-500/30',
      adminOnly: false,
    },
    {
      id: 'streamers',
      label: 'Streamers',
      icon: Users,
      adminOnly: false,
    },
    {
      id: 'collections',
      label: 'Collections',
      icon: FolderOpen,
      badge: totalClipsCount > 0 ? `${totalClipsCount}` : null,
      badgeColor: 'bg-vice-cyan/15 text-vice-cyan border-vice-cyan/30',
      adminOnly: false,
    },
    {
      id: 'review',
      label: 'Review Clips',
      icon: Film,
      badge: pendingClipsCount > 0 ? `${pendingClipsCount}` : null,
      badgeColor: 'bg-vice-pink/20 text-vice-pink border-vice-pink/30',
      adminOnly: false,
    },
    {
      id: 'publishing',
      label: 'Publishing',
      icon: Send,
      adminOnly: true,
    },
    {
      id: 'storage',
      label: 'Storage & Retention',
      icon: HardDrive,
      adminOnly: true,
    },
    {
      id: 'settings',
      label: 'Settings',
      icon: Sliders,
      adminOnly: true,
    },
  ].filter((item) => isAdmin || !item.adminOnly);

  const handleSelect = (id: string) => {
    onTabChange(id);
    onCloseMobile?.();
  };

  const quickTabs = navItems.slice(0, 4);

  return (
    <>
      {mobileOpen && (
        <div
          className="fixed inset-0 z-40 bg-black/60 backdrop-blur-sm lg:hidden"
          onClick={onCloseMobile}
        />
      )}

      <aside
        className={`fixed inset-y-0 left-0 z-50 w-64 border-r border-vice-border bg-vice-card flex flex-col justify-between p-4 shrink-0 transform transition-transform duration-200 ease-out lg:static lg:translate-x-0 ${
          mobileOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="space-y-6 overflow-y-auto">
          <div>
            <p className="px-3 text-[11px] font-bold text-slate-400 uppercase tracking-wider mb-2">
              Navigation
            </p>
            <nav className="space-y-1">
              {navItems.map((item) => {
                const Icon = item.icon;
                const isActive = currentTab === item.id;
                return (
                  <button
                    key={item.id}
                    onClick={() => handleSelect(item.id)}
                    className={`w-full flex items-center justify-between px-3 py-2.5 rounded-xl text-sm font-semibold transition-all ${
                      isActive
                        ? 'bg-gradient-to-r from-vice-pink/15 to-transparent text-white border-l-4 border-vice-pink font-bold'
                        : 'text-slate-400 hover:text-slate-200 hover:bg-vice-dark/60'
                    }`}
                  >
                    <div className="flex items-center gap-3">
                      <Icon className={`w-4 h-4 ${isActive ? 'text-vice-pink' : 'text-slate-400'}`} />
                      <span>{item.label}</span>
                    </div>
                    {item.badge && (
                      <span
                        className={`text-[10px] font-bold px-2 py-0.5 rounded-full border ${item.badgeColor}`}
                      >
                        {item.badge}
                      </span>
                    )}
                  </button>
                );
              })}
            </nav>
          </div>

          {/* Quick cloud stats box */}
          <div className="p-3.5 rounded-xl bg-vice-dark border border-vice-border text-xs space-y-2">
            <div className="flex items-center gap-2 text-slate-300 font-bold">
              <PlayCircle className="w-3.5 h-3.5 text-vice-cyan" />
              <span>Cloud Highlight Pipeline</span>
            </div>
            <p className="text-slate-400 text-[11px] leading-relaxed">
              Running automated capture on cloud worker. Clips are kept for 24 hours only.
            </p>
          </div>
        </div>

        <div className="pt-4 border-t border-vice-border/60 text-[11px] text-slate-400 space-y-1">
          <p className="font-semibold text-slate-300">Live Clipping Platform</p>
          <p>Production Cloud Edition</p>
        </div>
      </aside>

      {/* Mobile & Tablet Bottom Bar */}
      <nav className="fixed bottom-0 inset-x-0 z-30 lg:hidden border-t border-vice-border bg-vice-card/95 backdrop-blur-md px-1 py-1.5 flex items-center justify-around">
        {quickTabs.map((item) => {
          const Icon = item.icon;
          const isActive = currentTab === item.id;
          return (
            <button
              key={item.id}
              onClick={() => handleSelect(item.id)}
              className={`relative flex flex-col items-center gap-0.5 px-2.5 py-1 rounded-xl text-[10px] font-semibold transition-colors ${
                isActive ? 'text-vice-pink' : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Icon className="w-4 h-4" />
              <span className="truncate max-w-[70px]">{item.label}</span>
              {item.badge && (
                <span className="absolute -top-0.5 right-0.5 px-1.5 py-0 text-[9px] font-bold rounded-full bg-vice-pink text-white">
                  {item.badge}
                </span>
              )}
            </button>
          );
        })}
      </nav>
    </>
  );
};
