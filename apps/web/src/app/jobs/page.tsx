import { JobLibrary } from "@/features/catalog/catalog-pages";
import { ProtectedRoute } from "@/features/auth/protected-route";

export default function JobsPage() { return <ProtectedRoute><JobLibrary /></ProtectedRoute>; }
