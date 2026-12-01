import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import type { MapPerson } from "../types";
import { Avatar } from "../components/Avatar";
import { BubbleMap } from "../components/BubbleMap";
import { PeopleNav } from "../components/PeopleNav";

export default function PeopleMapPage() {
  // Keyed under "people" so anything that invalidates people also refreshes the map.
  const map = useQuery({ queryKey: ["people", "map"], queryFn: api.peopleMap, refetchInterval: 60_000 });
  const peopleById = new Map<number, MapPerson>((map.data?.people ?? []).map((p): [number, MapPerson] => [p.id, p]));
  const areaCount = map.data?.areas.filter((a) => a.id !== 0).length ?? 0;

  return (
    <div>
      <div className="toolbar">
        <div>
          <p className="eyebrow">{map.data ? `${areaCount} ${areaCount === 1 ? "area" : "areas"}` : "Areas"}</p>
          <h1 className="page-title">People Map</h1>
        </div>
      </div>
      <PeopleNav />

      {map.isPending && <p className="muted">Loading…</p>}
      {map.isError && <p className="error">{map.error.message}</p>}

      {map.isSuccess && map.data.people.length === 0 && (
        <div className="empty">
          <p>Follow some people to see them grouped by the areas they cover.</p>
          <Link className="btn primary" to="/people/directory">
            Follow someone
          </Link>
        </div>
      )}

      {map.isSuccess && map.data.people.length > 0 && (
        <>
          <BubbleMap data={map.data} />

          <section className="area-list" aria-label="Areas and people">
            {map.data.areas.map((area) => (
              <div key={area.id} className="area-list-row">
                <h3 className="area-list-title" style={{ borderColor: area.color }}>
                  {area.icon} {area.name}
                  <span className="muted small"> · {area.members.length}</span>
                </h3>
                <div className="area-list-people">
                  {area.members.map((m) => {
                    const p = peopleById.get(m.person_id);
                    if (!p) return null;
                    return (
                      <Link key={p.id} to={`/person/${p.id}`} className={"person-chip" + (p.muted ? " is-muted" : "")}>
                        <Avatar name={p.name} url={p.photo_url} size={22} />
                        {p.name}
                        {m.origin === "manual" && <span className="muted small"> (added)</span>}
                      </Link>
                    );
                  })}
                </div>
              </div>
            ))}
            {map.data.areas.some((a) => a.id === 0) && (
              <p className="muted small">
                People in “No area yet” have no posts filed under a category. On their profile, edit a platform
                and choose “File under categories”, or add an area by hand.
              </p>
            )}
          </section>
        </>
      )}
    </div>
  );
}
