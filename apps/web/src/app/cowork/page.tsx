import { AppShell } from "@/components/app-shell";
import { ProtectedRoute } from "@/features/auth/protected-route";
import { CoworkSetup } from "@/features/cowork/cowork-setup";

export default function CoworkPage() {
  return <ProtectedRoute><AppShell><CoworkSetup /></AppShell></ProtectedRoute>;
}
