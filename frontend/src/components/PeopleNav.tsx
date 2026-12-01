import { NavLink } from "react-router-dom";

const subtab = ({ isActive }: { isActive: boolean }) => "subtab" + (isActive ? " active" : "");

export function PeopleNav() {
  return (
    <nav className="subtabs" aria-label="People sections">
      <NavLink to="/people" end className={subtab}>
        Feed
      </NavLink>
      <NavLink to="/people/directory" className={subtab}>
        People
      </NavLink>
      <NavLink to="/people/map" className={subtab}>
        Map
      </NavLink>
    </nav>
  );
}
