import { CoworkWorkspace } from "@/features/cowork/cowork-workspace";
import { ProtectedRoute } from "@/features/auth/protected-route";

export default function CoworkSessionPage() {
  return <ProtectedRoute><CoworkWorkspace /></ProtectedRoute>;
}
