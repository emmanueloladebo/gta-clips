import React, { useState } from 'react';
import { useFeedback } from '../feedback';
import { Sliders, Cpu, Zap, Loader2 } from 'lucide-react';
import { AiModelSettings } from '../types';
import { PageHeader, SectionTitle, Toggle, cardCls } from '../ui';

/* ─────────────────────────────────────────────────────────────
   Settings.

   Only things you can change . Team management, system health and revenue now
   have their own pages under Admin, so this screen stays short and every item
   on it is an actual setting.
   ───────────────────────────────────────────────────────────── */

interface SettingsViewProps {
  aiSettings: AiModelSettings | null;
  onToggleRouter?: () => Promise<void>;
  onUpdateAiSettings?: (data: Partial<AiModelSettings>) => Promise<void>;
}

export const SettingsView: React.FC<SettingsViewProps> = ({
  aiSettings,
  onToggleRouter,
  onUpdateAiSettings,
}) => {
  const feedback = useFeedback();
  const [toggling, setToggling] = useState(false);
  const [openrouterModelDraft, setOpenrouterModelDraft] = useState(
    aiSettings?.openrouter_model_id || 'nvidia/nemotron-3.5-lightning:free',
  );
  const [savingOrModel, setSavingOrModel] = useState(false);
  const [fastrouterModelDraft, setFastrouterModelDraft] = useState(
    aiSettings?.fastrouter_model_id || 'deepseek/deepseek-v4.1-flash-1214',
  );
  const [savingFrModel, setSavingFrModel] = useState(false);

  const isRouterActive = aiSettings ? aiSettings.router_enabled : true;
  const isGroqActive = aiSettings?.groq_enabled ?? true;
  const isFastRouterActive = aiSettings?.fastrouter_enabled ?? true;
  const isOpenRouterActive = aiSettings?.openrouter_enabled ?? true;
  const primaryProvider = aiSettings?.primary_provider ?? '9router';

  const handleUpdateAi = async (patch: Partial<AiModelSettings>) => {
    if (!onUpdateAiSettings) return;
    setToggling(true);
    try {
      await onUpdateAiSettings(patch);
    } catch (err: any) {
      feedback.error(err.message || 'Failed to update AI settings');
    } finally {
      setToggling(false);
    }
  };

  const handleToggle = async () => {
    if (!onToggleRouter) return;
    setToggling(true);
    try {
      await onToggleRouter();
    } catch (err: any) {
      feedback.error(err.message || 'Failed to toggle AI model');
    } finally {
      setToggling(false);
    }
  };

  const handleSaveOpenRouterModel = async () => {
    if (!onUpdateAiSettings || !openrouterModelDraft.trim()) return;
    setSavingOrModel(true);
    try {
      await onUpdateAiSettings({ openrouter_model_id: openrouterModelDraft.trim() });
      feedback.success('OpenRouter model saved.');
    } catch (err: any) {
      feedback.error(err.message || 'Failed to save OpenRouter model');
    } finally {
      setSavingOrModel(false);
    }
  };

  const handleSaveFastRouterModel = async () => {
    if (!onUpdateAiSettings || !fastrouterModelDraft.trim()) return;
    setSavingFrModel(true);
    try {
      await onUpdateAiSettings({ fastrouter_model_id: fastrouterModelDraft.trim() });
      feedback.success('FastRouter model saved.');
    } catch (err: any) {
      feedback.error(err.message || 'Failed to save FastRouter model');
    } finally {
      setSavingFrModel(false);
    }
  };

  return (
    <div className="space-y-7">
      <PageHeader
        icon={Sliders}
        eyebrow="Admin · Settings"
        title="Settings"
        subtitle="Which AI engine finds highlights, and how the fallbacks are configured."
      />

      {/* ── AI Engine & Credit Control ───────────────────────── */}
      <section className="space-y-3">
        <SectionTitle>
          <span className="inline-flex items-center gap-2">
            <Cpu className="h-3.5 w-3.5 text-tally" />
            AI Highlight Engine Control
          </span>
        </SectionTitle>

        <div className={`${cardCls} space-y-5 p-6`}>
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <p className="max-w-xl text-xs leading-relaxed text-dim">
              Choose your primary AI engine and toggle any provider on or off. If the primary engine hits a limit, the worker automatically falls back to the next enabled engine.
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-semibold text-dim">Primary:</span>
              {(['9router', 'groq', 'fastrouter', 'openrouter'] as const).map((prov) => (
                <button
                  key={prov}
                  type="button"
                  disabled={toggling}
                  onClick={() => handleUpdateAi({ primary_provider: prov })}
                  className={`rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors ${
                    primaryProvider === prov
                      ? 'border-tally bg-tally/15 text-tally'
                      : 'border-line bg-ink text-dim hover:text-white'
                  }`}
                >
                  {prov === '9router' ? '9router' : prov === 'groq' ? 'Groq' : prov === 'fastrouter' ? 'FastRouter' : 'OpenRouter'}
                </button>
              ))}
            </div>
          </div>

          {/* 3-Engine Status Comparison Cards */}
          <div className="grid grid-cols-1 gap-4 pt-1 md:grid-cols-2 xl:grid-cols-4">
            {/* 9router Card */}
            <div
              className={`space-y-3 rounded-xl border p-4 transition-colors ${
                isRouterActive ? 'border-tally/40 bg-ink' : 'border-line bg-ink opacity-60'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-white">9router Gateway</div>
                  <span className="mt-1 inline-block rounded-md border border-line bg-ink px-2 py-0.5 font-mono text-[10px] text-dim">
                    {aiSettings?.router_model_id || 'openai/gpt-6-luna'}
                  </span>
                </div>
                <Toggle
                  checked={isRouterActive}
                  onChange={() => handleToggle()}
                  disabled={toggling}
                  label="Toggle 9router"
                />
              </div>
              <p className="text-xs leading-relaxed text-dim">
                Finds viral clips, drama, and funny moments using GPT-6 Luna. Turn this off anytime to save credits.
              </p>
              <div className="flex items-center justify-between border-t border-line pt-2 text-[11px] text-dim">
                <span>{primaryProvider === '9router' ? 'Primary engine' : 'Fallback'}</span>
                <span className={isRouterActive ? 'font-semibold text-emerald-400' : 'text-faint'}>
                  {isRouterActive ? 'Enabled' : 'Paused'}
                </span>
              </div>
            </div>

            {/* Groq Card */}
            <div
              className={`space-y-3 rounded-xl border p-4 transition-colors ${
                isGroqActive ? 'border-tally/40 bg-ink' : 'border-line bg-ink opacity-60'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-white">Groq GPT-OSS</div>
                  <span className="mt-1 inline-block rounded-md border border-line bg-ink px-2 py-0.5 font-mono text-[10px] text-dim">
                    {aiSettings?.groq_model_id || 'openai/gpt-oss-120b'}
                  </span>
                </div>
                <Toggle
                  checked={isGroqActive}
                  onChange={() => handleUpdateAi({ groq_enabled: !isGroqActive })}
                  disabled={toggling}
                  label="Toggle Groq"
                />
              </div>
              <p className="text-xs leading-relaxed text-dim">
                Fast Groq cloud scoring. Automatically steps in when 9router is paused or unavailable.
              </p>
              <div className="flex items-center justify-between border-t border-line pt-2 text-[11px] text-dim">
                <span>{primaryProvider === 'groq' ? 'Primary engine' : 'Fallback'}</span>
                <span className={isGroqActive ? 'font-semibold text-emerald-400' : 'text-faint'}>
                  {isGroqActive ? 'Enabled' : 'Paused'}
                </span>
              </div>
            </div>

            {/* FastRouter Card */}
            <div
              className={`space-y-3 rounded-xl border p-4 transition-colors ${
                isFastRouterActive ? 'border-tally/40 bg-ink' : 'border-line bg-ink opacity-60'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-white">FastRouter</div>
                  <span className="mt-1 inline-block max-w-full truncate rounded-md border border-line bg-ink px-2 py-0.5 font-mono text-[10px] text-dim">
                    {aiSettings?.fastrouter_model_id || 'deepseek/deepseek-v4.1-flash-1214'}
                  </span>
                </div>
                <Toggle
                  checked={isFastRouterActive}
                  onChange={() => handleUpdateAi({ fastrouter_enabled: !isFastRouterActive })}
                  disabled={toggling}
                  label="Toggle FastRouter"
                />
              </div>
              <p className="text-xs leading-relaxed text-dim">
                Fast paid fallback through FastRouter. Steps in right after Groq before the slower free OpenRouter models.
              </p>
              <div className="flex items-center gap-1.5">
                <input
                  type="text"
                  value={fastrouterModelDraft}
                  onChange={(e) => setFastrouterModelDraft(e.target.value)}
                  placeholder="deepseek/deepseek-v4.1-flash-1214"
                  className="min-w-0 flex-1 rounded-lg border border-line bg-panel px-2.5 py-1 font-mono text-[11px] text-white focus:border-accent focus:outline-none"
                />
                <button
                  type="button"
                  onClick={handleSaveFastRouterModel}
                  disabled={savingFrModel}
                  className="rounded-lg border border-line bg-panel2 px-2.5 py-1 text-[11px] font-semibold text-white hover:border-lineS disabled:opacity-50"
                >
                  {savingFrModel ? '...' : 'Save'}
                </button>
              </div>
              <div className="flex items-center justify-between border-t border-line pt-2 text-[11px] text-dim">
                <span>{primaryProvider === 'fastrouter' ? 'Primary engine' : 'Fallback'}</span>
                <span className={aiSettings?.fastrouter_available ? 'font-semibold text-emerald-400' : 'text-amber-400'}>
                  {aiSettings?.fastrouter_available
                    ? isFastRouterActive
                      ? 'Key ready'
                      : 'Paused'
                    : 'Add FASTROUTER_API_KEY'}
                </span>
              </div>
            </div>

            {/* OpenRouter Free Card */}
            <div
              className={`space-y-3 rounded-xl border p-4 transition-colors ${
                isOpenRouterActive ? 'border-tally/40 bg-ink' : 'border-line bg-ink opacity-60'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-white">OpenRouter (Free)</div>
                  <span className="mt-1 inline-block truncate rounded-md border border-line bg-ink px-2 py-0.5 font-mono text-[10px] text-dim">
                    {aiSettings?.openrouter_model_id || 'nvidia/nemotron-3.5-lightning:free'}
                  </span>
                </div>
                <Toggle
                  checked={isOpenRouterActive}
                  onChange={() => handleUpdateAi({ openrouter_enabled: !isOpenRouterActive })}
                  disabled={toggling}
                  label="Toggle OpenRouter"
                />
              </div>
              <p className="text-xs leading-relaxed text-dim">
                Uses free OpenRouter models (Nemotron 3.5 Lightning, OpenRouter Free, or Particle) with zero per-token cost.
              </p>
              <div className="flex flex-wrap gap-1.5">
                {[
                  { label: 'Nemotron 3.5 Lightning', id: 'nvidia/nemotron-3.5-lightning:free' },
                  { label: 'OpenRouter Free', id: 'openrouter/free' },
                  { label: 'Particle 1', id: 'particle-ai/particle-1:free' },
                ].map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => {
                      setOpenrouterModelDraft(preset.id);
                      handleUpdateAi({ openrouter_model_id: preset.id });
                    }}
                    className={`rounded-md border px-2 py-0.5 text-[10px] font-medium transition-colors ${
                      (aiSettings?.openrouter_model_id || openrouterModelDraft) === preset.id
                        ? 'border-tally bg-tally/15 text-tally'
                        : 'border-line bg-panel text-dim hover:text-white'
                    }`}
                  >
                    {preset.label}
                  </button>
                ))}
              </div>
              <div className="flex items-center gap-1.5">
                <input
                  type="text"
                  value={openrouterModelDraft}
                  onChange={(e) => setOpenrouterModelDraft(e.target.value)}
                  placeholder="nvidia/nemotron-3.5-lightning:free"
                  className="min-w-0 flex-1 rounded-lg border border-line bg-panel px-2.5 py-1 font-mono text-[11px] text-white focus:border-accent focus:outline-none"
                />
                <button
                  type="button"
                  onClick={handleSaveOpenRouterModel}
                  disabled={savingOrModel}
                  className="rounded-lg border border-line bg-panel2 px-2.5 py-1 text-[11px] font-semibold text-white hover:border-lineS disabled:opacity-50"
                >
                  {savingOrModel ? '...' : 'Save'}
                </button>
              </div>
              <div className="flex items-center justify-between border-t border-line pt-2 text-[11px] text-dim">
                <span>{primaryProvider === 'openrouter' ? 'Primary engine' : 'Fallback'}</span>
                <span className={aiSettings?.openrouter_available ? 'font-semibold text-emerald-400' : 'text-amber-400'}>
                  {aiSettings?.openrouter_available
                    ? isOpenRouterActive
                      ? 'Key ready'
                      : 'Paused'
                    : 'Add OPENROUTER_API_KEY'}
                </span>
              </div>
            </div>
          </div>

          {/* Helpful Explanation Note */}
          <div className="flex items-start gap-3 rounded-xl border border-line bg-ink p-3.5 text-xs">
            <Zap className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
            <p className="leading-relaxed text-dim">
              <strong className="text-white">Smart Failover: </strong>
              If your primary engine hits a rate limit (429) or runs out of credits, the worker automatically tries the next enabled engine (Groq, FastRouter, OpenRouter, or 9router) without throwing away your recorded segments.
            </p>
          </div>
        </div>
      </section>

    </div>
  );
};
