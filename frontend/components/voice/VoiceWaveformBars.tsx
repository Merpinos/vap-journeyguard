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

  const barColor =
    mode === "user_speaking"
      ? "bg-[#34D399] shadow-[0_0_12px_rgba(52,211,153,0.65)]"
      : mode === "assistant_speaking"
        ? "bg-[#38BDF8] shadow-[0_0_12px_rgba(56,189,248,0.65)]"
        : mode === "thinking" || mode === "connecting"
          ? "bg-[#FBBF24] animate-pulse"
          : mode === "listening"
            ? "bg-[#93C5FD]"
            : "bg-white/40";

  const pillColor =
    mode === "user_speaking"
      ? "bg-[#1B7F4B]/30 text-[#6EE7B7] border-[#34D399]/50"
      : mode === "assistant_speaking"
        ? "bg-[#0284C7]/30 text-[#7DD3FC] border-[#38BDF8]/50"
        : mode === "thinking" || mode === "connecting"
          ? "bg-[#B45309]/30 text-[#FDE68A] border-[#FBBF24]/40"
          : "bg-white/10 text-[#E3EFFA] border-white/25";

  return (
    <div
      role="status"
      aria-label={`Voice audio activity: ${MODE_LABELS[mode]}`}
      data-wave-mode={mode}
      className="flex flex-col items-center gap-2.5"
    >
      <div className="flex h-16 items-center justify-center gap-2 rounded-2xl border border-white/15 bg-white/10 px-6 py-2 backdrop-blur-xs">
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
