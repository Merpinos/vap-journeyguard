"use client";

import { useEffect, useRef, useState } from "react";
import { ensureDemoToken, wsBase } from "@/lib/api";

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
  const lastSeqRef = useRef(0);

  useEffect(() => {
    if (!journeyId) return;
    let ws: WebSocket | null = null;
    let closed = false;
    let pollTimer: ReturnType<typeof setInterval> | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let isOpen = false;
    let ticks = 0;
    lastSeqRef.current = 0;

    const scheduleReconnect = () => {
      if (!closed) reconnectTimer = setTimeout(connect, 3000);
    };

    const connect = async () => {
      try {
        const token = await ensureDemoToken(role);
        if (closed) return;
        const url = `${wsBase()}/ws/journeys/${journeyId}`;
        ws = new WebSocket(url);
        ws.onopen = () => {
          isOpen = true;
          setConnected(true);
          ws?.send(JSON.stringify({ token }));
        };
        ws.onmessage = (msg) => {
          try {
            const parsed = JSON.parse(String(msg.data)) as StreamEvent;
            if (typeof parsed.seq === "number") {
              const prev = lastSeqRef.current;
              if (prev > 0 && parsed.seq > prev + 1) {
                // Gap in seq triggers caller refetch (Section 16.5)
                onEventRef.current?.({ ...parsed, type: "journey.gap" });
              }
              lastSeqRef.current = parsed.seq;
              setLastSeq(parsed.seq);
            }
            onEventRef.current?.(parsed);
          } catch {
            // ignore non-json frames
          }
        };
        ws.onclose = () => {
          isOpen = false;
          setConnected(false);
          scheduleReconnect();
        };
        ws.onerror = () => {
          setConnected(false);
        };
      } catch {
        setConnected(false);
        scheduleReconnect();
      }
    };

    void connect();
    // 3-second polling fallback while the WebSocket is unavailable (Section 11.8); when the
    // stream is up, events are pushed and a slow 15s safety refresh is enough.
    pollTimer = setInterval(() => {
      ticks += 1;
      if (!isOpen || ticks % 5 === 0) {
        onEventRef.current?.({ type: "poll.tick" });
      }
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
