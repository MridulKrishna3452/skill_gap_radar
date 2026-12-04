import { ResumeLibrary } from "@/features/catalog/catalog-pages";
import { ProtectedRoute } from "@/features/auth/protected-route";

export default function ResumesPage() { return <ProtectedRoute><ResumeLibrary /></ProtectedRoute>; }
