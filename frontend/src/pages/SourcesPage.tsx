import { NavLink, useLocation } from "react-router-dom";
import { CatalogBrowser } from "../components/CatalogBrowser";
import { SourceManager } from "../components/SourceManager";

const subtab = ({ isActive }: { isActive: boolean }) => "subtab" + (isActive ? " active" : "");

export default function SourcesPage() {
  const isCatalog = useLocation().pathname.startsWith("/sources/catalog");
  return (
    <div>
      <div className="toolbar">
        <div>
          <p className="eyebrow">Where your news comes from</p>
          <h1 className="page-title">Sources</h1>
        </div>
      </div>
      <nav className="subtabs" aria-label="Sources sections">
        <NavLink to="/sources" end className={subtab}>
          My sources
        </NavLink>
        <NavLink to="/sources/catalog" className={subtab}>
          Catalog
        </NavLink>
      </nav>
      {isCatalog ? <CatalogBrowser /> : <SourceManager />}
    </div>
  );
}
