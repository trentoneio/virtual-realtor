import { Link, Route, Routes } from "react-router-dom";
import { AuthGate, SignOutButton } from "./auth";
import ThemeToggle from "./components/ThemeToggle";
import CriteriaPage from "./pages/CriteriaPage";
import ResultsPage from "./pages/ResultsPage";
import SearchesPage from "./pages/SearchesPage";

function ComingSoon({ title }: { title: string }) {
  return (
    <div className="page">
      <h1>{title}</h1>
      <p className="muted">Coming soon.</p>
    </div>
  );
}

export default function App() {
  return (
    <>
      <header className="app-header">
        <Link to="/" className="brand">
          Virtual Realtor
        </Link>
        <div className="header-actions">
          <ThemeToggle />
          <SignOutButton />
        </div>
      </header>
      <main>
        <AuthGate>
          <Routes>
            <Route path="/" element={<SearchesPage />} />
            <Route path="/searches/new" element={<CriteriaPage />} />
            <Route path="/searches/:id/edit" element={<CriteriaPage />} />
            <Route path="/searches/:id" element={<ResultsPage />} />
            <Route path="*" element={<ComingSoon title="Not found" />} />
          </Routes>
        </AuthGate>
      </main>
    </>
  );
}
