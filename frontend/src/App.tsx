import { Navigate, NavLink, Route, Routes } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { AuthGate, SignOutButton } from "./components/AuthGate";
import AlertsPage from "./pages/AlertsPage";
import SearchPage from "./pages/SearchPage";
import StoriesPage from "./pages/StoriesPage";
import { NewStoryPage, StoryPage } from "./pages/StoryPages";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import FeedPage from "./pages/FeedPage";
import PeopleFeedPage from "./pages/PeopleFeedPage";
import PeopleDirectoryPage from "./pages/PeopleDirectoryPage";
import PeopleMapPage from "./pages/PeopleMapPage";
import PersonPage from "./pages/PersonPage";
import AuthorPage from "./pages/AuthorPage";
import SettingsPage from "./pages/SettingsPage";
import SourcesPage from "./pages/SourcesPage";
import InterestsPage from "./pages/InterestsPage";

const tabClass = ({ isActive }: { isActive: boolean }) => "tab" + (isActive ? " active" : "");

function StoriesTab() {
  const stories = useQuery({ queryKey: ["tracked"], queryFn: api.trackedStories, refetchInterval: 120_000 });
  const fresh = (stories.data ?? []).filter((s) => s.status === "active").reduce((n, s) => n + s.new_count, 0);
  return (
    <NavLink to="/stories" className={tabClass}>
      Stories{fresh > 0 && <span className="tab-count">{fresh}</span>}
    </NavLink>
  );
}

function TopSearch() {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  return (
    <form
      className="top-search"
      role="search"
      onSubmit={(e) => {
        e.preventDefault();
        navigate(q.trim() ? `/search?q=${encodeURIComponent(q.trim())}` : "/search");
        setQ("");
      }}
    >
      <input
        className="input"
        type="search"
        placeholder="Search…"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        aria-label="Search all articles"
      />
      <NavLink to="/search" className="search-icon" aria-label="Search">
        🔍
      </NavLink>
    </form>
  );
}

function AlertBell() {
  const unread = useQuery({ queryKey: ["alerts-unread"], queryFn: api.unreadAlerts, refetchInterval: 60_000 });
  const count = unread.data?.unread ?? 0;
  return (
    <NavLink to="/alerts" className={({ isActive }) => "bell" + (isActive ? " active" : "")} aria-label={`Alerts, ${count} unread`}>
      🔔{count > 0 && <span className="bell-count">{count > 99 ? "99+" : count}</span>}
    </NavLink>
  );
}

export default function App() {
  return (
    <AuthGate>
      <Shell />
    </AuthGate>
  );
}

function Shell() {
  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-inner">
          <NavLink to="/" className="brand">
            Newsfeed
          </NavLink>
          <nav className="tabs" aria-label="Main">
            <NavLink to="/" end className={tabClass}>
              News
            </NavLink>
            <NavLink to="/people" className={tabClass}>
              People
            </NavLink>
            <StoriesTab />
            <NavLink to="/sources" className={tabClass}>
              Sources
            </NavLink>
            <NavLink to="/interests" className={tabClass}>
              Interests
            </NavLink>
            <NavLink to="/settings" className={tabClass}>
              Settings
            </NavLink>
          </nav>
          <div className="topbar-end">
            <TopSearch />
            <AlertBell />
            <SignOutButton />
          </div>
        </div>
      </header>
      <main className="content">
        <Routes>
          <Route path="/" element={<FeedPage />} />
          <Route path="/people" element={<PeopleFeedPage />} />
          <Route path="/people/directory" element={<PeopleDirectoryPage />} />
          <Route path="/people/map" element={<PeopleMapPage />} />
          <Route path="/person/:id" element={<PersonPage />} />
          <Route path="/authors/:id" element={<AuthorPage />} />
          <Route path="/sources" element={<SourcesPage />} />
          <Route path="/interests" element={<InterestsPage />} />
          <Route path="/alerts" element={<AlertsPage />} />
          <Route path="/search" element={<SearchPage />} />
          <Route path="/stories" element={<StoriesPage />} />
          <Route path="/stories/new" element={<NewStoryPage />} />
          <Route path="/stories/:id" element={<StoryPage />} />
          <Route path="/sources/catalog" element={<SourcesPage />} />
          <Route path="/settings/sources" element={<Navigate to="/sources" replace />} />
          <Route path="/settings" element={<Navigate to="/settings/categories" replace />} />
          <Route path="/settings/:tab" element={<SettingsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  );
}
