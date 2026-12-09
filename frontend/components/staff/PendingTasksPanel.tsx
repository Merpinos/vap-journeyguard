"use client";

import type { TaskItem } from "../../lib/types";

interface PendingTasksPanelProps {
  tasks: TaskItem[];
  onRetryNow: (taskId: string) => Promise<void> | void;
  onResolve: (taskId: string) => Promise<void> | void;
  busyTaskId?: string | null;
}

export function PendingTasksPanel({
  tasks,
  onRetryNow,
  onResolve,
  busyTaskId,
}: PendingTasksPanelProps) {
  return (
    <section className="overflow-hidden rounded-xl border border-line bg-card shadow-sm">
      <header className="flex items-center justify-between border-b border-line-soft px-5 py-4">
        <h2 className="text-lg font-bold text-brand-900">Pending Tasks</h2>
        <span className="text-xs font-semibold text-muted">{tasks.length} tasks</span>
      </header>

      <div className="divide-y divide-line-soft">
        {tasks.map((task) => {
          const busy = busyTaskId === task.task_id;
          const terminal = task.status === "COMPLETED" || task.status === "CANCELLED";
          return (
            <div
              key={task.task_id}
              className="flex flex-wrap items-center justify-between gap-4 p-4"
            >
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-sm font-bold text-brand-900">{task.task_type}</p>
                  <span className="rounded-md bg-canvas px-2 py-0.5 font-mono text-xs font-semibold text-brand-800">
                    {task.status}
                  </span>
                </div>
                <p className="text-xs text-muted">
                  Waiting on: {task.depends_on_type}
                  {task.depends_on_ref ? ` (${task.depends_on_ref})` : ""} · Attempts: {task.attempts}
                  {task.last_error ? ` · Last error: ${task.last_error}` : ""}
                </p>
              </div>

              {!terminal && (
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void onRetryNow(task.task_id)}
                    className="min-h-[40px] rounded-lg border border-line bg-card px-3.5 text-sm font-semibold text-brand-900 hover:bg-canvas disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
                  >
                    Retry now
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void onResolve(task.task_id)}
                    className="min-h-[40px] rounded-lg bg-cobalt px-3.5 text-sm font-semibold text-white hover:bg-cobalt-hover disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-cobalt"
                  >
                    Resolve
                  </button>
                </div>
              )}
            </div>
          );
        })}

        {tasks.length === 0 && (
          <p className="p-6 text-center text-sm text-muted">
            No pending tasks for the selected journey.
          </p>
        )}
      </div>
    </section>
  );
}
