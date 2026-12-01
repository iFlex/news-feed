import { Link } from "react-router-dom";
import { CategoryManager } from "../components/CategoryManager";

export default function SettingsPage() {
  return (
    <div>
      <div className="toolbar">
        <div>
          <p className="eyebrow">Configure</p>
          <h1 className="page-title">Categories</h1>
        </div>
      </div>
      <p className="muted small">
        Add, rename, recolor and reorder categories. To choose which sources feed each category, go to{" "}
        <Link to="/sources">Sources</Link>.
      </p>
      <CategoryManager />
    </div>
  );
}
