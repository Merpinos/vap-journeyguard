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
    <section className="overflow-hidden rounded-xl border border-[#D0D5DD] bg-white shadow-sm">
      <header className="flex items-center justify-between border-b border-[#E4E7EC] px-5 py-4">
        <h2 className="text-lg font-bold text-[#0A2540]">Pending Tasks</h2>
        <span className="text-xs font-semibold text-[#475467]">{tasks.length} tasks</span>
      </header>

      <div className="divide-y divide-[#E4E7EC]">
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
                  <p className="text-sm font-bold text-[#0A2540]">{task.task_type}</p>
                  <span className="rounded-md bg-[#F3F8FD] px-2 py-0.5 font-mono text-xs font-semibold text-[#123A6B]">
                    {task.status}
                  </span>
                </div>
                <p className="text-xs text-[#475467]">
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
                    className="min-h-[40px] rounded-lg border border-[#D0D5DD] bg-white px-3.5 text-sm font-semibold text-[#0A2540] hover:bg-[#F3F8FD] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
                  >
                    Retry now
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void onResolve(task.task_id)}
                    className="min-h-[40px] rounded-lg bg-[#123A6B] px-3.5 text-sm font-semibold text-white hover:bg-[#0A2540] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
                  >
                    Resolve
                  </button>
                </div>
              )}
            </div>
          );
        })}

        {tasks.length === 0 && (
          <p className="p-6 text-center text-sm text-[#475467]">
            No pending tasks for the selected journey.
          </p>
        )}
      </div>
    </section>
  );
}
