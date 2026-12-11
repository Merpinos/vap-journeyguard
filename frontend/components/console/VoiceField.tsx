"use client";

import { useEffect, useRef } from "react";

export type VoiceMode = "idle" | "listening" | "speaking" | "processing";

/** How each mode moves: overall height, how lively the voice is, and how fast the strands travel. */
const MOTION: Record<VoiceMode, { amp: number; jitter: number; speed: number }> = {
  idle: { amp: 0.3, jitter: 0.08, speed: 0.45 },
  listening: { amp: 0.48, jitter: 0.4, speed: 0.85 },
  speaking: { amp: 0.82, jitter: 0.55, speed: 1.25 },
  processing: { amp: 0.26, jitter: 0.1, speed: 2.2 },
};

const STRANDS = [
  { color: [168, 182, 207], alpha: 0.95, freq: 1.0, phase: 0, scale: 1 }, // soft navy (brand-300)
  { color: [232, 236, 244], alpha: 0.75, freq: 1.18, phase: 1.1, scale: 0.82 }, // near white
  { color: [168, 182, 207], alpha: 0.55, freq: 0.86, phase: 2.3, scale: 0.68 },
  { color: [198, 165, 106], alpha: 0.8, freq: 1.32, phase: 3.4, scale: 0.55 }, // champagne gold
  { color: [232, 236, 244], alpha: 0.35, freq: 0.72, phase: 4.2, scale: 0.92 },
  { color: [86, 114, 160], alpha: 0.5, freq: 1.5, phase: 5.1, scale: 0.4 }, // royal (brand-500)
];

/**
 * A living voice field: strands of light that breathe while idle, ripple with the caller while listening,
 * swell while the receptionist speaks and shimmer across while she thinks. Honors reduced motion.
 */
export function VoiceField({
  mode,
  level,
  className = "",
  label,
}: {
  mode: VoiceMode;
  /** Optional live loudness 0..1 (from a microphone or player); otherwise the motion is synthesised. */
  level?: number;
  className?: string;
  label: string;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const modeRef = useRef(mode);
  const levelRef = useRef(level);
  modeRef.current = mode;
  levelRef.current = level;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const reduced = typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    let w = 0;
    let h = 0;
    const resize = () => {
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const rect = canvas.getBoundingClientRect();
      w = rect.width;
      h = rect.height;
      canvas.width = Math.max(1, Math.round(w * dpr));
      canvas.height = Math.max(1, Math.round(h * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(resize) : null;
    ro?.observe(canvas);

    let raf = 0;
    let t = 0;
    let last = performance.now();
    const eased = { amp: MOTION[modeRef.current].amp, jitter: 0, speed: 1 };

    const draw = (now: number) => {
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      const target = MOTION[modeRef.current];
      // Ease between modes so a change of state flows rather than jumps.
      eased.amp += (target.amp - eased.amp) * Math.min(1, dt * 3);
      eased.jitter += (target.jitter - eased.jitter) * Math.min(1, dt * 3);
      eased.speed += (target.speed - eased.speed) * Math.min(1, dt * 2);
      t += dt * eased.speed;

      ctx.clearRect(0, 0, w, h);
      const mid = h / 2;
      // A voice-like envelope: syllables come and go.
      const live = levelRef.current;
      const syllables =
        live !== undefined
          ? 0.35 + live * 1.3
          : 0.62 + 0.38 * Math.sin(t * 5.3) * Math.sin(t * 2.1 + 1) + 0.25 * Math.sin(t * 11.7) * eased.jitter;
      const amp = h * 0.42 * eased.amp * Math.max(0.15, syllables);
      const step = Math.max(3, w / 240);
      const shimmerX = modeRef.current === "processing" ? ((t * 0.35) % 1.4) - 0.2 : -1;

      STRANDS.forEach((s, i) => {
        const [r, g, b] = s.color;
        for (let x = 0; x <= w; x += step) {
          const u = x / w;
          const envelope = Math.pow(Math.sin(Math.PI * u), 2.2); // calm at both ends, like a held breath
          const wave =
            Math.sin(u * Math.PI * 4 * s.freq + t * 2.4 + s.phase) * 0.7 +
            Math.sin(u * Math.PI * 9 * s.freq - t * 3.1 + s.phase * 2) * 0.3 * (0.4 + eased.jitter);
          const y = mid + wave * amp * envelope * s.scale;
          const glint = shimmerX >= 0 ? Math.exp(-Math.pow((u - shimmerX) * 9, 2)) : 0;
          const a = s.alpha * (0.25 + 0.75 * envelope) * (0.55 + 0.45 * Math.sin(u * 40 + t * 3 + i)) + glint * 0.6;
          const size = 0.8 + envelope * 1.3 + glint * 1.2;
          ctx.fillStyle = `rgba(${r},${g},${b},${Math.min(1, a).toFixed(3)})`;
          ctx.beginPath();
          ctx.arc(x, y, size, 0, Math.PI * 2);
          ctx.fill();
        }
      });
      // The quiet baseline the strands rise from.
      ctx.fillStyle = "rgba(232,236,244,0.08)";
      ctx.fillRect(0, mid - 0.5, w, 1);

      if (!reduced) raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(raf);
      ro?.disconnect();
    };
  }, []);

  return <canvas ref={canvasRef} role="img" aria-label={label} className={`block h-full w-full ${className}`} />;
}
