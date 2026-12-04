import type { HTMLAttributes } from "react";
import { cn } from "@/lib/utils";

const colors = {
  green: "bg-green-soft text-green-ink",
  yellow: "bg-yellow-soft text-yellow-ink",
  red: "bg-red-soft text-red-ink",
  neutral: "bg-paper text-muted",
  ink: "bg-ink text-white",
};

export function Badge({ tone = "neutral", className, ...props }: HTMLAttributes<HTMLSpanElement> & { tone?: keyof typeof colors }) {
  return <span className={cn("inline-flex items-center rounded-full px-2.5 py-1 text-xs font-medium", colors[tone], className)} {...props} />;
}
