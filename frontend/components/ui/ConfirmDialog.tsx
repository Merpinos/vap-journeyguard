"use client";

interface ConfirmDialogProps {
  open: boolean;
  title: string;
  message: string;
  confirmLabel?: string;
  onConfirm: () => void;
  onCancel: () => void;
}

export function ConfirmDialog({
  open,
  title,
  message,
  confirmLabel = "Confirm",
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  if (!open) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="confirm-dialog-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#0A2540]/40 p-4 backdrop-blur-xs"
    >
      <div className="w-full max-w-md rounded-xl border border-[#D0D5DD] bg-white p-6 shadow-xl">
        <h2 id="confirm-dialog-title" className="text-lg font-semibold text-[#0A2540]">
          {title}
        </h2>
        <p className="mt-2 text-sm text-[#475467]">{message}</p>
        <div className="mt-5 flex justify-end gap-3">
          <button
            type="button"
            onClick={onCancel}
            className="min-h-[44px] rounded-lg border border-[#D0D5DD] bg-white px-4 text-sm font-semibold text-[#101828] hover:bg-[#F3F8FD] focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={onConfirm}
            className="min-h-[44px] rounded-lg bg-[#123A6B] px-4 text-sm font-semibold text-white hover:bg-[#0A2540] focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
