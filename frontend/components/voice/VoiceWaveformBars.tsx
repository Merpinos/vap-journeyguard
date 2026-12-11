"use client";

export type WaveformMode =
  | "idle"
  | "connecting"
  | "listening"
  | "user_speaking"
  | "thinking"
  | "assistant_speaking";

interface VoiceWaveformBarsProps {
  bars: number[];
  mode: WaveformMode;
}

const MODE_LABELS: Record<WaveformMode, string> = {
  idle: "Ready to talk",
  connecting: "Connecting...",
  listening: "Listening live",
  user_speaking: "You are speaking",
  thinking: "Vaani is thinking...",
  assistant_speaking: "Vaani is speaking",
};

const BAR_MULTIPLIERS = [0.68, 0.92, 1.0, 0.92, 0.68];

export function VoiceWaveformBars({ bars, mode }: VoiceWaveformBarsProps) {
  const safeBars = [0, 1, 2, 3, 4].map((idx) => {
    const raw = bars[idx] ?? 0;
    return Math.max(0, Math.min(1, Number.isFinite(raw) ? raw : 0));
  });

  // On the navy call panel: Vaani speaks in champagne gold, the caller in soft white. No glows.
  const barColor =
    mode === "user_speaking"
      ? "bg-canvas"
      : mode === "assistant_speaking"
        ? "bg-vermilion"
        : mode === "thinking" || mode === "connecting"
          ? "bg-brand-300 animate-pulse"
          : mode === "listening"
            ? "bg-brand-300/70"
            : "bg-white/30";

  const pillColor =
    mode === "user_speaking"
      ? "bg-canvas/15 text-canvas border-canvas/30"
      : mode === "assistant_speaking"
        ? "bg-vermilion/20 text-action-surface border-vermilion/40"
        : mode === "thinking" || mode === "connecting"
          ? "bg-white/10 text-brand-200 border-white/20"
          : "bg-white/10 text-brand-100 border-white/20";

  return (
    <div
      role="status"
      aria-label={`Voice audio activity: ${MODE_LABELS[mode]}`}
      data-wave-mode={mode}
      className="flex flex-col items-center gap-2.5"
    >
      <div className="flex h-16 items-center justify-center gap-2 rounded-xl border border-white/10 bg-white/5 px-6 py-2">
        {safeBars.map((level, idx) => {
          let heightPx = 10;
          if (mode === "user_speaking" || mode === "assistant_speaking") {
            const boosted = Math.max(0.14, Math.min(1, level * BAR_MULTIPLIERS[idx] + 0.08));
            heightPx = Math.round(12 + boosted * 38);
          } else if (mode === "thinking" || mode === "connecting") {
            heightPx = [18, 28, 36, 28, 18][idx];
          } else if (mode === "listening") {
            heightPx = [12, 16, 22, 16, 12][idx];
          }
          return (
            <span
              key={idx}
              data-testid={`waveform-bar-${idx}`}
              style={{ height: `${heightPx}px` }}
              className={`w-2.5 rounded-full transition-all duration-75 ${barColor}`}
            />
          );
        })}
      </div>
      <span
        className={`rounded-full border px-3 py-0.5 text-xs font-semibold tracking-wide ${pillColor}`}
      >
        {MODE_LABELS[mode]}
      </span>
    </div>
  );
}
