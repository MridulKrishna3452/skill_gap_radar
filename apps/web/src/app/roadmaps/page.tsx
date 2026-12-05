import { AppShell } from "@/components/app-shell";
import { ProtectedRoute } from "@/features/auth/protected-route";
import { RoadmapsWorkspace } from "@/features/learning/roadmaps-workspace";

export default function RoadmapsPage() {
  return (
    <ProtectedRoute>
      <AppShell>
        <RoadmapsWorkspace />
      </AppShell>
    </ProtectedRoute>
  );
}
