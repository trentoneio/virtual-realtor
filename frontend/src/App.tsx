import { Link, Route, Routes } from "react-router-dom";
import ThemeToggle from "./components/ThemeToggle";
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
        <ThemeToggle />
      </header>
      <main>
        <Routes>
          <Route path="/" element={<SearchesPage />} />
          <Route
            path="/searches/new"
            element={<ComingSoon title="New search" />}
          />
          <Route
            path="/searches/:id/edit"
            element={<ComingSoon title="Edit search" />}
          />
          <Route
            path="/searches/:id"
            element={<ComingSoon title="Results" />}
          />
          <Route path="*" element={<ComingSoon title="Not found" />} />
        </Routes>
      </main>
    </>
  );
}
