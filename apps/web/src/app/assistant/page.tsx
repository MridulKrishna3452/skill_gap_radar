import { AppShell } from "@/components/app-shell";
import { AssistantWorkspace } from "@/features/assistant/assistant-workspace";
import { ProtectedRoute } from "@/features/auth/protected-route";

export default function AssistantPage() {
  return (
    <ProtectedRoute>
      <AppShell>
        <AssistantWorkspace />
      </AppShell>
    </ProtectedRoute>
  );
}
