import { AppShell } from "@/components/app-shell";
import { ProtectedRoute } from "@/features/auth/protected-route";
import { ForecastWorkspace } from "@/features/forecasts/forecast-workspace";

export default function ForecastsPage() {
  return (
    <ProtectedRoute>
      <AppShell>
        <ForecastWorkspace />
      </AppShell>
    </ProtectedRoute>
  );
}
