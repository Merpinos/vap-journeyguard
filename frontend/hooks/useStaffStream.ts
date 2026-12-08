"use client";

import { useEffect, useRef, useState } from "react";
import { ensureDemoToken, WS_BASE } from "@/lib/api";

export interface StaffStreamEvent {
  v?: number;
  type: string;
  journey_id?: string;
  escalation_id?: string;
  urgency?: string;
  ts?: string;
  [key: string]: unknown;
}

export function useStaffStream(
  onEvent?: (ev: StaffStreamEvent) => void,
  onFallbackPoll?: () => void
) {
  const [connected, setConnected] = useState(false);
  const onEventRef = useRef(onEvent);
  const onFallbackRef = useRef(onFallbackPoll);
  onEventRef.current = onEvent;
  onFallbackRef.current = onFallbackPoll;

  useEffect(() => {
    let ws: WebSocket | null = null;
    let closed = false;
    let pollTimer: ReturnType<typeof setInterval> | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

    const connect = async () => {
      try {
        const token = await ensureDemoToken("staff");
        if (closed) return;
        ws = new WebSocket(`${WS_BASE}/ws/staff`);
        ws.onopen = () => {
          setConnected(true);
          ws?.send(JSON.stringify({ token }));
        };
        ws.onmessage = (msg) => {
          try {
            const parsed = JSON.parse(String(msg.data)) as StaffStreamEvent;
            onEventRef.current?.(parsed);
          } catch {
            // ignore malformed frame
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

    pollTimer = setInterval(() => {
      onFallbackRef.current?.();
    }, 3000);

    return () => {
      closed = true;
      if (pollTimer) clearInterval(pollTimer);
      if (reconnectTimer) clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, []);

  return { connected };
}
