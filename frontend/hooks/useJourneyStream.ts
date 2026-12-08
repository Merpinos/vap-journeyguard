"use client";

import { useEffect, useRef, useState } from "react";
import { ensureDemoToken, WS_BASE } from "@/lib/api";

export interface StreamEvent {
  v?: number;
  type: string;
  journey_id?: string;
  journey_code?: string;
  seq?: number;
  event_type?: string;
  state?: string;
  ts?: string;
}

export function useJourneyStream(
  journeyId: string | null,
  onEvent?: (ev: StreamEvent) => void,
  role: string = "staff"
) {
  const [connected, setConnected] = useState(false);
  const [lastSeq, setLastSeq] = useState<number>(0);
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;

  useEffect(() => {
    if (!journeyId) return;
    let ws: WebSocket | null = null;
    let closed = false;
    let pollTimer: ReturnType<typeof setInterval> | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

    const connect = async () => {
      try {
        const token = await ensureDemoToken(role);
        if (closed) return;
        const url = `${WS_BASE}/ws/journeys/${journeyId}`;
        ws = new WebSocket(url);
        ws.onopen = () => {
          setConnected(true);
          ws?.send(JSON.stringify({ token }));
        };
        ws.onmessage = (msg) => {
          try {
            const parsed = JSON.parse(String(msg.data)) as StreamEvent;
            if (typeof parsed.seq === "number") {
              setLastSeq((prev) => {
                if (prev > 0 && parsed.seq! > prev + 1) {
                  // Gap in seq triggers caller refetch (Section 16.5)
                  onEventRef.current?.({ ...parsed, type: "journey.gap" });
                }
                return parsed.seq!;
              });
            }
            onEventRef.current?.(parsed);
          } catch {
            // ignore non-json frames
          }
        };
        ws.onclose = () => {
          setConnected(false);
          if (!closed) {
            reconnectTimer = setTimeout(connect, 3000);
          }
        };
        ws.onerror = () => {
          setConnected(false);
        };
      } catch {
        setConnected(false);
      }
    };

    void connect();
    // 3-second polling fallback if WebSocket is unavailable (Section 11.8)
    pollTimer = setInterval(() => {
      onEventRef.current?.({ type: "poll.tick" });
    }, 3000);

    return () => {
      closed = true;
      if (pollTimer) clearInterval(pollTimer);
      if (reconnectTimer) clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, [journeyId, role]);

  return { connected, lastSeq };
}
