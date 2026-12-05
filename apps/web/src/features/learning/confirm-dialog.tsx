"use client";

import { useEffect, useRef } from "react";
import { Button } from "@/components/ui/button";

export type Confirmation = {
  title: string;
  body: string;
  action: string;
  onConfirm: () => void;
};

/** Native modal dialog: the browser traps focus, closes on Escape and restores focus. */
export function ConfirmDialog({ request, onClose }: { request: Confirmation | null; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = ref.current;
    if (request && dialog && !dialog.open) dialog.showModal();
  }, [request]);

  if (!request) return null;
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      aria-labelledby="confirm-title"
      aria-describedby="confirm-body"
      className="m-auto w-[min(28rem,calc(100%-2rem))] rounded-xl border border-line bg-white p-6 text-ink shadow-xl backdrop:bg-ink/40"
    >
      <h2 id="confirm-title" className="text-xl font-semibold">{request.title}</h2>
      <p id="confirm-body" className="mt-2 text-sm leading-6 text-muted">{request.body}</p>
      <div className="mt-5 flex flex-wrap justify-end gap-2">
        <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
        <Button
          type="button"
          onClick={() => {
            request.onConfirm();
            onClose();
          }}
        >
          {request.action}
        </Button>
      </div>
    </dialog>
  );
}
